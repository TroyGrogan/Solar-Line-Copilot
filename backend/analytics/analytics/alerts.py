"""Alerts: quality rules and anomaly detection, evaluated as the line's data streams in.

The Engine is fed one tick at a time: everything the collector stored for one
timestamp (each station's reading, plus any module steps). It returns the alerts
that opened, got worse or closed. It does no I/O. main.py feeds it from the
database, and the tests feed it from the simulator directly.

An alert is an episode: it starts when its condition became true and ends when the
condition became false. Debouncing keeps a noisy signal from opening and closing
alerts on every sample.
"""

from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime
from math import sqrt
from statistics import fmean, median

from .plant import INTERLOCK, NAMES, PLATEN_SPEC_C, fault_reason


@dataclass
class Alert:
    rule: str          # platen_out_of_spec, station_fault, reject_rate, anomaly:<signal>
    kind: str          # rule | anomaly
    severity: str      # warn | crit
    station: str
    title: str
    detail: str
    started_at: datetime
    ended_at: datetime | None = None
    peak: float | None = None  # worst value seen: °C, reject rate, z-score or fault code


class Debounce:
    """A true/false condition sampled over time -> episodes.

    Opens once the condition has held for open_s, closes once it has been false for
    close_s. Both report the moment the condition first changed, not when the wait ended.
    """

    def __init__(self, open_s: float, close_s: float):
        self.open_s, self.close_s = open_s, close_s
        self.active = False
        self.pending: datetime | None = None  # when the condition started disagreeing with `active`
        self.changed_at: datetime | None = None

    def update(self, ts: datetime, cond: bool) -> str | None:
        if cond == self.active:
            self.pending = None
            return None
        if self.pending is None:
            self.pending = ts
        wait = self.close_s if self.active else self.open_s
        if (ts - self.pending).total_seconds() < wait:
            return None
        self.active, self.changed_at, self.pending = cond, self.pending, None
        return "open" if cond else "close"


class Monitor:
    """One condition at one station. Subclasses say what to watch and how to word it."""

    rule = kind = severity = ""
    open_s = close_s = 0.0

    def __init__(self, station: str):
        self.station = station
        self.debounce = Debounce(self.open_s, self.close_s)
        self.alert: Alert | None = None

    def observe(self, ts, readings: dict, steps: list) -> tuple[bool, float] | None:
        """(condition, value) for this tick, or None if this tick says nothing about it."""
        raise NotImplementedError

    def words(self, peak: float) -> dict:
        """title, detail and optionally severity for an alert whose worst value is `peak`."""
        raise NotImplementedError

    def is_worse(self, new: float, old: float) -> bool:
        return abs(new) > abs(old)

    def step(self, ts, readings: dict, steps: list) -> Alert | None:
        seen = self.observe(ts, readings, steps)
        if seen is None:
            return None
        cond, value = seen
        event = self.debounce.update(ts, cond)
        if event == "open":
            fields = {"severity": self.severity, **self.words(value)}
            self.alert = Alert(self.rule, self.kind, station=self.station, started_at=self.debounce.changed_at,
                               peak=value, **fields)
            return replace(self.alert)
        if self.alert is None:
            return None
        if event == "close":
            self.alert.ended_at = self.debounce.changed_at
            done, self.alert = self.alert, None
            return done
        if cond and self.is_worse(value, self.alert.peak):
            self.alert.peak = value
            for k, v in self.words(value).items():
                setattr(self.alert, k, v)
            return replace(self.alert)
        return None


class PlatenOutOfSpec(Monitor):
    rule, kind, severity = "platen_out_of_spec", "rule", "crit"
    open_s = close_s = 60.0  # ignore excursions shorter than a minute

    def __init__(self):
        super().__init__("LAM-01")
        self.mid = sum(PLATEN_SPEC_C) / 2

    def observe(self, ts, readings, steps):
        temp = readings.get(self.station, {}).get("platen_temp_c")
        if temp is None:
            return None
        lo, hi = PLATEN_SPEC_C
        return not lo <= temp <= hi, temp

    def is_worse(self, new, old):
        return abs(new - self.mid) > abs(old - self.mid)

    def words(self, peak):
        lo, hi = PLATEN_SPEC_C
        return {"title": "Laminator platen out of spec", "detail": f"Peak {peak:.1f} °C · spec {lo:g}–{hi:g} °C"}


class StationFault(Monitor):
    rule, kind, severity = "station_fault", "rule", "warn"
    open_s = 300.0  # short stops are routine; flag ones over 5 minutes

    def observe(self, ts, readings, steps):
        r = readings.get(self.station)
        if r is None:
            return None
        return r["state"] == "fault", r["fault_code"]

    def is_worse(self, new, old):
        return new != old  # follow the current fault code

    def words(self, code):
        code = int(code)
        return {
            "title": f"{NAMES[self.station]} down: {fault_reason(self.station, code)}",
            "detail": f"Fault {code} · stopped over 5 min",
            "severity": "crit" if (self.station, code) == INTERLOCK else "warn",
        }


