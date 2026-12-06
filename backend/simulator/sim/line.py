"""A solar module line: stringer -> laminator -> IV tester.

Pure Python, no Modbus. The line advances one simulated second per step().
Modules flow through the three stations with small buffers between them.
Random faults stop stations; the laminator's platen temperature slowly
drifts out of spec now and then, and modules laminated hot lose power,
so they fail at the IV tester. That cause and effect is what the analytics
and the copilot should be able to find later.
"""

import logging
import random
from collections import deque
from dataclasses import dataclass, field

log = logging.getLogger("sim")

IDLE, RUNNING, FAULT = 0, 1, 2
NO_RESULT, PASS, REJECT = 0, 1, 2

# --- Line parameters. Change these to change the story. ---
TICK_S = 1.0                  # simulated seconds per step
BUFFER_SIZE = 4               # modules that fit on the conveyor between two stations
MTBF_S = 2 * 3600             # mean running time between random faults, per station
FAULT_S = (120, 600)          # random fault duration range

SETPOINT_C = 147.5            # laminator platen setpoint
SPEC_C = (145.0, 150.0)       # SOP limits
INTERLOCK_TRIP_C = 152.5      # laminator stops itself above this
INTERLOCK_RESET_C = 149.5     # and can restart once repaired and back below this
INTERLOCK_FAULT = 3
REPAIR_S = (1200, 2700)       # maintenance time after an interlock trip; the repair ends the drift
DRIFT_EVERY_S = 8 * 3600      # mean time between drift episodes: about one a shift
DRIFT_C = (3.0, 6.0)          # how far the platen drifts above setpoint
DRIFT_HOLD_S = (1800, 3600)   # how long it stays there
DRIFT_RATE_C_PER_S = 0.005    # ramp speed: 0.3 °C per minute

NAMEPLATE_W = 400.0           # modules measuring below this are rejected
PMAX_MEAN_W = 403.0
PMAX_SD_W = 1.2
PMAX_LOSS_W_PER_C = 1.0       # power lost per °C the module was laminated above spec


@dataclass
class Module:
    serial: int
    lam_peak_c: float = 0.0   # hottest platen reading while this module was in the laminator


@dataclass
class Station:
    tag: str
    name: str
    ideal_cycle_s: float
    reject_rate: float        # chance of a random defect at this station
    fault_codes: tuple
    state: int = IDLE
    fault_code: int = 0
    fault_left_s: float = 0.0
    cycles: int = 0
    good: int = 0
    reject: int = 0
    last_cycle_s: float = 0.0
    last_serial: int = 0
    last_result: int = NO_RESULT
    current: Module | None = None
    cycle_s: float = 0.0      # planned length of the current cycle
    elapsed_s: float = 0.0
    inbox: deque = field(default_factory=deque)


