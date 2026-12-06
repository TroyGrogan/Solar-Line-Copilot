# Collector

Polls the line simulator over Modbus TCP and writes what changed to PostgreSQL. It creates the tables on start (`backend/db/schema.sql`, safe to re-run).

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
PYTHONPATH=../simulator .venv/bin/python -m collector.main --db postgresql://solar:solar@localhost:5432/solar_line
```

Options (flag or env var): `--sim-host` `SIM_HOST` (localhost), `--sim-port` `SIM_PORT` (5020), `--db` `DATABASE_URL`, `--interval` `POLL_S` (real seconds between polls, default 1). It reuses `sim/peek.py` to read registers, so the simulator package must be on `PYTHONPATH`. Docker Compose sets this up.

## Tables

| Table | One row per | Used for |
|---|---|---|
| `readings` | station per poll: state, fault code, counters, platen temperature | trends, OEE counts |
| `machine_states` | interval a station spent in one state (`started_at` → `ended_at`, open while it lasts) | availability, downtime by fault code |
| `module_steps` | module × station: result, cycle time, laminator peak temperature, Pmax/Voc/Isc | traceability: a serial's path through the line |
| `work_orders` | work order, pulled from the ERP by `backend/erp` | linking modules to orders |

Tracing a reject back to its cause:

```sql
SELECT station, completed_at, result, cycle_s, lam_peak_c, pmax_w
FROM module_steps WHERE serial = 'SN-000034' ORDER BY completed_at;
```

```
 STR-01 | 21:05:13 | pass   | 40 |       |
 LAM-01 | 21:06:34 | pass   | 44 | 152.2 |
 IVT-01 | 21:07:14 | reject | 39 |       | 399.0
```

## How it works

`collector/tracker.py` diffs each snapshot against the previous one. It has no I/O and is tested without a network or database. `collector/store.py` writes one poll in one transaction. `collector/main.py` is the loop.

- **Time is the simulator's clock** (`sim_time`), not the wall clock, so a 10× run still records 40 s cycles.
- **A module step is a counter increase.** When `cycles` goes up by one, the `last_serial` / `last_result` registers describe the module that just finished. If it goes up by more than one between polls, the earlier serials were never visible. This gets logged as a warning, not guessed at. Keep `interval × speed` well under the ~38 s shortest cycle.
- **States are intervals, not samples.** A change closes the open interval and opens a new one. A partial unique index allows only one open interval per station. A restarted collector re-reports every state, and repeating the current state is a no-op, so restarts don't split intervals.
- **Staleness.** If the heartbeat register stops changing for 10 s, it logs that the data is stale and writes nothing until it moves again.
- **Simulator restarts.** If `sim_time` goes backwards, the tracker starts over. A restarted simulator numbers serials from 1 again, so a serial that already has a step at that station is logged and skipped. Use the simulator's `--first-serial` to continue numbering.
- **Work orders.** Each module goes to the oldest open work order. Orders come from the ERP sync (`backend/erp`). With none open, modules are recorded without one, and the collector warns once that the sync may not be running.
- **Failures.** If the simulator or the database is unreachable, it retries every 2 s.

Readings come in at one row per station per poll, so resolution is `interval × speed` simulated seconds. That's fine for trends; counts and states come from counters and intervals, not from sampling.

## Tests

```bash
.venv/bin/pytest
```

The tracker tests always run. The store tests need a PostgreSQL to write to. Each one works in its own throwaway schema:

```bash
TEST_DATABASE_URL=postgresql://solar:solar@localhost:5432/solar_line .venv/bin/pytest
```
