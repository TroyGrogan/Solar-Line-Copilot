"""Turn successive register snapshots into rows to store.

Pure logic: no Modbus, no database. Feed it what sim.peek.read_all returns,
one poll at a time; it compares each poll with the previous one and reports:

- readings: every station's counters at this moment (always)
- state changes: a station's state or fault code differs from last poll
- module steps: a station's cycle counter went up, so a module just finished there
- warnings: things the collector can see but not fix (missed modules, restarts)
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone

from sim.registers import RESULTS, STATES, STATION_BASES


@dataclass
class Batch:
    ts: datetime
    readings: list = field(default_factory=list)
    state_changes: list = field(default_factory=list)
    steps: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def serial_name(n: int) -> str:
    return f"SN-{n:06d}"


class Tracker:
    def __init__(self):
        self.prev = {}            # station -> last poll's values
        self.last_heartbeat = None
        self.last_time = None

    def update(self, data: dict) -> Batch | None:
        """Returns None when nothing has changed since the last poll (polled faster than the line ticks)."""
        line = data["line"]
        if line["heartbeat"] == self.last_heartbeat and line["sim_time"] == self.last_time:
            return None

        ts = datetime.fromtimestamp(line["sim_time"], tz=timezone.utc)
        batch = Batch(ts)
        if self.last_time is not None and line["sim_time"] < self.last_time:
            batch.warnings.append("Line clock went backwards: simulator restarted. Starting fresh counts.")
            self.prev = {}

        for tag in STATION_BASES:
            now = data[tag]
            before = self.prev.get(tag)
            state = STATES[now["state"]]

            batch.readings.append({
                "ts": ts, "station": tag, "state": state, "fault_code": now["fault_code"],
                "cycles": now["cycles"], "good": now["good"], "reject": now["reject"],
                "platen_temp_c": now.get("platen_temp_c"),
            })

            if before is None or (now["state"], now["fault_code"]) != (before["state"], before["fault_code"]):
                batch.state_changes.append({"ts": ts, "station": tag, "state": state, "fault_code": now["fault_code"]})

            if before is not None:
                finished = now["cycles"] - before["cycles"]
                if finished < 0:
                    batch.warnings.append(f"{tag} cycle counter went down ({before['cycles']} -> {now['cycles']}): counters reset.")
                elif finished > 0:
                    if finished > 1:
                        batch.warnings.append(
                            f"{tag} finished {finished} modules between polls; only {serial_name(now['last_serial'])} "
                            f"was recorded. Poll faster or slow the simulator.")
                    batch.steps.append(self._step(tag, now, ts))

            self.prev[tag] = now

        self.last_heartbeat = line["heartbeat"]
        self.last_time = line["sim_time"]
        return batch

    @staticmethod
    def _step(tag: str, s: dict, ts: datetime) -> dict:
        return {
            "serial": serial_name(s["last_serial"]),
            "station": tag,
            "completed_at": ts,
            "result": RESULTS[s["last_result"]],
            "cycle_s": s["last_cycle_s"],
            "lam_peak_c": s.get("last_peak_c"),
            "pmax_w": s.get("pmax_w"),
            "voc_v": s.get("voc_v"),
            "isc_a": s.get("isc_a"),
        }