class Line:
    def __init__(self, seed=None, start_time=0, first_serial=1):
        self.rng = random.Random(seed)
        self.time = start_time
        self.heartbeat = 0
        self.next_serial = first_serial
        self.stations = [
            Station("STR-01", "Stringer", ideal_cycle_s=40.0, reject_rate=0.008, fault_codes=(1, 2)),
            Station("LAM-01", "Laminator", ideal_cycle_s=42.0, reject_rate=0.003, fault_codes=(1, 2)),
            Station("IVT-01", "IV tester", ideal_cycle_s=38.0, reject_rate=0.005, fault_codes=(1, 2)),
        ]
        self.by_tag = {s.tag: s for s in self.stations}
        self.platen_c = SETPOINT_C
        self.drift_c = 0.0
        self.drift_target_c = 0.0
        self.drift_hold_left_s = 0.0
        self.last_peak_c = 0.0
        self.iv = {"pmax_w": 0.0, "voc_v": 0.0, "isc_a": 0.0}

    # --- control hooks (tests and demos) ---

    def start_fault(self, tag, code, duration_s):
        s = self.by_tag[tag]
        s.state, s.fault_code, s.fault_left_s = FAULT, code, duration_s
        log.info("%s fault %d for %.0f s", tag, code, duration_s)

    def start_drift(self, amount_c, hold_s):
        self.drift_target_c = amount_c
        self.drift_hold_left_s = hold_s + amount_c / DRIFT_RATE_C_PER_S  # hold time plus the ramp up
        log.info("laminator drift +%.1f °C starting", amount_c)

    # --- simulation ---

    def step(self):
        self.time += TICK_S
        self.heartbeat = (self.heartbeat + 1) % 65536
        self._update_platen()
        # Downstream first, so a module finished upstream this second isn't also processed downstream.
        for i in reversed(range(len(self.stations))):
            self._step_station(i)

    def _update_platen(self):
        if self.drift_hold_left_s > 0:
            self.drift_hold_left_s -= TICK_S
            if self.drift_hold_left_s <= 0:
                self.drift_target_c = 0.0
                log.info("laminator drift ending")
        elif (self.drift_target_c == 0 and self.by_tag["LAM-01"].state != FAULT  # no new drift mid-repair
              and self.rng.random() < TICK_S / DRIFT_EVERY_S):
            self.start_drift(self.rng.uniform(*DRIFT_C), self.rng.uniform(*DRIFT_HOLD_S))
        # Drift moves toward its target at a fixed rate; the platen follows with lag and a little noise.
        max_step = DRIFT_RATE_C_PER_S * TICK_S
        self.drift_c += max(-max_step, min(max_step, self.drift_target_c - self.drift_c))
        self.platen_c += (SETPOINT_C + self.drift_c - self.platen_c) * 0.1 + self.rng.gauss(0, 0.05)

    def _step_station(self, i):
        s = self.stations[i]
        nxt = self.stations[i + 1] if i + 1 < len(self.stations) else None

        if s.tag == "LAM-01" and s.state != FAULT and self.platen_c > INTERLOCK_TRIP_C:
            self.start_fault(s.tag, INTERLOCK_FAULT, self.rng.uniform(*REPAIR_S))
            self.drift_target_c, self.drift_hold_left_s = 0.0, 0.0  # maintenance fixes the heater while it's down

        if s.state == FAULT:
            s.fault_left_s -= TICK_S
            cooled = s.fault_code != INTERLOCK_FAULT or self.platen_c < INTERLOCK_RESET_C
            if s.fault_left_s > 0 or not cooled:
                return
            s.fault_code = 0
            s.state = RUNNING if s.current else IDLE
            log.info("%s fault cleared", s.tag)

        if s.current and self.rng.random() < TICK_S / MTBF_S:
            self.start_fault(s.tag, self.rng.choice(s.fault_codes), self.rng.uniform(*FAULT_S))
            return

        if s.current:
            s.elapsed_s += TICK_S
            if s.tag == "LAM-01":
                s.current.lam_peak_c = max(s.current.lam_peak_c, self.platen_c)
            if s.elapsed_s >= s.cycle_s:
                self._complete(s, nxt)

        if s.current is None:
            self._start_next(i, s, nxt)

    def _start_next(self, i, s, nxt):
        if nxt is not None and len(nxt.inbox) >= BUFFER_SIZE:
            s.state = IDLE  # blocked: nowhere to put the next module
            return
        if i == 0:
            module = Module(self.next_serial)  # the stringer starts new modules from cells
            self.next_serial += 1
        elif s.inbox:
            module = s.inbox.popleft()
        else:
            s.state = IDLE  # starved: nothing to work on
            return
        s.current = module
        s.elapsed_s = 0.0
        s.cycle_s = max(0.9 * s.ideal_cycle_s, self.rng.gauss(s.ideal_cycle_s, 0.03 * s.ideal_cycle_s))
        s.state = RUNNING
        if s.tag == "LAM-01":
            module.lam_peak_c = self.platen_c

    def _complete(self, s, nxt):
        m, s.current = s.current, None
        s.cycles += 1
        s.last_cycle_s = s.elapsed_s
        s.last_serial = m.serial
        if self._passes(s, m):
            s.good += 1
            s.last_result = PASS
            if nxt is not None:
                nxt.inbox.append(m)
        else:
            s.reject += 1
            s.last_result = REJECT

    def _passes(self, s, m):
        defect = self.rng.random() < s.reject_rate
        if s.tag == "LAM-01":
            self.last_peak_c = m.lam_peak_c
        if s.tag == "IVT-01":
            overheat_c = max(0.0, m.lam_peak_c - SPEC_C[1])
            pmax = self.rng.gauss(PMAX_MEAN_W, PMAX_SD_W) - PMAX_LOSS_W_PER_C * overheat_c
            self.iv = {
                "pmax_w": max(0.0, pmax),
                "voc_v": self.rng.gauss(37.2, 0.05),
                "isc_a": self.rng.gauss(13.7, 0.03),
            }
            return pmax >= NAMEPLATE_W and not defect
        return not defect

    # --- output ---

    def snapshot(self):
        """Current values, keyed by register block. The server encodes this into registers."""
        snap = {"line": {"sim_time": int(self.time), "heartbeat": self.heartbeat}}
        for s in self.stations:
            snap[s.tag] = {
                "state": s.state, "fault_code": s.fault_code, "cycles": s.cycles, "good": s.good,
                "reject": s.reject, "last_cycle_s": s.last_cycle_s, "last_serial": s.last_serial,
                "last_result": s.last_result,
            }
        snap["LAM-01"].update(platen_temp_c=self.platen_c, setpoint_c=SETPOINT_C, last_peak_c=self.last_peak_c)
        snap["IVT-01"].update(self.iv)
        return snap
