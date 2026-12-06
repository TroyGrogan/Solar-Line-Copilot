"""The worker's path through the database: ticks read back, alerts written, restarts."""

from datetime import timedelta

from helpers import START, Feed, run_engine

from analytics import store
from analytics.alerts import Engine
from analytics.main import start
from collector import store as collector_store
from sim.line import Line


def fill(conn, feed):
    for b in feed.batches:
        collector_store.save(conn, b, collector_store.open_work_order(conn, b.ts))
    feed.batches.clear()


def test_ticks_read_back_give_the_same_alerts(conn, quiet):
    line = Line(seed=2, start_time=START)
    feed = Feed(line)
    ticks = feed.run(2 * 3600)
    line.start_drift(4.5, 2400)
    ticks += feed.run(3 * 3600)
    fill(conn, feed)

    direct = run_engine(Engine(), ticks)
    from_db = run_engine(Engine(), store.load_ticks(conn, ticks[0][0] - timedelta(seconds=1)))
    assert direct and from_db == direct


def test_alerts_are_written_once_and_a_restart_continues_them(conn, quiet):
    line = Line(seed=2, start_time=START)
    feed = Feed(line)
    feed.run(2 * 3600)
    line.start_drift(4.5, 2400)
    feed.run(30 * 60)
    fill(conn, feed)

    worker_start = lambda: start(conn, store.latest_ts(conn), set())

    worker_start()
    count = lambda: conn.execute("SELECT count(*) FROM alerts").fetchone()[0]
    open_now = lambda: {r[0] for r in conn.execute("SELECT rule FROM alerts WHERE ended_at IS NULL")}
    first = count()
    assert "platen_out_of_spec" in open_now()

    worker_start()  # restart mid-episode: same rows, nothing duplicated
    assert count() == first

    feed.run(3 * 3600)  # the drift ends
    fill(conn, feed)
    engine = worker_start()
    assert open_now() == set() and count() >= first
    assert not any(m.alert for m in engine.monitors)
