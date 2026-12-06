"""Keep the line's work orders and the ERP in step.

    python -m erp.sync [--db DATABASE_URL] [--erp ERP_URL] [--interval ERP_SYNC_S]

Each cycle:
  1. Pull the ERP's work orders into `work_orders`. An order the ERP calls built is
     complete here, and the collector moves on to the next open one.
  2. Push finished modules (passed IV test) back as completions: one per work order
     per hour of line time, keyed `<order>.<hour>`. The ERP upserts by that key, so a
     retry, a restart or a re-sent hour never double-counts. Only hours whose count
     changed since the last push are sent.
  3. Record how it went in `erp_sync`, which the API shows as the ERP status.
"""

import argparse
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import psycopg

from .client import ERP, NetSuiteStyle, WorkOrder

log = logging.getLogger("erp.sync")

SCHEMA_SQL = Path(__file__).resolve().parents[2] / "db" / "schema.sql"
FINISHED_AT = "IVT-01"  # a module is finished when it passes IV test, the last station


def apply_schema(conn: psycopg.Connection) -> None:
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(7413)")  # services start together: one applies it at a time
        conn.execute(SCHEMA_SQL.read_text())


def pull(conn: psycopg.Connection, orders: list[WorkOrder]) -> list[str]:
    """Upsert the ERP's orders. Returns the ones that just became complete."""
    done_before = {r[0] for r in conn.execute("SELECT id FROM work_orders WHERE status = 'complete'")}
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO work_orders (id, product, quantity, status, created_at, erp_id, quantity_built)
               VALUES (%(number)s, %(product)s, %(quantity)s, %(status)s, %(created_at)s, %(erp_id)s, %(built)s)
               ON CONFLICT (id) DO UPDATE SET product = EXCLUDED.product, quantity = EXCLUDED.quantity,
                   status = EXCLUDED.status, erp_id = EXCLUDED.erp_id, quantity_built = EXCLUDED.quantity_built""",
            [{**vars(o), "status": "complete" if o.status == "built" else "open"} for o in orders])
    return [o.number for o in orders if o.status == "built" and o.number not in done_before]


def finished_by_hour(conn: psycopg.Connection) -> list[tuple[str, datetime, int]]:
    """(work order, hour in UTC, modules finished) for every hour with any."""
    rows = conn.execute(
        """SELECT work_order, date_trunc('hour', completed_at AT TIME ZONE 'UTC') AS hour, count(*)
           FROM module_steps WHERE station = %s AND result = 'pass' AND work_order IS NOT NULL
           GROUP BY 1, 2 ORDER BY 1, 2""", (FINISHED_AT,)).fetchall()
    return [(wo, hour.replace(tzinfo=timezone.utc), n) for wo, hour, n in rows]


def push(conn: psycopg.Connection, erp: ERP, orders: list[WorkOrder], sent: dict[str, int]) -> int:
    """Report each hour's count that the ERP doesn't have yet. `sent` remembers what was pushed."""
    by_number = {o.number: o for o in orders}
    pushed = 0
    for number, hour, n in finished_by_hour(conn):
        key = f"{number}.{hour:%Y%m%dT%H}"
        if sent.get(key) == n or number not in by_number:  # unchanged, or an order the ERP doesn't know
            continue
        erp.report_completion(by_number[number], key, n, hour)
        sent[key] = n
        pushed += 1
    return pushed


def record(conn: psycopg.Connection, system: str, error: str | None) -> None:
    conn.execute(
        """INSERT INTO erp_sync (id, system, attempted_at, synced_at, error) VALUES (1, %(system)s, now(),
               CASE WHEN %(error)s::text IS NULL THEN now() END, %(error)s)
           ON CONFLICT (id) DO UPDATE SET system = EXCLUDED.system, attempted_at = now(), error = EXCLUDED.error,
               synced_at = COALESCE(EXCLUDED.synced_at, erp_sync.synced_at)""",
        {"system": system, "error": error})


def describe(e: httpx.HTTPError) -> str:
    if isinstance(e, httpx.HTTPStatusError):
        return f"The ERP answered {e.response.status_code} to {e.request.method} {e.request.url.path}"
    return f"Can't reach the ERP ({type(e).__name__})"


def sync_once(conn: psycopg.Connection, erp: ERP, sent: dict[str, int]) -> tuple[int, list[str]]:
    """One cycle. Returns (completions pushed, orders that became complete). Records the outcome either way."""
    try:
        orders = erp.work_orders()
        completed = pull(conn, orders)
        pushed = push(conn, erp, orders, sent)
        if pushed:  # the ERP's built counts and statuses have moved: bring them in now
            completed += pull(conn, erp.work_orders())
    except httpx.HTTPError as e:
        record(conn, erp.system, describe(e))
        raise
    record(conn, erp.system, None)
    return pushed, completed


def connect_db(url: str) -> psycopg.Connection:
    while True:
        try:
            return psycopg.connect(url, autocommit=True)
        except psycopg.OperationalError as e:
            log.warning("Database not reachable yet (%s); retrying", str(e).strip().splitlines()[0])
            time.sleep(2)


def run(db_url: str, erp: ERP, interval: float) -> None:
    conn = connect_db(db_url)
    apply_schema(conn)
    sent: dict[str, int] = {}  # empty after a restart: every hour is re-sent once, and the ERP's upsert absorbs it
    failing = False
    log.info("Syncing work orders with the %s every %g s", erp.system, interval)
    while True:
        try:
            pushed, completed = sync_once(conn, erp, sent)
            if failing:
                log.info("ERP reachable again")
            failing = False
            if pushed:
                log.info("Pushed %d hourly completion%s", pushed, "s" if pushed != 1 else "")
            for number in completed:
                log.info("%s is built: the line moves to the next open order", number)
        except httpx.HTTPError as e:
            if not failing:
                log.warning("%s; retrying every %g s", describe(e), interval)
            failing = True
        time.sleep(interval)


def main() -> None:
    p = argparse.ArgumentParser(description="Sync work orders and completions with the ERP")
    p.add_argument("--db", default=os.getenv("DATABASE_URL", "postgresql://solar:solar@localhost:5432/solar_line"))
    p.add_argument("--erp", default=os.getenv("ERP_URL", "http://localhost:8100"))
    p.add_argument("--interval", type=float, default=float(os.getenv("ERP_SYNC_S", "30")))
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    try:
        run(args.db, NetSuiteStyle(args.erp), args.interval)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
