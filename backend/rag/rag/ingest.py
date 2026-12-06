"""Load the document library into Postgres: documents, chunks and extracted specs.

    python -m rag.ingest [--db DATABASE_URL]

A full re-ingest in one transaction, so readers see the old library or the new
one, never half of each. Run it again whenever sources/ changes.
"""

import argparse
import os
from dataclasses import astuple
from pathlib import Path

import psycopg

from .documents import Document, load_library
from .specs import extract

SCHEMA_SQL = Path(__file__).resolve().parents[2] / "db" / "schema.sql"


def apply_schema(conn: psycopg.Connection) -> None:
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(7413)")  # services start together: one applies it at a time
        conn.execute(SCHEMA_SQL.read_text())


def ingest(conn: psycopg.Connection, docs: list[Document]) -> dict[str, tuple[int, int]]:
    """Replace the library. Returns {doc id: (chunks, specs)}."""
    counts = {}
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM documents")  # chunks and specs go with them
        for d in docs:
            specs = extract(d.parts) if d.type == "datasheet" else []
            cur.execute("INSERT INTO documents (id, title, type, origin, file, pages, summary) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                        (d.id, d.title, d.type, d.origin, d.file, d.pages, d.summary))
            cur.executemany("INSERT INTO doc_chunks (doc_id, chunk, page, section, text) VALUES (%s, %s, %s, %s, %s)",
                            [(d.id, *astuple(c)) for c in d.chunks])
            cur.executemany("INSERT INTO doc_specs (doc_id, model, param, value, unit, page, section, evidence) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)", [(d.id, *astuple(s)) for s in specs])
            counts[d.id] = (len(d.chunks), len(specs))
    return counts


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--db", default=os.getenv("DATABASE_URL", "postgresql://solar:solar@localhost:5432/solar_line"))
    args = p.parse_args()
    with psycopg.connect(args.db, autocommit=True) as conn:
        apply_schema(conn)
        counts = ingest(conn, load_library())
    for doc_id, (chunks, specs) in counts.items():
        print(f"{doc_id:30} {chunks:3} chunks {specs:3} specs")
    print(f"{len(counts)} documents, {sum(c for c, _ in counts.values())} chunks, {sum(s for _, s in counts.values())} specs")


if __name__ == "__main__":
    main()
