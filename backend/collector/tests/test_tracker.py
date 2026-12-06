from helpers import poll, run

from collector.tracker import Tracker
from sim.line import FAULT, Line


def test_first_poll_records_readings_and_states_but_no_modules():
    line = Line(seed=1)
    run(line, 600)
    batch = Tracker().update(poll(line))
    assert len(batch.readings) == 3
    assert {c["station"] for c in batch.state_changes} == {"STR-01", "LAM-01", "IVT-01"}
    assert batch.steps == []  # we can't tell whether the last serial is new


def test_polling_faster_than_the_line_returns_nothing_new():
    line = Line(seed=1)
    run(line, 10)
    tracker = Tracker()
    tracker.update(poll(line))
    assert tracker.update(poll(line)) is None


def test_polling_every_second_catches_every_module():
    line = Line(seed=2)
    tracker = Tracker()
    run(line, 60)
    tracker.update(poll(line))
    start = {s.tag: s.cycles for s in line.stations}
    steps, warnings = [], []
    for _ in range(2 * 3600):
        line.step()
        batch = tracker.update(poll(line))
        steps += batch.steps
        warnings += batch.warnings
    assert warnings == []
    for s in line.stations:
        assert sum(1 for st in steps if st["station"] == s.tag) == s.cycles - start[s.tag]
    tested = [st for st in steps if st["station"] == "IVT-01"]
    assert tested and all(st["pmax_w"] > 300 for st in tested)
    assert [st["serial"] for st in tested] == sorted(st["serial"] for st in tested)


def test_polling_too_slowly_is_reported_not_hidden():
    line = Line(seed=3)
    tracker = Tracker()
    tracker.update(poll(line))
    warnings = []
    for _ in range(30):
        run(line, 120)  # two minutes between polls: ~3 modules per station
        warnings += tracker.update(poll(line)).warnings
    assert any("between polls" in w for w in warnings)


def test_fault_shows_up_as_a_state_change():
    line = Line(seed=4)
    run(line, 300)
    tracker = Tracker()
    tracker.update(poll(line))
    line.start_fault("LAM-01", 1, 600)
    line.step()
    changes = tracker.update(poll(line)).state_changes
    assert {"station": "LAM-01", "state": "fault", "fault_code": 1} == {k: changes[0][k] for k in ("station", "state", "fault_code")}
    assert line.by_tag["LAM-01"].state == FAULT


def test_simulator_restart_is_detected():
    old = Line(seed=5, start_time=2_000_000_000)
    run(old, 3600)
    tracker = Tracker()
    tracker.update(poll(old))
    new = Line(seed=5, start_time=1_900_000_000)  # restarted at a slower speed: its clock is behind
    run(new, 5)
    batch = tracker.update(poll(new))
    assert any("restarted" in w for w in batch.warnings)
    assert batch.steps == []
