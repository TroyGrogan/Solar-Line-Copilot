"""A NetSuite-style mock ERP: work orders, and the completions reported against them.

    uvicorn --factory erp.mock:app --port 8100

URLs follow NetSuite's REST record API (/services/rest/record/v1/...), and a
completion is upserted by external ID (PUT .../workOrderCompletion/eid:<id>), the
way NetSuite does it, so sending the same completion twice changes nothing.
Simplified from the real thing: the list returns full records, statuses are plain
names, and there is no authentication. State is kept in a JSON file (ERP_DATA).

It also plays the production planner: when the last open order is built, it
releases the next one, so a long demo never runs out of work.
"""

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

BASE = "/services/rest/record/v1"
PRODUCT = "SLC-400M"
SEED = [1500, 1200, 1800]  # quantities of the orders released on first start


class Ref(BaseModel):
    id: str


class Completion(BaseModel):
    createdFrom: Ref
    quantity: int = Field(ge=0)
    tranDate: datetime


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_app(path: Path, seed: list[int] = SEED) -> FastAPI:
    app = FastAPI(title="Mock ERP (NetSuite-style)")
    lock = threading.Lock()  # endpoints run in a thread pool

    def save(state):
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1))
        tmp.replace(path)  # never a half-written file

    def release(state, quantity):
        n = len(state["work_orders"]) + 1
        erp_id = str(100 + n)
        state["work_orders"][erp_id] = {
            "id": erp_id, "tranId": f"WO-{datetime.now(timezone.utc):%y%m}-{n:03d}",
            "assemblyItem": {"id": PRODUCT, "refName": PRODUCT}, "quantity": quantity, "built": 0,
            "status": {"id": "released", "refName": "Released"}, "dateCreated": _now(),
        }

    if path.exists():
        state = json.loads(path.read_text())
    else:
        state = {"work_orders": {}, "completions": {}}
        for q in seed:
            release(state, q)
        save(state)

    def not_found(what: str):
        # NetSuite's error shape: RFC 9457 problem details with o:errorDetails
        raise HTTPException(404, {"type": "https://www.rfc-editor.org/rfc/rfc9110.html#section-15.5.5",
                                  "title": "Record Not Found", "status": 404,
                                  "o:errorDetails": [{"detail": f"{what} does not exist.", "o:errorCode": "NONEXISTENT_ID"}]})

    @app.get(f"{BASE}/workOrder")
    def list_work_orders():
        items = list(state["work_orders"].values())
        return {"count": len(items), "hasMore": False, "items": items}

    @app.get(f"{BASE}/workOrder/{{erp_id}}")
    def get_work_order(erp_id: str):
        if erp_id not in state["work_orders"]:
            not_found(f"Work order {erp_id}")
        return state["work_orders"][erp_id]

    @app.put(f"{BASE}/workOrderCompletion/eid:{{external_id}}", status_code=204)
    def upsert_completion(external_id: str, c: Completion):
        with lock:
            wo = state["work_orders"].get(c.createdFrom.id)
            if wo is None:
                not_found(f"Work order {c.createdFrom.id}")
            state["completions"][external_id] = {"externalId": external_id, "createdFrom": wo["id"],
                                                 "quantity": c.quantity, "tranDate": c.tranDate.isoformat()}
            wo["built"] = sum(x["quantity"] for x in state["completions"].values() if x["createdFrom"] == wo["id"])
            if wo["built"] >= wo["quantity"]:
                wo["status"] = {"id": "built", "refName": "Built"}
            elif wo["built"]:
                wo["status"] = {"id": "inProcess", "refName": "In Process"}
            if all(w["status"]["id"] == "built" for w in state["work_orders"].values()):
                release(state, seed[len(state["work_orders"]) % len(seed)])  # the planner's next order
            save(state)

    return app


def app() -> FastAPI:
    return create_app(Path(os.getenv("ERP_DATA", "erp-data.json")))
