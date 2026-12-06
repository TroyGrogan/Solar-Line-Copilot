"""Read the collector's tables as ticks; write alerts."""

from dataclasses import asdict, fields
from datetime import datetime
from itertools import groupby
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .alerts import Alert

SCHEMA_SQL = Path(__file__).resolve().parents[2] / "db" / "schema.sql"
ALERT_COLUMNS = [f.name for f in fields(Alert)]


def apply_schema(conn: psycopg.Connection) -> None:
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(7413)")  # services start together: one applies it at a time
        conn.execute(SCHEMA_SQL.read_text())


def latest_ts(conn: psycopg.Connection) -> datetime | None:
    return conn.execute("SELECT max(ts) FROM readings").fetchone()[0]


def load_ticks(conn: psycopg.Connection, after: datetime, until: datetime | None = None):
    """(ts, readings, steps) for each poll in (after, until], oldest first.

    The collector writes a poll's readings and steps in one transaction with one
    timestamp, so a poll is never seen half-written.
    """
    bounds = {"after": after, "until": until}
    until_sql = "AND {col} <= %(until)s" if until else ""
    with conn.cursor(row_factory=dict_row) as cur:
        readings = cur.execute(
            "SELECT ts, station, state, fault_code, platen_temp_c FROM readings "
            f"WHERE ts > %(after)s {until_sql.format(col='ts')} ORDER BY ts", bounds).fetchall()
        steps = cur.execute(
            "SELECT completed_at, station, result, pmax_w, voc_v, isc_a FROM module_steps "
            f"WHERE completed_at > %(after)s {until_sql.format(col='completed_at')} ORDER BY completed_at",
            bounds).fetchall()
    if not until and readings:  # steps newer than the last reading belong to a poll we haven't seen yet
        steps = [s for s in steps if s["completed_at"] <= readings[-1]["ts"]]
    steps_at = {ts: list(g) for ts, g in groupby(steps, key=lambda s: s["completed_at"])}
    for ts, group in groupby(readings, key=lambda r: r["ts"]):
        yield ts, list(group), steps_at.get(ts, [])


def load_open_alerts(conn: psycopg.Connection) -> list[Alert]:
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(f"SELECT {', '.join(ALERT_COLUMNS)} FROM alerts WHERE ended_at IS NULL").fetchall()
    return [Alert(**r) for r in rows]


def save_alerts(conn: psycopg.Connection, alerts: list[Alert]) -> None:
    """Insert or update each alert episode, keyed by rule, station and start."""
    if not alerts:
        return
    cols = ", ".join(ALERT_COLUMNS)
    values = ", ".join(f"%({c})s" for c in ALERT_COLUMNS)
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in ("severity", "title", "detail", "ended_at", "peak"))
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            f"INSERT INTO alerts ({cols}) VALUES ({values}) "
            f"ON CONFLICT (rule, station, started_at) DO UPDATE SET {updates}",
            [asdict(a) for a in alerts],
        )


def alerts_between(conn: psycopg.Connection, start: datetime, end: datetime) -> list[dict]:
    """Alerts active at any point in [start, end], newest first."""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT * FROM alerts WHERE started_at <= %s AND (ended_at IS NULL OR ended_at >= %s) "
            "ORDER BY started_at DESC",
            (end, start),
        ).fetchall()
