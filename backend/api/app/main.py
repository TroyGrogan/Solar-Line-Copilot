"""Solar Line Copilot API.

Line data (OEE, stations, alerts, traces, the shift report) comes from PostgreSQL:
the collector's tables and the analytics worker's alerts. Documents come from the
tables rag.ingest fills. /ask runs the agent (agent.py) over both. The ERP status is
still sample data (sample_data.py) until erp/ exists.
Endpoint paths and response shapes are the contract the web UI renders.
"""

import os
from typing import Literal

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from analytics.plant import NAMES
from analytics.store import apply_schema

from . import agent, library, line
from .providers import ProviderError
from . import sample_data as sample

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://solar:solar@localhost:5432/solar_line")

app = FastAPI(title="Solar Line Copilot API", version="0.2.0")
_schema_ready = False


def db():
    """A connection per request. The schema is applied once, so the API works before the collector has run."""
    global _schema_ready
    try:
        conn = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as e:
        raise HTTPException(503, f"Database unavailable: {str(e).strip().splitlines()[0]}")
    with conn:
        if not _schema_ready:
            apply_schema(conn)
            _schema_ready = True
        yield conn


Shift = Query(None, ge=1, le=3, description="1, 2 or 3: the most recent such shift. Default: the current one.")


def line_1(line: int = 1):
    if line != 1:
        raise HTTPException(404, f"No line {line}")


def no_data(what: str):
    return HTTPException(404, f"No line data for {what} yet")


@app.get("/health")
def health(conn=Depends(db)):
    current = line.current_shift(conn)
    if current is None:
        return {"ok": True, "data": "waiting", "now": None, "shift": None}
    return {"ok": True, "data": "live", "now": current[1], "shift": current[0]}


@app.get("/oee", dependencies=[Depends(line_1)])
def get_oee(shift: int | None = Shift, conn=Depends(db)):
    """OEE for one shift: Availability × Performance × Quality, with downtime by cause."""
    result = line.shift_oee(conn, shift)
    if result is None:
        raise no_data(f"shift {shift}" if shift else "this shift")
    return result


@app.get("/stations", dependencies=[Depends(line_1)])
def list_stations(shift: int | None = Shift, conn=Depends(db)):
    """Each station's live state, its counts for the shift, and its key signal over the shift."""
    result = line.stations(conn, shift)
    if result is None:
        raise no_data("the line")
    return result


@app.get("/stations/{station_id}/trend")
def station_trend(station_id: str, hours: float = Query(4, gt=0, le=24), conn=Depends(db)):
    if station_id not in NAMES:
        raise HTTPException(404, f"No station {station_id}")
    result = line.trend(conn, station_id, hours)
    if result is None:
        raise no_data(station_id)
    return result


@app.get("/alerts")
def list_alerts(severity: Literal["crit", "warn", "info"] | None = None, acknowledged: bool | None = None,
                conn=Depends(db)):
    """Alerts from the last 24 h of line time, plus any still active, newest first."""
    return line.alerts(conn, severity, acknowledged)


@app.post("/alerts/{alert_id}/ack")
def acknowledge_alert(alert_id: int, conn=Depends(db)):
    alert = line.acknowledge(conn, alert_id)
    if alert is None:
        raise HTTPException(404, f"No alert {alert_id}")
    return alert


@app.get("/modules/{serial}/trace")
def trace_module(serial: str, conn=Depends(db)):
    module = line.trace(conn, serial.strip().upper())
    if module is None:
        raise HTTPException(404, f"No module with serial {serial}")
    return module


@app.post("/reports/shift", dependencies=[Depends(line_1)])
def shift_report(shift: int | None = Shift, conn=Depends(db)):
    """The facts from the data, plus the agent's actions for the next shift."""
    report = line.shift_report(conn, shift)
    if report is None:
        raise no_data(f"shift {shift}" if shift else "this shift")
    try:
        report["sections"][2]["body"] = agent.next_shift_actions(conn, report)
    except ProviderError as e:
        report["sections"][2]["body"] = f"The copilot couldn't write this section: {e.message}"
    return report


@app.get("/documents")
def list_documents(conn=Depends(db)):
    return library.documents(conn)


@app.get("/documents/search")
def search_documents(q: str, k: int = Query(3, ge=1, le=20), conn=Depends(db)):
    return library.search(conn, q, k)


@app.get("/documents/{doc_id}")
def get_document(doc_id: str, conn=Depends(db)):
    doc = library.document(conn, doc_id)
    if doc is None:
        raise HTTPException(404, f"No document {doc_id}")
    return doc


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    provider: Literal["anthropic", "openai"] = agent.DEFAULT["provider"]
    model: str = agent.DEFAULT["model"]
    effort: Literal["low", "medium", "high"] = agent.DEFAULT["effort"]  # Claude: effort; OpenAI: reasoning effort


class ToolCall(BaseModel):
    name: str
    args: dict
    status: Literal["done", "error"]
    ms: int
    summary: str


class AskResponse(BaseModel):
    answer: str
    tool_calls: list[ToolCall]
    citations: list[str]
    provider: str
    model: str
    effort: str


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, conn=Depends(db)):
    """The agent answers with the line and document tools; the response lists every tool call and source."""
    try:
        return agent.answer(conn, req.question, req.provider, req.model, req.effort)
    except ProviderError as e:
        raise HTTPException(e.status, e.message)


@app.get("/erp/status")
def erp_status():
    return sample.ERP_STATUS
