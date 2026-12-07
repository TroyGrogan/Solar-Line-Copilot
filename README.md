# Solar Line Copilot

A simulated solar module production line streams machine data over Modbus. Python collects it into PostgreSQL, computes OEE and quality alerts, traces every module by serial number, and syncs with a mock ERP. An AI agent answers questions using live line data plus RAG over datasheets and SOPs.

> **Status: every part is live.** The simulated line flows through the collector and analytics into the API and UI: OEE, station status, alerts, module traces and the shift report are real. The Documents screen searches real datasheets and SOPs. Ask Copilot runs an agent (Claude or OpenAI) that answers by calling tools over the line data and documents, and writes the shift report's actions for the next shift. Work orders come from a NetSuite-style mock ERP, and finished modules are pushed back to it.

## Solar Production Line Overview
<img width="1920" height="958" alt="1 ) Solar Line Copilot Overview Screenshot" src="https://github.com/user-attachments/assets/e16c6988-3a24-4a00-bf53-da93f1fda57b" />

## Module Trace
<img width="1920" height="958" alt="2 ) Module Trace" src="https://github.com/user-attachments/assets/23346c1e-c568-4c8b-adac-c9c52b222cf1" />

## Alerts
<img width="1920" height="958" alt="3 ) Alerts Screenshot" src="https://github.com/user-attachments/assets/33f1ae5d-c2ed-4663-9954-3dc746590e22" />

## Solar Panel Data Documents
<img width="1920" height="957" alt="4 ) Documents Screenshot" src="https://github.com/user-attachments/assets/f6c4bc64-9a73-4adb-8d86-ef05dbe37f38" />

## Ask Copilot (AI APIs and RAG functionality)
<img width="1914" height="959" alt="5 ) Ask Copilot Screenshot" src="https://github.com/user-attachments/assets/a11450f0-2c54-4e19-853c-cc5d548a3646" />

## Shift Report
<img width="1920" height="958" alt="6 ) Shift report Screenshot 1" src="https://github.com/user-attachments/assets/b1805546-b3ce-46ef-a8a7-63a4307f863d" />

<img width="1920" height="911" alt="7 ) Shift report Screenshot 2" src="https://github.com/user-attachments/assets/6fd84fb5-0f37-4332-9e01-c56f837eda4c" />

<img width="1920" height="958" alt="8 ) Shift report Screenshot 3" src="https://github.com/user-attachments/assets/977cfff4-da9d-4c26-a6c0-76334e48b2c2" />

## Architecture

<img width="1620" height="880" alt="architecture" src="https://github.com/user-attachments/assets/97aa8a12-ecbc-4f18-a6b2-af8fc948e840" />


| Folder | Part | Status |
|---|---|---|
| `backend/simulator/` | Stringer, laminator, IV tester exposed as Modbus TCP registers (`pymodbus`) | **done**: faults, drift, interlock, register map |
| `backend/collector/` | Polls registers, writes readings, machine states, module steps, work orders to PostgreSQL | **done**: traceability, state intervals, gap and staleness warnings |
| `backend/analytics/` | OEE = Availability × Performance × Quality, rule alerts, anomaly detection | **done**: shift OEE with downtime reasons, alert worker, rolling z-score |
| `backend/rag/` | Datasheet + SOP ingestion, spec extraction, retrieval | **done**: 14 documents (8 read by OCR), 297 specs with source lines, BM25 retrieval (hit@3 12/13 on its eval) |
| `backend/api/` | FastAPI: `/oee`, `/stations`, `/modules/{serial}/trace`, `/alerts`, `/documents`, `/ask`, shift report; the agent | **done**: agent with 4 tools over Anthropic or OpenAI ([how it works](backend/api/README.md)) |
| `backend/erp/` | NetSuite-style mock REST service and sync job | **done**: work orders in, hourly completions out, idempotent; behind an interface a real NetSuite client could implement ([how it works](backend/erp/README.md)) |
| `frontend/` | Operator UI: Overview, Ask Copilot, Module trace, Alerts, Documents, Shift report | **live** |

## Run it

### With Docker

```bash
cp .env.example .env
docker compose up --build
```

Open http://localhost:5173. The API docs are at http://localhost:8000/docs.

