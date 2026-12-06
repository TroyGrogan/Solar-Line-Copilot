"""OEE = Availability × Performance × Quality, computed from the collector's tables.

For a window of planned time:

    Availability = run time / planned time       run time = planned time - fault time
    Performance  = ideal cycle × modules / run time
    Quality      = good / modules

For a station the three multiply out to ideal cycle × good / planned time: the
share of the window spent making good modules at the ideal pace.

Per station, fault time is the station's own faults. Time it sat idle because a
neighbour stopped (starved or blocked) counts as run time, so it shows up as lost
performance.

The line is scored at its bottleneck, the laminator: with buffers between stations,
only the bottleneck's stops cost the line output for certain. Another station's stop
costs output only once it starves or blocks the bottleneck, which shows up as the
bottleneck's lost performance. Line quality is the yield of what the bottleneck made:
modules that passed IV test, out of those plus the rejects at the laminator and after.
Stringer rejects are scrap, but they cost no line capacity: they show in its own row.

Planned time is the window clipped to the data: it starts no earlier than the first
recorded state and ends at the latest reading, so a shift in progress is scored on
the time so far.
"""

from collections import defaultdict
from datetime import datetime

import psycopg

from .plant import BOTTLENECK, IDEAL_CYCLE_S, NAMES, OUTPUT_STATION, fault_reason


def compute(t0: datetime, t1: datetime, faults: list[tuple], counts: dict) -> dict:
    """OEE for [t0, t1].

    faults: (station, fault_code, started_at, ended_at) for each fault interval, ended_at filled in.
    counts: station -> (good, reject) for modules completed in the window.
    """
    planned = (t1 - t0).total_seconds()
    clipped = [(st, code, max(s, t0), min(e, t1)) for st, code, s, e in faults]
    clipped = [(st, code, s, e) for st, code, s, e in clipped if e > s]

    stations = {}
    for tag in NAMES:
        fault_s = sum((e - s).total_seconds() for st, _, s, e in clipped if st == tag)
        good, reject = counts.get(tag, (0, 0))
        stations[tag] = _score(planned, fault_s, IDEAL_CYCLE_S[tag], good, reject)

    order = list(NAMES)
    good = counts.get(OUTPUT_STATION, (0, 0))[0]
    reject = sum(counts.get(t, (0, 0))[1] for t in order[order.index(BOTTLENECK):])
    neck = stations[BOTTLENECK]
    quality = good / (good + reject) if good + reject else None
    line = {"availability": neck["availability"], "performance": neck["performance"], "quality": quality,
            "oee": _oee(neck["availability"], neck["performance"], quality),
            "good": good, "reject": reject, "downtime_s": neck["downtime_s"]}

    by_cause = defaultdict(float)
    for st, code, s, e in clipped:
        by_cause[(st, code)] += (e - s).total_seconds()
    downtime = [
        {"station": st, "fault_code": code, "reason": fault_reason(st, code), "seconds": round(sec)}
        for (st, code), sec in sorted(by_cause.items(), key=lambda kv: -kv[1])
    ]

    return {
        "start": t0, "end": t1, "planned_s": planned,
        **line,
        "downtime": downtime,  # every station's stops, by cause
        "stations": stations,
    }


def _score(planned: float, fault_s: float, ideal_s: float, good: int, reject: int) -> dict:
    run = planned - fault_s
    total = good + reject
    a = run / planned if planned > 0 else None
    p = ideal_s * total / run if run > 0 else None
    q = good / total if total else None
    return {
        "oee": _oee(a, p, q),
        "availability": a,
        "performance": p,
        "quality": q,
        "good": good,
        "reject": reject,
        "downtime_s": round(fault_s),
    }


def _oee(a, p, q):
    """A × P × Q. Nothing made is 0, not undefined; with no run time at all, availability is 0."""
    if a == 0:
        return 0.0
    if a is None or p is None:
        return None
    return a * p * (1.0 if q is None else q)


def oee(conn: psycopg.Connection, start: datetime, end: datetime) -> dict | None:
    """OEE for the line and each station over [start, end], or None if there's no data in it."""
    now, first = conn.execute(
        "SELECT (SELECT max(ts) FROM readings), (SELECT min(started_at) FROM machine_states)"
    ).fetchone()
    if now is None or first is None:
        return None
    t0, t1 = max(start, first), min(end, now)
    if t1 <= t0:
        return None
    faults = conn.execute(
        """SELECT station, fault_code, started_at, COALESCE(ended_at, %(now)s) FROM machine_states
           WHERE state = 'fault' AND started_at < %(t1)s AND COALESCE(ended_at, %(now)s) > %(t0)s""",
        {"now": now, "t0": t0, "t1": t1},
    ).fetchall()
    counts = {
        station: (good, reject)
        for station, good, reject in conn.execute(
            """SELECT station, count(*) FILTER (WHERE result = 'pass'), count(*) FILTER (WHERE result = 'reject')
               FROM module_steps WHERE completed_at > %s AND completed_at <= %s GROUP BY station""",
            (t0, t1),
        )
    }
    return compute(t0, t1, faults, counts)
