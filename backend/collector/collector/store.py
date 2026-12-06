"""Write tracker batches to PostgreSQL."""

from datetime import datetime
from pathlib import Path

import psycopg

SCHEMA_SQL = Path(__file__).resolve().parents[2] / "db" / "schema.sql"

DEFAULT_PRODUCT = "SLC-400M"
DEFAULT_QUANTITY = 1500


def apply_schema(conn: psycopg.Connection) -> None:
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(7413)")  # services start together: one applies it at a time
        conn.execute(SCHEMA_SQL.read_text())


def open_work_order(conn: psycopg.Connection, ts: datetime) -> str:
    """The oldest open work order. Seeds one if there is none: the ERP sync will own this later."""
    row = conn.execute("SELECT id FROM work_orders WHERE status = 'open' ORDER BY created_at, id LIMIT 1").fetchone()
    if row:
        return row[0]
    with conn.transaction():
        n = conn.execute("SELECT count(*) FROM work_orders").fetchone()[0] + 1
        wo = f"WO-{ts:%y%m}-{n:03d}"
        conn.execute(
            "INSERT INTO work_orders (id, product, quantity, created_at) VALUES (%s, %s, %s, %s)",
            (wo, DEFAULT_PRODUCT, DEFAULT_QUANTITY, ts),
        )
    return wo


def save(conn: psycopg.Connection, batch, work_order: str | None) -> list[str]:
    """Store one poll's rows in one transaction, so a crash never leaves half a poll behind.

    Returns warnings for module steps that were already stored (a serial seen twice at one station).
    """
    duplicates = []
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO readings (ts, station, state, fault_code, cycles, good, reject, platen_temp_c)
               VALUES (%(ts)s, %(station)s, %(state)s, %(fault_code)s, %(cycles)s, %(good)s, %(reject)s, %(platen_temp_c)s)
               ON CONFLICT (station, ts) DO NOTHING""",
            batch.readings,
        )
        for change in batch.state_changes:
            # Close the station's open interval if it's a different state, then open one if none is left open.
            # Written this way so a collector restart doesn't split an interval that never changed.
            cur.execute(
                """UPDATE machine_states SET ended_at = GREATEST(started_at, %(ts)s)
                   WHERE station = %(station)s AND ended_at IS NULL
                     AND (state, fault_code) <> (%(state)s, %(fault_code)s)""",
                change,
            )
            cur.execute(
                """INSERT INTO machine_states (station, state, fault_code, started_at)
                   SELECT %(station)s, %(state)s, %(fault_code)s, %(ts)s
                   WHERE NOT EXISTS (SELECT 1 FROM machine_states WHERE station = %(station)s AND ended_at IS NULL)""",
                change,
            )
        for step in batch.steps:
            cur.execute(
                """INSERT INTO module_steps (serial, station, completed_at, result, cycle_s, work_order,
                                             lam_peak_c, pmax_w, voc_v, isc_a)
                   VALUES (%(serial)s, %(station)s, %(completed_at)s, %(result)s, %(cycle_s)s, %(work_order)s,
                           %(lam_peak_c)s, %(pmax_w)s, %(voc_v)s, %(isc_a)s)
                   ON CONFLICT (serial, station) DO NOTHING""",
                {**step, "work_order": work_order},
            )
            if cur.rowcount == 0:
                duplicates.append(
                    f"{step['serial']} already recorded at {step['station']}; kept the first. "
                    "Serials restart when the simulator restarts: use --first-serial or reset the database.")
    return duplicates
