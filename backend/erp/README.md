# ERP

A NetSuite-style mock ERP and the job that keeps the line in step with it. Work orders come from the ERP. Finished modules go back to it as completions.

| File | What |
|---|---|
| `erp/client.py` | `ERP`, the interface the sync uses, and `NetSuiteStyle`, its implementation over the mock's REST API |
| `erp/sync.py` | The sync job: pull work orders, push completions, record how it went |
| `erp/mock.py` | The mock ERP (FastAPI), with state in a JSON file |

```
            pull work orders                                    finished modules
Mock ERP ─────────────────────▶ erp.sync ──▶ work_orders ──▶ Collector assigns each module
(REST)   ◀───────────────────── (every 30 s)   erp_sync       to the oldest open order
            push completions                     │
                                                 ▼
                                    API /erp/status ──▶ UI: sidebar, Shift report
```

## The interface

The sync job only uses `ERP`, which has two methods:

```python
class ERP(Protocol):
    system: str
    def work_orders(self) -> list[WorkOrder]: ...
    def report_completion(self, order: WorkOrder, key: str, quantity: int, at: datetime) -> None: ...
```

`NetSuiteStyle` implements it over the mock. **A real NetSuite client would implement the same two methods, and the sync job wouldn't change.** It would differ in:

- **Auth:** OAuth 2.0 (client credentials, certificate-signed) instead of none.
- **Listing:** NetSuite's record list returns only links, so open orders would come from one SuiteQL query (`POST /services/rest/query/v1/suiteql`).
- **Completions:** a `workOrderCompletion` upserted by external ID, the same as the mock.

The mock's URLs follow NetSuite's REST record API (`/services/rest/record/v1/workOrder`), and its 404s use NetSuite's error shape. It's simpler in three ways: the list returns full records, statuses are plain names, and there's no auth.

## How the sync works

Each cycle (`ERP_SYNC_S`, default 30 s):

1. **Pull.** Upsert every ERP work order into `work_orders`: quantity, the ERP's built count, and status. An order the ERP calls built becomes `complete`, and the collector starts assigning modules to the next open order.
2. **Push.** Count finished modules (passed IV test, the last station) per work order per hour of line time. Each hour is one completion, upserted with the external ID `<order>.<hour>`, e.g. `WO-2612-001.20261206T19`.
3. **Record.** Write the outcome to `erp_sync` (last attempt, last success, error). The API reads it for the ERP status.

**Why it never double-counts.** A completion is a total for its hour, sent with a fixed key, never a "+5". Sending the same hour twice replaces it. A retry after a timeout, a restart, or an hour still filling up all end in the same count. The job remembers what it last sent, so only hours that changed go out. After a restart it re-sends every hour once, and the upsert absorbs it.

**When the ERP is down,** the cycle fails as a whole and is retried on the next one. Modules keep going to the last known open order, and the UI shows "Sync failing" with the reason. When the ERP comes back, the next cycle catches up, because the counts come from `module_steps`, not from a queue.

**The planner.** The mock also plays the production planner: when every order is built, it releases the next one. A long demo never runs out of work.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn --factory erp.mock:app --port 8100
```

```bash
.venv/bin/python -m erp.sync --db postgresql://solar:solar@localhost:5432/solar_line
```

The mock keeps its state in `ERP_DATA` (default `erp-data.json`). On first start it releases three orders of SLC-400M (1500, 1200, 1800). Delete the file to start over. The sync's options (flag or env var) are `--db` `DATABASE_URL`, `--erp` `ERP_URL` (http://localhost:8100), and `--interval` `ERP_SYNC_S` (30).

Look at it from the ERP's side:

```bash
curl -s localhost:8100/services/rest/record/v1/workOrder
```

## Tests

```bash
TEST_DATABASE_URL=postgresql://solar:solar@localhost:5432/solar_line .venv/bin/pytest
```

The mock's tests always run. The sync tests run the real sync against the real mock, in process, with no network, and need a database: pull, idempotent pushes, rollover to the next order, and an ERP outage.
