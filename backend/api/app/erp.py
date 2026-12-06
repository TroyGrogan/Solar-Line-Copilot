"""ERP sync status for the UI, from the tables erp.sync keeps."""

from datetime import timedelta

import psycopg
from psycopg.rows import dict_row

STALE = timedelta(minutes=3)  # several missed cycles at the default 30 s


def ago(delta: timedelta) -> str:
    s = int(delta.total_seconds())
    return f"{s} s ago" if s < 90 else f"{s // 60} min ago" if s < 5400 else f"{s // 3600} h ago"


def status(conn: psycopg.Connection) -> dict:
    with conn.cursor(row_factory=dict_row) as cur:
        sync = cur.execute("SELECT *, now() AS now FROM erp_sync WHERE id = 1").fetchone()
        order = cur.execute(
            """SELECT w.id, w.product, w.quantity, w.quantity_built,
                      (SELECT count(*) FROM module_steps m
                       WHERE m.work_order = w.id AND m.station = 'IVT-01' AND m.result = 'pass') AS finished
               FROM work_orders w WHERE w.status = 'open' ORDER BY w.created_at, w.id LIMIT 1""").fetchone()

    if sync is None:
        state, label, system, last, error = "idle", "Not synced", "ERP", None, None
    else:
        system, error = sync["system"], sync["error"]
        last = ago(sync["now"] - sync["synced_at"]) if sync["synced_at"] else None
        if error:
            state, label = "fault", "Sync failing"
        elif sync["now"] - sync["attempted_at"] > STALE:
            state, label = "warn", "Sync stopped"
        else:
            state, label = "run", "Synced"
    return {
        "state": state, "label": label, "system": system, "last_sync": last or "never", "error": error,
        "work_order": order["id"] if order else None,
        "product": order["product"] if order else None,
        "ordered": order["quantity"] if order else None,
        "finished": order["finished"] if order else None,  # passed IV test, counted here
        "pushed_finished": order["quantity_built"] if order else None,  # as the ERP has it
    }