class RejectRate(Monitor):
    rule, kind, severity = "reject_rate", "rule", "warn"
    WINDOW_S = 1800.0
    LIMIT = 0.05
    MIN_REJECTS = 3  # one or two rejects in half an hour is normal scatter, whatever the rate

    def __init__(self, station):
        super().__init__(station)
        self.recent = deque()  # (completed_at, rejected)

    def observe(self, ts, readings, steps):
        self.recent.extend((s["completed_at"], s["result"] == "reject") for s in steps if s["station"] == self.station)
        while self.recent and (ts - self.recent[0][0]).total_seconds() > self.WINDOW_S:
            self.recent.popleft()
        if not self.recent:
            return False, 0.0
        rejects = sum(r for _, r in self.recent)
        rate = rejects / len(self.recent)
        return rejects >= self.MIN_REJECTS and rate >= self.LIMIT, rate

    def words(self, peak):
        return {"title": f"Reject rate high at {NAMES[self.station]}",
                "detail": f"Peak {peak:.1%} over 30 min · limit {self.LIMIT:.0%}"}


class Anomaly(Monitor):
    """Rolling z-score against the station's own recent history.

    The baseline is the median and spread (MAD) of the last 8 h: robust, so a past
    drift barely moves it. A per-module signal is scored on the mean of its last n
    modules, which finds a small shift that single noisy modules hide.
    This flags "unusual", not "broken": the rules say what is out of spec.
    """

    kind, severity = "anomaly", "warn"
    Z = 4.0
    BASELINE_S = 8 * 3600.0
    MIN_BASELINE_S = 1800.0  # no scoring until there's half an hour of history
    MIN_SAMPLES = 30
    REFRESH_S = 60.0         # recompute the baseline at most once a (simulated) minute

    def __init__(self, station, signal, label, unit, per_module, n=1):
        self.rule = f"anomaly:{signal}"
        self.signal, self.label, self.unit, self.per_module = signal, label, unit, per_module
        # Readings come every poll: a minute either way is enough. Modules come every ~40 s:
        # wait for a few before opening, and for a quiet stretch before closing, so one shift isn't many alerts.
        self.open_s, self.close_s = (120.0, 600.0) if per_module else (60.0, 60.0)
        super().__init__(station)
        self.recent = deque(maxlen=n)
        self.history = deque()  # (ts, value)
        self.base: tuple[float, float] | None = None  # (median, sigma)
        self.base_at: datetime | None = None

    def observe(self, ts, readings, steps):
        if self.per_module:
            values = [s[self.signal] for s in steps if s["station"] == self.station and s[self.signal] is not None]
        else:
            v = readings.get(self.station, {}).get(self.signal)
            values = [] if v is None else [v]
        seen = None
        for v in values:
            self.recent.append(v)
            base = self._baseline(ts)
            if base and len(self.recent) == self.recent.maxlen:
                med, sigma = base
                z = (fmean(self.recent) - med) / (sigma / sqrt(len(self.recent)))
                seen = (abs(z) >= self.Z, z)
            self.history.append((ts, v))
        while self.history and (ts - self.history[0][0]).total_seconds() > self.BASELINE_S:
            self.history.popleft()
        return seen

    def _baseline(self, ts):
        if self.base_at and (ts - self.base_at).total_seconds() < self.REFRESH_S:
            return self.base
        if len(self.history) < self.MIN_SAMPLES or (ts - self.history[0][0]).total_seconds() < self.MIN_BASELINE_S:
            return None
        values = [v for _, v in self.history]
        med = median(values)
        sigma = 1.4826 * median(abs(v - med) for v in values)  # MAD scaled to match a standard deviation
        self.base, self.base_at = ((med, sigma) if sigma > 0 else None), ts
        return self.base

    def words(self, peak):
        what = f"Mean of last {self.recent.maxlen} modules" if self.per_module else "Reading"
        med = self.base[0] if self.base else float("nan")
        return {"title": f"Anomaly: {self.label}",
                "detail": f"{what} at z {peak:+.1f} vs the last 8 h (median {med:.2f} {self.unit})"}


class Engine:
    def __init__(self):
        self.monitors: list[Monitor] = [
            PlatenOutOfSpec(),
            *(StationFault(tag) for tag in NAMES),
            *(RejectRate(tag) for tag in NAMES),
            Anomaly("LAM-01", "platen_temp_c", "laminator platen temperature", "°C", per_module=False),
            Anomaly("IVT-01", "pmax_w", "IV tester Pmax", "W", per_module=True, n=10),
            Anomaly("IVT-01", "voc_v", "IV tester Voc", "V", per_module=True, n=10),
            Anomaly("IVT-01", "isc_a", "IV tester Isc", "A", per_module=True, n=10),
        ]

    def process(self, ts: datetime, readings: list[dict], steps: list[dict]) -> list[Alert]:
        """Feed one tick. Returns alerts that opened, changed or closed."""
        by_station = {r["station"]: r for r in readings}
        return [a for m in self.monitors if (a := m.step(ts, by_station, steps))]

    def adopt(self, stored: list[Alert], now: datetime) -> list[Alert]:
        """After a restart: reconcile with the alerts the database still has open.

        One that is still active keeps its stored start, so it stays the same alert.
        One that no longer is gets closed now. Returns the alerts to write.
        """
        monitors = {(m.rule, m.station): m for m in self.monitors}
        changes = []
        for a in stored:
            m = monitors.get((a.rule, a.station))
            if m and m.alert:
                m.alert.started_at = a.started_at
            else:
                changes.append(replace(a, ended_at=max(now, a.started_at)))
        stored_keys = {(a.rule, a.station) for a in stored}
        changes += [replace(m.alert) for m in self.monitors if m.alert and (m.rule, m.station) not in stored_keys]
        return changes
