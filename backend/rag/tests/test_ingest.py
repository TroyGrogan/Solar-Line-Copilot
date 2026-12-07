import os
import uuid

import psycopg
import pytest

from rag.documents import load_library
from rag.ingest import apply_schema, ingest

URL = os.getenv("TEST_DATABASE_URL")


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


def test_ingest_writes_the_library_and_replaces_it(conn):
    docs = load_library()
    first = ingest(conn, docs)
    again = ingest(conn, docs)  # a re-run replaces, never duplicates
    assert first == again
    count = lambda table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    assert count("documents") == len(docs) == 14
    assert count("doc_chunks") == sum(c for c, _ in first.values())
    assert count("doc_specs") == sum(s for _, s in first.values())
    assert first["sop-lam-002"][1] == 0  # SOPs are chunked, not spec-extracted
    value, unit, evidence = conn.execute(
        "SELECT value, unit, evidence FROM doc_specs WHERE doc_id = 'slc-400m' AND param = 'tc_pmax'").fetchone()
    assert (value, unit) == (-0.34, "%/°C") and "Pmax" in evidence
