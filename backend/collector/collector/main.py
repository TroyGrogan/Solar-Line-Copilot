"""Poll the line simulator over Modbus TCP and write what changed to PostgreSQL.

    python -m collector.main

Settings (flag or env var): --sim-host SIM_HOST, --sim-port SIM_PORT,
--db DATABASE_URL, --interval POLL_S (real seconds between polls).
"""

import argparse
import logging
import os
import time

import psycopg
from pymodbus.client import ModbusTcpClient
from pymodbus.exceptions import ModbusException

from sim.peek import read_all

from . import store
from .tracker import Tracker

log = logging.getLogger("collector")

RETRY_S = 2.0   # wait after a failed read or DB connect
STALE_S = 10.0  # real seconds without a new heartbeat before we call the data stale


def connect_db(url: str) -> psycopg.Connection:
    while True:
        try:
            return psycopg.connect(url, autocommit=True)
        except psycopg.OperationalError as e:
            log.warning("Database not reachable yet (%s); retrying", str(e).strip().splitlines()[0])
            time.sleep(RETRY_S)


def run(sim_host: str, sim_port: int, db_url: str, interval: float) -> None:
    conn = connect_db(db_url)
    store.apply_schema(conn)
    client = ModbusTcpClient(sim_host, port=sim_port)
    tracker = Tracker()
    last_new = time.monotonic()
    stale = unassigned = False
    log.info("Polling %s:%d every %.1f s into %s", sim_host, sim_port, interval, conn.info.dbname)

    while True:
        try:
            if not client.connected and not client.connect():
                raise ConnectionError(f"can't connect to {sim_host}:{sim_port}")
            data = read_all(client)
        except (ModbusException, ConnectionError, RuntimeError) as e:
            log.warning("Simulator read failed: %s", e)
            client.close()
            time.sleep(RETRY_S)
            continue

        batch = tracker.update(data)
        if batch is None:
            if not stale and time.monotonic() - last_new > STALE_S:
                log.warning("Heartbeat hasn't changed for %.0f s: the line's data is stale", STALE_S)
                stale = True
        else:
            if stale:
                log.info("Heartbeat moving again")
            last_new, stale = time.monotonic(), False
            order = store.open_work_order(conn)
            if order is None and batch.steps and not unassigned:
                log.warning("No open work order: modules are recorded without one. Is the ERP sync running?")
                unassigned = True
            elif order is not None:
                unassigned = False
            warnings = batch.warnings + store.save(conn, batch, order)
            for w in warnings:
                log.warning(w)
            for c in batch.state_changes:
                log.info("%s %s%s", c["station"], c["state"], f" (fault {c['fault_code']})" if c["fault_code"] else "")
            for s in batch.steps:
                if s["station"] == "IVT-01":
                    log.info("%s %s at IV test, Pmax %.1f W", s["serial"], s["result"], s["pmax_w"])

        time.sleep(interval)


def main() -> None:
    p = argparse.ArgumentParser(description="Collect line data from Modbus into PostgreSQL")
    p.add_argument("--sim-host", default=os.getenv("SIM_HOST", "localhost"))
    p.add_argument("--sim-port", type=int, default=int(os.getenv("SIM_PORT", "5020")))
    p.add_argument("--db", default=os.getenv("DATABASE_URL", "postgresql://solar:solar@localhost:5432/solar_line"))
    p.add_argument("--interval", type=float, default=float(os.getenv("POLL_S", "1.0")))
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    try:
        run(args.sim_host, args.sim_port, args.db, args.interval)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
