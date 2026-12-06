import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from erp.client import NetSuiteStyle
from erp.mock import create_app
from erp.sync import apply_schema, sync_once

URL = os.getenv("TEST_DATABASE_URL")
H6 = datetime(2026, 12, 7, 6, tzinfo=timezone.utc)


@pytest.fixture
def conn():
    """A throwaway schema in TEST_DATABASE_URL, dropped afterwards. Skips without one."""
    if not URL:
        pytest.skip("TEST_DATABASE_URL not set")
    schema = f"test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute(f"CREATE SCHEMA {schema}")
        try:
            with psycopg.connect(URL, autocommit=True, options=f"-c search_path={schema}") as c:
                apply_schema(c)
                yield c
        finally:
            admin.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture
def erp(tmp_path):
    """The client the sync uses, wired straight to a mock ERP with two small orders."""
    return NetSuiteStyle(TestClient(create_app(tmp_path / "erp.json", seed=[3, 2])))


def finish(conn, order, at, n, result="pass", station="IVT-01"):
    """n modules finishing at the IV tester at `at`, as the collector would record them."""
    first = conn.execute("SELECT count(*) FROM module_steps").fetchone()[0]
    conn.cursor().executemany(
        "INSERT INTO module_steps (serial, station, completed_at, result, cycle_s, work_order) VALUES (%s, %s, %s, %s, 38, %s)",
        [(f"SN-{first + i:06d}", station, at + timedelta(minutes=i), result, order) for i in range(n)])


def orders(conn):
    return conn.execute("SELECT id, status, quantity_built FROM work_orders ORDER BY created_at, id").fetchall()


def open_order(conn):
    return conn.execute("SELECT id FROM work_orders WHERE status = 'open' ORDER BY created_at, id LIMIT 1").fetchone()[0]


def test_pull_push_and_move_to_the_next_order(conn, erp):
    sent = {}
    assert sync_once(conn, erp, sent) == (0, [])
    first, second = [o[0] for o in orders(conn)]
    assert open_order(conn) == first

    finish(conn, first, H6, 2)
    finish(conn, first, H6 + timedelta(hours=1), 1)
    finish(conn, first, H6, 4, result="reject", station="IVT-01")  # rejects aren't finished modules
    finish(conn, first, H6, 5, station="LAM-01")  # nor are modules still on the line
    pushed, completed = sync_once(conn, erp, sent)
    assert (pushed, completed) == (2, [first])  # one completion per hour
    assert orders(conn) == [(first, "complete", 3), (second, "open", 0)]
    assert open_order(conn) == second
    assert set(sent) == {f"{first}.20261207T06", f"{first}.20261207T07"}


def test_resending_never_double_counts(conn, erp):
    sync_once(conn, erp, {})
    first = orders(conn)[0][0]
    finish(conn, first, H6, 2)
    sent = {}
    sync_once(conn, erp, sent)
    assert sync_once(conn, erp, sent)[0] == 0  # nothing changed: nothing sent
    assert sync_once(conn, erp, {})[0] == 1  # a restarted sync re-sends every hour once...
    assert orders(conn)[0][2] == 2  # ...and the ERP's count doesn't move

    finish(conn, first, H6 + timedelta(minutes=30), 1)  # a late module in an hour already sent
    assert sync_once(conn, erp, sent)[0] == 1
    assert orders(conn)[0] == (first, "complete", 3)


def test_unreachable_erp_is_recorded_and_the_last_success_kept(conn, erp):
    sync_once(conn, erp, {})
    synced_at = conn.execute("SELECT synced_at FROM erp_sync").fetchone()[0]
    with pytest.raises(httpx.ConnectError):
        sync_once(conn, NetSuiteStyle("http://127.0.0.1:1", timeout=1), {})
    error, kept = conn.execute("SELECT error, synced_at FROM erp_sync").fetchone()
    assert error == "Can't reach the ERP (ConnectError)" and kept == synced_at
    sync_once(conn, erp, {})
    assert conn.execute("SELECT error FROM erp_sync").fetchone()[0] is None


def test_an_erp_error_says_which_call_failed(conn, tmp_path):
    broken = NetSuiteStyle(TestClient(create_app(tmp_path / "erp.json")))
    broken.base = "/services/rest/record/v2"  # a wrong endpoint: 404
    with pytest.raises(httpx.HTTPStatusError):
        sync_once(conn, broken, {})
    assert conn.execute("SELECT error FROM erp_sync").fetchone()[0] == \
        "The ERP answered 404 to GET /services/rest/record/v2/workOrder"
