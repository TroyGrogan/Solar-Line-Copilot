"""Evaluate alert rules and anomaly detection on new line data, and keep the alerts table current.

    python -m analytics.main

Settings (flag or env var): --db DATABASE_URL, --interval ANALYTICS_POLL_S (real seconds between checks).

On start it replays the last 8 h of data to rebuild baselines and rolling windows,
then reconciles with the alerts still open in the database. That makes a restart
safe, so on any database error it simply exits and lets Docker start it again.
"""

import argparse
import logging
import os
import time
from datetime import datetime, timedelta

import psycopg

from . import store
from .alerts import Anomaly, Engine

log = logging.getLogger("analytics")

REPLAY = timedelta(seconds=Anomaly.BASELINE_S)


def connect_db(url: str) -> psycopg.Connection:
    while True:
        try:
            return psycopg.connect(url, autocommit=True)
        except psycopg.OperationalError as e:
            log.warning("Database not reachable yet (%s); retrying", str(e).strip().splitlines()[0])
            time.sleep(2)


def report(alerts, logged: set) -> None:
    """Log alerts as they open and clear; a worsening peak only updates the database."""
    for a in alerts:
        key = (a.rule, a.station, a.started_at)
        if a.ended_at:
            logged.discard(key)
            log.info("cleared %s %s: %s (%s)", a.severity, a.station, a.title, a.detail)
        elif key not in logged:
            logged.add(key)
            log.info("ACTIVE  %s %s: %s (%s)", a.severity, a.station, a.title, a.detail)


def start(conn: psycopg.Connection, now: datetime, logged: set) -> Engine:
    """Rebuild baselines and rolling windows from recent history, then reconcile with stored alerts.

    Replayed episodes aren't written: only what is open now. History before the worker
    started isn't backfilled, because a replay that starts mid-episode would give it a different start.
    """
    engine = Engine()
    for tick in store.load_ticks(conn, now - REPLAY, now):
        engine.process(*tick)
    changes = engine.adopt(store.load_open_alerts(conn), now)
    store.save_alerts(conn, changes)
    report(changes, logged)
    return engine


def run(db_url: str, interval: float) -> None:
    conn = connect_db(db_url)
    store.apply_schema(conn)
    while (now := store.latest_ts(conn)) is None:
        log.info("No line data yet; waiting for the collector")
        time.sleep(interval)
    logged = set()
    engine = start(conn, now, logged)
    log.info("Replayed data up to %s; watching for new data every %.0f s", f"{now:%H:%M:%S}", interval)

    cursor = now
    while True:
        time.sleep(interval)
        changes = []
        for ts, readings, steps in store.load_ticks(conn, cursor):
            changes += engine.process(ts, readings, steps)
            cursor = ts
        store.save_alerts(conn, changes)
        report(changes, logged)


def main() -> None:
    p = argparse.ArgumentParser(description="Evaluate alerts and anomalies on line data in PostgreSQL")
    p.add_argument("--db", default=os.getenv("DATABASE_URL", "postgresql://solar:solar@localhost:5432/solar_line"))
    p.add_argument("--interval", type=float, default=float(os.getenv("ANALYTICS_POLL_S", "5")))
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    try:
        run(args.db, args.interval)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
