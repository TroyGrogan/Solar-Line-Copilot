import os
import uuid

import psycopg
import pytest

import sim.line

from analytics import store

URL = os.getenv("TEST_DATABASE_URL")


@pytest.fixture
def quiet(monkeypatch):
    """A line with no random faults or drifts, so a test controls every event."""
    monkeypatch.setattr(sim.line, "MTBF_S", float("inf"))
    monkeypatch.setattr(sim.line, "DRIFT_EVERY_S", float("inf"))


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
                store.apply_schema(c)
                yield c
        finally:
            admin.execute(f"DROP SCHEMA {schema} CASCADE")
