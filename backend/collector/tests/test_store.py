"""Store tests against a real PostgreSQL.

Set TEST_DATABASE_URL to run them. Each test works in its own throwaway schema,
which is dropped afterwards, so it never touches existing tables.
"""

import os
import uuid

import psycopg
import pytest
from helpers import poll, run

from collector import store
from collector.tracker import Tracker
from sim.line import Line

URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture
def conn():
    schema = f"test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute(f"CREATE SCHEMA {schema}")
        try:
            with psycopg.connect(URL, autocommit=True, options=f"-c search_path={schema}") as c:
                store.apply_schema(c)
                yield c
        finally:
            admin.execute(f"DROP SCHEMA {schema} CASCADE")


def collect(conn, line, seconds, tracker=None):
    tracker = tracker or Tracker()
    warnings = []
    for _ in range(seconds):
        line.step()
        batch = tracker.update(poll(line))
        warnings += batch.warnings + store.save(conn, batch, store.open_work_order(conn))
    return tracker, warnings


def test_a_shift_of_data_lands_consistently(conn):
    line = Line(seed=7, start_time=1_765_000_000)
    _, warnings = collect(conn, line, 3 * 3600)
    assert warnings == []

    # Every completed cycle after the first poll is a module step.
    for s in line.stations:
        n = conn.execute("SELECT count(*) FROM module_steps WHERE station = %s", (s.tag,)).fetchone()[0]
        assert n == s.cycles

    # Trace: a tested module's path is stringer -> laminator -> IV tester, in time order.
    serial = conn.execute("SELECT serial FROM module_steps WHERE station = 'IVT-01' ORDER BY completed_at LIMIT 1").fetchone()[0]
    path = conn.execute("SELECT station FROM module_steps WHERE serial = %s ORDER BY completed_at", (serial,)).fetchall()
    assert [p[0] for p in path] == ["STR-01", "LAM-01", "IVT-01"]

    # State intervals: one open per station, and the closed ones tile time with no gaps or overlaps.
    for s in line.stations:
        rows = conn.execute(
            "SELECT started_at, ended_at FROM machine_states WHERE station = %s ORDER BY started_at", (s.tag,)
        ).fetchall()
        assert sum(1 for _, end in rows if end is None) == 1
        assert all(prev_end == next_start for (_, prev_end), (next_start, _) in zip(rows, rows[1:]))

    # One poll per simulated second, three stations.
    assert conn.execute("SELECT count(*) FROM readings").fetchone()[0] == 3 * 3 * 3600


def test_collector_restart_does_not_split_state_intervals(conn):
    line = Line(seed=8, start_time=1_765_000_000)
    collect(conn, line, 600)
    before = conn.execute("SELECT count(*) FROM machine_states").fetchone()[0]
    line.step()
    batch = Tracker().update(poll(line))  # a fresh collector: reports every station's state again
    store.save(conn, batch, None)
    changed = sum(1 for c in batch.state_changes if c["state"] != "running")  # any genuinely new state
    assert conn.execute("SELECT count(*) FROM machine_states").fetchone()[0] <= before + changed


def test_modules_go_to_the_oldest_open_work_order(conn):
    line = Line(seed=9, start_time=1_765_000_000)
    collect(conn, line, 300)  # no order released yet: recorded without one
    conn.execute("INSERT INTO work_orders (id, product, quantity, created_at) VALUES "
                 "('WO-B', 'SLC-400M', 100, '2026-12-02'), ('WO-A', 'SLC-400M', 100, '2026-12-01')")
    collect(conn, line, 300)
    conn.execute("UPDATE work_orders SET status = 'complete' WHERE id = 'WO-A'")  # the ERP called it built
    collect(conn, line, 300)
    by_order = dict(conn.execute("SELECT coalesce(work_order, '-'), count(*) FROM module_steps GROUP BY 1").fetchall())
    assert set(by_order) == {"-", "WO-A", "WO-B"}


def test_reused_serial_is_reported(conn):
    line = Line(seed=10, start_time=1_765_000_000)
    collect(conn, line, 600)
    restarted = Line(seed=10, start_time=1_765_100_000)  # same serials again
    _, warnings = collect(conn, restarted, 600)
    assert any("already recorded" in w for w in warnings)
