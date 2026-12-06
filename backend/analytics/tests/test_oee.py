from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from helpers import START, Feed

from analytics.oee import compute, oee
from analytics.plant import shift_window
from collector import store as collector_store
from sim.line import Line

T0 = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)


def at(minutes):
    return T0 + timedelta(minutes=minutes)


def test_oee_by_hand():
    faults = [("LAM-01", 3, at(60), at(90)),    # 30 min interlock
              ("STR-01", 1, at(85), at(95)),    # 10 min jam, overlapping the laminator by 5
              ("IVT-01", 1, at(-20), at(5))]    # started before the window: only 5 min count
    counts = {"STR-01": (600, 6), "LAM-01": (595, 2), "IVT-01": (580, 12)}
    r = compute(at(0), at(480), faults, counts)

    assert r["planned_s"] == 480 * 60
    # The line is scored at the laminator, its bottleneck: other stations' stops aren't line downtime.
    assert r["downtime_s"] == 30 * 60
    assert r["availability"] == pytest.approx(450 / 480)
    assert r["performance"] == pytest.approx(42 * 597 / (450 * 60))
    assert r["good"] == 580 and r["reject"] == 14               # rejects at the laminator and after
    assert r["quality"] == pytest.approx(580 / 594)
    assert r["oee"] == pytest.approx(r["availability"] * r["performance"] * r["quality"])
    assert [(d["station"], d["seconds"]) for d in r["downtime"]] == [("LAM-01", 1800), ("STR-01", 600), ("IVT-01", 300)]
    assert r["downtime"][0]["reason"] == "Platen over-temperature interlock"
    assert r["stations"]["IVT-01"]["availability"] == pytest.approx(475 / 480)  # 5 of its 25 min fall in the window

    lam = r["stations"]["LAM-01"]
    assert lam["quality"] == pytest.approx(595 / 597)
    assert lam["oee"] == pytest.approx(42 * 595 / (480 * 60))  # A × P × Q = ideal × good / planned


def test_nothing_made_is_zero_not_undefined():
    r = compute(at(0), at(60), [("LAM-01", 1, at(0), at(60))], {})
    assert r["oee"] == 0 and r["availability"] == 0 and r["performance"] is None and r["quality"] is None


def test_shift_windows():
    tz = ZoneInfo("America/Chicago")
    local = lambda *a: datetime(*a, tzinfo=tz)
    assert shift_window(local(2026, 12, 7, 15, 30), tz) == (2, local(2026, 12, 7, 14), local(2026, 12, 7, 22))
    assert shift_window(local(2026, 12, 7, 3, 0), tz) == (3, local(2026, 12, 6, 22), local(2026, 12, 7, 6))
    assert shift_window(local(2026, 12, 7, 6, 0), tz)[0] == 1


def test_oee_from_the_database(conn, quiet):
    line = Line(seed=5, start_time=START)
    feed = Feed(line)
    feed.run(3600)
    line.start_fault("LAM-01", 1, 1200)
    feed.run(3600)
    for b in feed.batches:
        collector_store.save(conn, b, collector_store.open_work_order(conn, b.ts))

    first, last = feed.batches[0].ts, feed.batches[-1].ts
    r = oee(conn, first - timedelta(hours=1), last + timedelta(hours=6))  # clipped to the data
    assert r["start"] == first and r["end"] == last
    lam = r["stations"]["LAM-01"]
    assert lam["downtime_s"] == pytest.approx(1200, abs=10)  # one poll of slack
    assert r["downtime"] == [{"station": "LAM-01", "fault_code": 1, "reason": "Vacuum pump fault",
                              "seconds": lam["downtime_s"]}]
    passed_ivt = conn.execute(
        "SELECT count(*) FROM module_steps WHERE station = 'IVT-01' AND result = 'pass' AND completed_at > %s", (first,)
    ).fetchone()[0]
    assert r["good"] == passed_ivt
    assert 0.5 < r["oee"] < 0.95 and r["performance"] < 1.05
