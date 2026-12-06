"""The ERP as the sync job sees it: two operations behind an interface.

`ERP` is all the sync uses. `NetSuiteStyle` implements it over the mock's REST API.
A client for a real NetSuite account implements the same two methods: OAuth 2.0
instead of no auth, SuiteQL to list open orders, and its status codes. The sync job
doesn't change.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import httpx


@dataclass
class WorkOrder:
    erp_id: str  # the ERP's internal id
    number: str  # the order number people use, e.g. WO-2612-001
    product: str
    quantity: int
    built: int  # completed quantity, as the ERP has it
    status: str  # released | in_process | built
    created_at: datetime


class ERP(Protocol):
    system: str

    def work_orders(self) -> list[WorkOrder]:
        """Every work order the line should know about."""

    def report_completion(self, order: WorkOrder, key: str, quantity: int, at: datetime) -> None:
        """Record `quantity` finished modules against the order. Idempotent: the same key replaces, never adds."""


STATUS = {"released": "released", "inProcess": "in_process", "built": "built"}


class NetSuiteStyle:
    system = "NetSuite-style mock"
    base = "/services/rest/record/v1"

    def __init__(self, url: str | httpx.Client, timeout: float = 10):
        # A Client can be passed in: the tests hand over one wired straight to the mock app.
        self.http = url if isinstance(url, httpx.Client) else httpx.Client(base_url=url, timeout=timeout)

    def work_orders(self) -> list[WorkOrder]:
        r = self.http.get(f"{self.base}/workOrder")
        r.raise_for_status()
        return [WorkOrder(w["id"], w["tranId"], w["assemblyItem"]["refName"], w["quantity"], w["built"],
                          STATUS[w["status"]["id"]], datetime.fromisoformat(w["dateCreated"]))
                for w in r.json()["items"]]

    def report_completion(self, order: WorkOrder, key: str, quantity: int, at: datetime) -> None:
        r = self.http.put(f"{self.base}/workOrderCompletion/eid:{key}",
                          json={"createdFrom": {"id": order.erp_id}, "quantity": quantity, "tranDate": at.isoformat()})
        r.raise_for_status()
