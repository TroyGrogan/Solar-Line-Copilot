from sim import line as L


def run(line, seconds, each=None):
    for _ in range(int(seconds)):
        line.step()
        if each:
            each(line)


def in_flight(station):
    return len(station.inbox) + (1 if station.current else 0)


def test_same_seed_same_line():
    a, b = L.Line(seed=7), L.Line(seed=7)
    run(a, 3600)
    run(b, 3600)
    assert a.snapshot() == b.snapshot()


def test_no_module_is_lost_or_invented():
    line = L.Line(seed=1)
    peak_buffer = []
    run(line, 8 * 3600, each=lambda ln: peak_buffer.append(max(len(s.inbox) for s in ln.stations)))
    s, lam, ivt = line.stations
    for st in line.stations:
        assert st.good + st.reject == st.cycles
    # Every good module from one station is either finished downstream or still on its way.
    assert s.good == lam.cycles + in_flight(lam)
    assert lam.good == ivt.cycles + in_flight(ivt)
    assert max(peak_buffer) <= L.BUFFER_SIZE
    assert ivt.cycles > 500  # about one module every 42 s over 8 h, minus faults


def test_modules_reach_the_tester_in_serial_order():
    line = L.Line(seed=2)
    seen = []
    ivt = line.by_tag["IVT-01"]
    run(line, 3 * 3600, each=lambda ln: seen.append(ivt.last_serial))
    finished = [s for s in seen if s]
    assert finished == sorted(finished)


def test_fault_stops_a_station_then_clears():
    line = L.Line(seed=3)
    run(line, 600)
    line.start_fault("STR-01", 1, 300)
    stringer = line.by_tag["STR-01"]
    cycles = stringer.cycles
    run(line, 299)
    assert stringer.state == L.FAULT and stringer.cycles == cycles
    run(line, 2)
    assert stringer.state != L.FAULT and stringer.fault_code == 0


def test_starved_downstream_goes_idle():
    line = L.Line(seed=4)
    run(line, 600)
    line.start_fault("STR-01", 1, 3600)
    run(line, 1800)  # long enough to drain the buffers
    assert line.by_tag["IVT-01"].state == L.IDLE


def test_drift_trips_the_interlock_and_recovers():
    line = L.Line(seed=5)
    run(line, 600)
    line.start_drift(amount_c=6.0, hold_s=1200)
    lam = line.by_tag["LAM-01"]
    states = []
    run(line, 3 * 3600, each=lambda ln: states.append((lam.state, lam.fault_code)))
    assert (L.FAULT, L.INTERLOCK_FAULT) in states
    assert lam.fault_code != L.INTERLOCK_FAULT  # cleared once the platen cooled


def test_modules_laminated_hot_fail_iv_test_more_often():
    def reject_rate(drift):
        line = L.Line(seed=6)
        L.DRIFT_EVERY_S, saved = float("inf"), L.DRIFT_EVERY_S  # no random drift in either run
        try:
            if drift:
                line.start_drift(amount_c=4.0, hold_s=4 * 3600)  # hot, but below the interlock
            run(line, 4 * 3600)
        finally:
            L.DRIFT_EVERY_S = saved
        ivt = line.by_tag["IVT-01"]
        return ivt.reject / ivt.cycles

    assert reject_rate(drift=True) > 5 * reject_rate(drift=False)
