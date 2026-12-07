"""The agent's four tools: the same queries the UI's endpoints run, described for an LLM.

A tool returns (data for the model, one-line summary for the UI, sources to cite).
Anything the model gets wrong (an unknown serial, a shift that doesn't exist, a
malformed argument) raises ToolError: the message goes back to the model as an error
result, so it can correct itself instead of the request failing.
"""

import re

import psycopg

from . import library, line

SHIFT = {"type": "integer", "enum": [1, 2, 3],
         "description": "1st (06:00–14:00), 2nd (14:00–22:00) or 3rd (22:00–06:00); the most recent such shift. "
                        "Omit for the current shift."}

SPECS = [
    {
        "name": "get_oee",
        "description": "OEE for Line 1 over one shift: availability, performance, quality, good and rejected module "
                       "counts, downtime by station and reason, each station's own figures, and the previous shift's "
                       "OEE for comparison. Use it for any question about output, OEE, downtime or a drop between shifts.",
        "input_schema": {"type": "object", "properties": {"shift": SHIFT}, "required": [], "additionalProperties": False},
    },
    {
        "name": "list_alerts",
        "description": "Alerts on Line 1 from the last 24 hours plus any still active, newest first: rule alerts "
                       "(laminator platen out of spec, station faults, reject-rate spikes) and anomaly alerts (a signal "
                       "moving away from its normal behaviour). Each has a time span, station, severity and detail.",
        "input_schema": {"type": "object", "properties": {
            "shift": {**SHIFT, "description": "Only alerts overlapping this shift. Omit for all of the last 24 h."},
            "severity": {"type": "string", "enum": ["crit", "warn", "info"], "description": "Only this severity."},
        }, "required": [], "additionalProperties": False},
    },
    {
        "name": "trace_module",
        "description": "One module's path through the line by serial number (e.g. SN-000123): each station's time, "
                       "result and readings (laminator platen peak, IV test Pmax/Voc/Isc), and how it compares with "
                       "the product's nameplate.",
        "input_schema": {"type": "object", "properties": {
            "serial": {"type": "string", "description": "Serial number, e.g. SN-000123"},
        }, "required": ["serial"], "additionalProperties": False},
    },
    {
        "name": "search_docs",
        "description": "Keyword search over the document library: the SLC-400M datasheet (the product Line 1 builds), "
                       "SOP-LAM-002 (laminator), SOP-IVT-001 (IV test and binning), and public datasheets from "
                       "Tesla, Canadian Solar, GameChange and Hounen Solar (eight module series). Returns the best-matching passages with their document "
                       "and page or section. Use specific terms (e.g. 'temperature coefficient Pmax SLC-400M').",
        "input_schema": {"type": "object", "properties": {
            "query": {"type": "string"},
            "k": {"type": "integer", "description": "How many passages, 1–8 (default 4)."},
        }, "required": ["query"], "additionalProperties": False},
    },
]
NAMES = [s["name"] for s in SPECS]


class ToolError(Exception):
    pass


def pct(x):
    return "—" if x is None else f"{x:.1%}"


def get_oee(conn: psycopg.Connection, shift: int | None = None):
    o = line.shift_oee(conn, shift)
    if o is None:
        raise ToolError(f"No line data for shift {shift} yet." if shift else "No line data yet.")
    prev = f" · previous shift {pct(o['previous_shift_oee'])}" if o["previous_shift_oee"] is not None else ""
    summary = (f"Shift {o['shift']}: OEE {pct(o['oee'])} · A {pct(o['availability'])} · P {pct(o['performance'])} · "
               f"Q {pct(o['quality'])}{prev}")
    return o, summary, [f"get_oee · Line 1 · shift {o['shift']}"]


def list_alerts(conn: psycopg.Connection, shift: int | None = None, severity: str | None = None):
    alerts = line.alerts(conn, severity, None)
    if shift:
        window = line.find_shift(conn, shift)
        if window is None:
            raise ToolError("No line data yet.")
        _, start, end, _ = window
        alerts = [a for a in alerts if a["started_at"] < end and (a["ended_at"] is None or a["ended_at"] > start)]
    crit = sum(a["severity"] == "crit" for a in alerts)
    summary = f"{len(alerts)} alert{'s' if len(alerts) != 1 else ''}" + (f" · {crit} critical" if crit else "")
    if alerts:
        summary += f" · latest: {alerts[0]['station']} {alerts[0]['title'].lower()} {alerts[0]['time']}"
    where = f"shift {shift}" if shift else "last 24 h"
    return alerts, summary, [f"list_alerts · Line 1 · {where}"]


def trace_module(conn: psycopg.Connection, serial: str):
    s = serial.strip().upper()
    if m := re.fullmatch(r"(?:SN-?)?(\d{1,6})", s):  # "123", "SN123" and "SN-000123" are the same module
        s = f"SN-{int(m.group(1)):06d}"
    t = line.trace(conn, s)
    if t is None:
        raise ToolError(f"No module {s}. Serials look like SN-000123.")
    pmax = f" · Pmax {t['pmax_w']} W" if t["pmax_w"] is not None else ""
    summary = f"{s}: {t['result']}{pmax} · {len(t['steps'])} station{'s' if len(t['steps']) != 1 else ''}"
    return t, summary, [f"trace_module · {s}"]


def search_docs(conn: psycopg.Connection, query: str, k: int = 4):
    found = library.search(conn, query, max(1, min(k, 8)))
    hits = found["results"]
    if not found["total_chunks"]:
        raise ToolError("The document library is empty: run rag.ingest.")
    sources = [f"{h['doc']} · " + (f"p.{h['page']}" if h["page"] else h["section"]) for h in hits]
    summary = f"{len(hits)} passages · top: {sources[0]}" if hits else "No matching passages"
    return hits, summary, sources


RUN = {"get_oee": get_oee, "list_alerts": list_alerts, "trace_module": trace_module, "search_docs": search_docs}


def run(conn: psycopg.Connection, name: str, args: dict):
    spec = next((s for s in SPECS if s["name"] == name), None)
    if spec is None:
        raise ToolError(f"There is no tool '{name}'. The tools are: {', '.join(NAMES)}.")
    schema = spec["input_schema"]
    unknown = sorted(set(args) - set(schema["properties"]))
    missing = sorted(set(schema["required"]) - set(args))
    if unknown or missing:
        raise ToolError(f"Bad arguments for {name}: " + "; ".join(
            ([f"unknown {', '.join(unknown)}"] if unknown else []) + ([f"missing {', '.join(missing)}"] if missing else [])))
    for key, value in args.items():
        allowed = schema["properties"][key].get("enum")
        if allowed and value not in allowed:
            raise ToolError(f"{name}: {key} must be one of {allowed}, not {value!r}.")
    return RUN[name](conn, **args)
