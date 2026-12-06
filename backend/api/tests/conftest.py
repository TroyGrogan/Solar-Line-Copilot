"""Database fixtures: a throwaway schema in TEST_DATABASE_URL, filled by running the
simulator through the real collector and analytics code. Skipped without TEST_DATABASE_URL."""

import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

os.environ["PLANT_TZ"] = "UTC"  # shift boundaries the tests can predict
# Requests reach a database only through the overrides below; anything else fails instead of
# quietly using a real database.
os.environ["DATABASE_URL"] = "postgresql://nobody@127.0.0.1:1/none"

import psycopg
import pytest
from fastapi.testclient import TestClient

import sim.line
from analytics import store as analytics_store
from app import providers
from analytics.alerts import Engine
from app.main import app, db
from collector import store as collector_store
from collector.tracker import Tracker
from sim.line import Line
from sim.registers import decode, encode, fields_for

URL = os.getenv("TEST_DATABASE_URL")
START = int(datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc).timestamp())  # the start of a 1st shift


@contextmanager
def schema():
    if not URL:
        pytest.skip("TEST_DATABASE_URL not set")
    name = f"test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute(f"CREATE SCHEMA {name}")
        try:
            with psycopg.connect(URL, autocommit=True, options=f"-c search_path={name}") as conn:
                analytics_store.apply_schema(conn)
                yield conn
        finally:
            admin.execute(f"DROP SCHEMA {name} CASCADE")


@contextmanager
def client_for(conn):
    before = app.dependency_overrides.get(db)
    app.dependency_overrides[db] = lambda: conn
    try:
        yield TestClient(app)
    finally:
        if before:
            app.dependency_overrides[db] = before
        else:
            app.dependency_overrides.pop(db, None)


def run_line(conn, script: dict, hours: float) -> None:
    """Run the line, polled every 10 simulated seconds, into the database like the collector and analytics would.
    `script` maps simulated seconds to a function of the line: the events to inject."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sim.line, "MTBF_S", float("inf"))  # only the scripted events happen
        mp.setattr(sim.line, "DRIFT_EVERY_S", float("inf"))
        line, tracker, engine = Line(seed=2, start_time=START), Tracker(), Engine()
        conn.execute("INSERT INTO work_orders (id, product, quantity, created_at) VALUES ('WO-2612-001', 'SLC-400M', 1500, now())")
        for t in range(0, int(hours * 3600), 10):
            if t in script:
                script[t](line)
            for _ in range(10):
                line.step()
            snap = line.snapshot()
            snap["line"]["speed"] = 1
            batch = tracker.update({b: decode(fields_for(b), encode(fields_for(b), v)) for b, v in snap.items()})
            collector_store.save(conn, batch, collector_store.open_work_order(conn))
            analytics_store.save_alerts(conn, engine.process(batch.ts, batch.readings, batch.steps))


class ScriptedChat:
    """Stands in for a model: replies from a script and records what it was sent."""

    def __init__(self, replies):
        self.replies, self.results, self.opened = list(replies), [], None

    def __call__(self, provider, model, effort, system, tools, question):
        self.opened = {"provider": provider, "model": model, "effort": effort, "system": system,
                       "tools": [t["name"] for t in tools], "question": question}
        return self

    def send(self):
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]  # the last reply repeats

    def add_results(self, results):
        self.results.append(results)


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    """No test reaches a real model: without a script, the agent fails as if no key were set."""
    def unavailable(*args):
        raise providers.ProviderError(503, "No model in tests.")
    monkeypatch.setattr(providers, "open_chat", unavailable)


@pytest.fixture
def script(monkeypatch):
    def install(*replies):
        chat = ScriptedChat(replies)
        monkeypatch.setattr(providers, "open_chat", chat)
        return chat
    return install


@pytest.fixture(scope="module")
def client():
    """Five hours of 1st shift: a 7-minute stringer jam at 1 h, a laminator drift to ~152 °C at 2 h."""
    with schema() as conn:
        run_line(conn, {
            3600: lambda line: line.start_fault("STR-01", 1, 420),
            7200: lambda line: line.start_drift(4.5, 2400),
        }, hours=5)
        with client_for(conn) as c:
            c.conn = conn
            yield c


@pytest.fixture
def empty_client():
    with schema() as conn, client_for(conn) as c:
        yield c


@pytest.fixture
def library_client():
    """Two documents as rag.ingest would write them: one markdown (sections), one PDF (pages)."""
    with schema() as conn, client_for(conn) as c:
        conn.execute(
            "INSERT INTO documents (id, title, type, origin, file, pages, summary) VALUES "
            "('slc-400m', 'SLC-400M datasheet', 'datasheet', 'internal', 'internal/slc-400m-datasheet.md', NULL, 'Our module'), "
            "('rec', 'REC Alpha Pure-RX datasheet', 'datasheet', 'public', 'datasheets/rec.pdf', 2, 'REC module')")
        conn.execute(
            "INSERT INTO doc_chunks (doc_id, chunk, page, section, text) VALUES "
            "('slc-400m', 0, NULL, 'Electrical data (STC)', 'Max power, Pmax (W) | 400'), "
            "('slc-400m', 1, NULL, 'Temperature characteristics', 'Temperature coefficient of Pmax | -0.34 %/°C'), "
            "('rec', 0, 2, NULL, 'Short Circuit Current - ISC (A) 8.88 9.11'), "
            "('rec', 1, 2, NULL, 'TEMPERATURE COEFFICIENTS PMAX -0.24%/°C')")
        conn.execute(
            "INSERT INTO doc_specs (doc_id, model, param, value, unit, page, section, evidence) VALUES "
            "('slc-400m', '', 'tc_pmax', -0.34, '%/°C', NULL, 'Temperature characteristics', 'Temperature coefficient of Pmax | -0.34 %/°C'), "
            "('slc-400m', '400 W', 'pmax', 400, 'W', NULL, 'Electrical data (STC)', 'Max power, Pmax (W) | 400'), "
            "('rec', '460 W', 'isc', 8.88, 'A', 2, NULL, 'Short Circuit Current - ISC (A) 8.88 9.11'), "
            "('rec', '485 W', 'isc', 9.11, 'A', 2, NULL, 'Short Circuit Current - ISC (A) 8.88 9.11')")
        c.conn = conn
        yield c