The UI follows the line's own clock, which runs ahead of the wall clock when the simulator is sped up (10× in Docker): "2nd shift" means the line's most recent 14:00–22:00. The shift selector picks the most recent 1st, 2nd or 3rd shift. Set `PLANT_TZ` in `.env` for the plant's time zone.

### Without Docker

Needs Python 3.12+, Node 20+ and a local PostgreSQL. Run each service in its own terminal, starting from the project root.

One-time setup:

```bash
psql -d postgres -c "CREATE ROLE solar LOGIN PASSWORD 'solar'" && createdb -O solar solar_line
```

```bash
for d in backend/simulator backend/collector backend/analytics backend/rag backend/erp backend/api; do (cd $d && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt); done
```

Or install every service's packages at once into one `.venv` at the project root, from the root `requirements.txt`. If you do, activate that one (`source ../../.venv/bin/activate` from a service folder) instead of each service's own `.venv` in the commands below:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

```bash
cd frontend && npm install
```

Then start everything in one terminal (Ctrl+C stops it all):

```bash
./dev.sh
```

Open http://localhost:5173. `dev.sh` reads `.env` (your API keys, `PLANT_TZ`, `ERP_SYNC_S`), points `DATABASE_URL` at your local PostgreSQL, loads the documents, and starts the seven services below with each output line labeled by service. `SIM_SPEED=30 ./dev.sh` runs the line faster.

Or run each service in its own terminal:

```bash
cd backend/simulator && source .venv/bin/activate && python -m sim.server --speed 10
```

```bash
cd backend/erp && source .venv/bin/activate && uvicorn --factory erp.mock:app --port 8100
```

```bash
cd backend/erp && source .venv/bin/activate && python -m erp.sync
```

```bash
cd backend/collector && source .venv/bin/activate && PYTHONPATH=../simulator python -m collector.main
```

```bash
cd backend/analytics && source .venv/bin/activate && PYTHONPATH=../simulator python -m analytics.main
```

Load the documents once (and again whenever `backend/rag/sources/` changes):

```bash
cd backend/rag && .venv/bin/python -m rag.ingest
```

```bash
cd backend/api && source .venv/bin/activate && PYTHONPATH=../analytics:../simulator:../rag uvicorn app.main:app --reload
```

For a shift's OEE, downtime and alerts on the command line: `cd backend/analytics && PYTHONPATH=../simulator .venv/bin/python -m analytics.report`.

```bash
cd frontend && npm run dev
```

## Tests

```bash
cd backend/api && TEST_DATABASE_URL=postgresql://solar:solar@localhost:5432/solar_line .venv/bin/pytest
```

```bash
cd backend/simulator && .venv/bin/pytest
```

```bash
cd backend/collector && TEST_DATABASE_URL=postgresql://solar:solar@localhost:5432/solar_line .venv/bin/pytest
```

```bash
cd backend/analytics && TEST_DATABASE_URL=postgresql://solar:solar@localhost:5432/solar_line .venv/bin/pytest
```

```bash
cd backend/rag && TEST_DATABASE_URL=postgresql://solar:solar@localhost:5432/solar_line .venv/bin/pytest
```

```bash
cd backend/erp && TEST_DATABASE_URL=postgresql://solar:solar@localhost:5432/solar_line .venv/bin/pytest
```

Without `TEST_DATABASE_URL` the database tests are skipped.

CI runs the API, simulator, collector, analytics, RAG and ERP tests (all but the simulator's with a Postgres service) and the frontend build on every push (`.github/workflows/ci.yml`).

## API keys

The agent supports both the Anthropic and OpenAI APIs; Ask Copilot picks the provider, model and effort per question. The default provider is the one with a key in `.env` (Anthropic if both have one). Without a key, `/ask` says which one is missing, and the rest of the app works as before.

- **Docker:** put `ANTHROPIC_API_KEY` (and `OPENAI_API_KEY` for OpenAI) in `.env`. It's never committed; see `.gitignore`.
- **Without Docker:** `./dev.sh` reads the same `.env`. If you start the API by hand instead, `export` the keys in its terminal first (or run `ant auth login` for Anthropic).

Set a monthly spend limit on each provider's console.

## Design

The UI follows the Solar Line Copilot design system: tokens in `frontend/src/styles/tokens.css`, components in `frontend/src/components/`. Gray means normal and color means news: amber for warnings, red-orange for faults, blue only for actions and the copilot.
