from dataclasses import replace
from datetime import datetime, timedelta, timezone

from helpers import START, Feed, run_engine

from analytics.alerts import Debounce, Engine
from sim.line import Line

T0 = datetime.fromtimestamp(START, tz=timezone.utc)


def opened(alerts, rule, station=None):
    """The first alert episode of a rule (as last reported), or None."""
    eps = [a for a in alerts if a.rule == rule and (station is None or a.station == station)]
    if not eps:
        return None
    first = min(a.started_at for a in eps)
    return [a for a in eps if a.started_at == first][-1]


def test_debounce_ignores_blips_and_reports_when_things_changed():
    d = Debounce(open_s=60, close_s=60)
    at = lambda s: T0 + timedelta(seconds=s)
    assert [d.update(at(s), c) for s, c in [(0, True), (30, True), (40, False)]] == [None, None, None]  # 30 s blip
    assert d.update(at(100), True) is None
    assert d.update(at(160), True) == "open" and d.changed_at == at(100)
    assert d.update(at(200), False) is None
    assert d.update(at(260), False) == "close" and d.changed_at == at(200)


def test_a_quiet_line_raises_nothing(quiet):
    feed = Feed(Line(seed=1, start_time=START))
    assert run_engine(Engine(), feed.run(12 * 3600)) == []


def test_drift_is_flagged_early_then_breaks_spec_then_costs_rejects(quiet):
    line = Line(seed=2, start_time=START)
    feed, engine = Feed(line), Engine()
    run_engine(engine, feed.run(2 * 3600))  # history for the baselines
    line.start_drift(4.5, 2400)             # to 152 °C: out of spec, short of the 152.5 °C interlock
    alerts = run_engine(engine, feed.run(3 * 3600))

    anomaly = opened(alerts, "anomaly:platen_temp_c")
    spec = opened(alerts, "platen_out_of_spec")
    rejects = opened(alerts, "reject_rate", "IVT-01")
    assert anomaly and spec and rejects
    lead = spec.started_at - anomaly.started_at
    assert timedelta(minutes=3) < lead < timedelta(minutes=15)  # an early warning, not a coincidence
    assert spec.started_at < rejects.started_at                 # hot modules fail at IV test minutes later
    assert spec.severity == "crit" and 150 < spec.peak < 152.5
    assert all(a.ended_at for a in (anomaly, spec, rejects))     # all cleared once the drift ended
    assert not any(a.rule == "station_fault" for a in alerts)


def test_interlock_trip_is_a_critical_stop(quiet):
    line = Line(seed=3, start_time=START)
    feed, engine = Feed(line), Engine()
    run_engine(engine, feed.run(2 * 3600))
    line.start_drift(6.0, 3600)  # past 152.5 °C: the laminator stops itself
    stop = opened(run_engine(engine, feed.run(3 * 3600)), "station_fault", "LAM-01")
    assert stop.severity == "crit" and "interlock" in stop.title
    assert timedelta(minutes=20) <= stop.ended_at - stop.started_at <= timedelta(minutes=50)


def test_short_faults_are_not_alerts_long_ones_are(quiet):
    line = Line(seed=4, start_time=START)
    feed, engine = Feed(line), Engine()
    feed.run(600)
    line.start_fault("STR-01", 1, 240)
    assert run_engine(engine, feed.run(1200)) == []
    line.start_fault("STR-01", 2, 480)
    stop = opened(run_engine(engine, feed.run(1200)), "station_fault", "STR-01")
    assert stop.severity == "warn" and "Soldering head" in stop.title


def test_restart_keeps_an_active_alert_and_closes_a_finished_one(quiet):
    line = Line(seed=2, start_time=START)
    feed = Feed(line)
    history = feed.run(2 * 3600)
    line.start_drift(4.5, 2400)
    history += feed.run(30 * 60)  # out of spec now
    before = Engine()
    stored = [a for a in run_engine(before, history) if a.ended_at is None]
    stored = list({(a.rule, a.station): a for a in stored}.values())  # latest report of each open alert
    assert any(a.rule == "platen_out_of_spec" for a in stored)

    after = Engine()  # a restarted worker replays recent history, then reconciles
    for tick in history:
        after.process(*tick)
    finished = replace(stored[0], rule="reject_rate", station="STR-01")  # open in the database, not active now
    changes = after.adopt(stored + [finished], history[-1][0])
    assert [(a.rule, a.station) for a in changes] == [("reject_rate", "STR-01")]  # only the stale one: closed
    assert changes[0].ended_at == history[-1][0]
    spec = next(m for m in after.monitors if m.rule == "platen_out_of_spec")
    assert spec.alert.started_at == next(a.started_at for a in stored if a.rule == "platen_out_of_spec")
