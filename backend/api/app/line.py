"""Line data for the API, read from the collector's and analytics' tables.

Times are shown in the plant's zone (PLANT_TZ). "Now" is the line's own clock, the
latest reading, which runs ahead of the wall clock when the simulator is sped up.
A shift number means the most recent occurrence of that shift.
"""

from datetime import datetime, timedelta, tzinfo
from statistics import fmean

import psycopg
from psycopg.rows import dict_row

from analytics.oee import oee as compute_oee
from analytics.plant import BOTTLENECK, IDEAL_CYCLE_S, NAMES, OUTPUT_STATION, PLATEN_SPEC_C, plant_tz, shift_window
from analytics.store import alerts_between, latest_ts

OEE_TARGET = 0.85
ALERT_HISTORY = timedelta(hours=24)

# Nameplate values from the SLC-400M datasheet. rag/ will read these from the document itself.
NAMEPLATE = {"SLC-400M": {"pmax_w": (400.0, "400 W (0/+5 W)"), "voc_v": (37.10, "37.10 V"), "isc_a": (13.65, "13.65 A")}}

# What each station's card plots: (label, unit, table, column, time column).
SIGNALS = {
    "STR-01": ("Mean cycle", "s", "module_steps", "cycle_s", "completed_at"),
    "LAM-01": ("Platen temp", "°C", "readings", "platen_temp_c", "ts"),
    "IVT-01": ("Mean Pmax", "W", "module_steps", "pmax_w", "completed_at"),
}


def hm(ts: datetime, tz: tzinfo, seconds=False) -> str:
    return ts.astimezone(tz).strftime("%H:%M:%S" if seconds else "%H:%M")


def span(start: datetime, end: datetime | None, tz: tzinfo) -> str:
    return f"{hm(start, tz)}–{hm(end, tz)}" if end else f"since {hm(start, tz)}"


def r4(x):
    return None if x is None else round(x, 4)


def current_shift(conn: psycopg.Connection) -> tuple[int, datetime] | None:
    now = latest_ts(conn)
    return (shift_window(now, plant_tz())[0], now) if now else None


def find_shift(conn: psycopg.Connection, number: int | None):
    """(number, start, end, now) of the most recent shift `number` (default: the current one), or None without data."""
    now = latest_ts(conn)
    if now is None:
        return None
    tz = plant_tz()
    n, start, end = shift_window(now, tz)
    for _ in range(3):
        if number in (None, n):
            return n, start, end, now
        n, start, end = shift_window(start - timedelta(seconds=1), tz)
    raise ValueError(f"no shift {number}")


# --- OEE ---

def shift_oee(conn: psycopg.Connection, number: int | None) -> dict | None:
    found = find_shift(conn, number)
    if not found:
        return None
    n, start, end, _ = found
    r = compute_oee(conn, start, end)
    if r is None:
        return None
    tz = plant_tz()
    _, prev_start, prev_end = shift_window(start - timedelta(seconds=1), tz)
    prev = compute_oee(conn, prev_start, prev_end)

    neck = NAMES[BOTTLENECK].lower()
    neck_stops = [d for d in r["downtime"] if d["station"] == BOTTLENECK]
    down_min = round(r["downtime_s"] / 60)
    return {
        "line": 1,
        "shift": n,
        "window": {"start": hm(start, tz), "end": hm(end, tz)},
        "scored": {"start": r["start"], "end": r["end"]},
        "target": OEE_TARGET,
        "oee": r4(r["oee"]),
        "availability": r4(r["availability"]),
        "performance": r4(r["performance"]),
        "quality": r4(r["quality"]),
        "previous_shift_oee": r4(prev["oee"]) if prev else None,
        "good": r["good"],
        "reject": r["reject"],
        "downtime_min": down_min,
        "downtime": [{**d, "station_name": NAMES[d["station"]], "minutes": round(d["seconds"] / 60, 1)} for d in r["downtime"]],
        "stations": {tag: {k: r4(v) if isinstance(v, float) else v for k, v in s.items()} for tag, s in r["stations"].items()},
        "hints": {
            "availability": f"{down_min} min {neck} downtime, mostly {neck_stops[0]['reason'].lower()}"
                            if neck_stops else f"No {neck} stops",
            "performance": f"Ideal cycle {IDEAL_CYCLE_S[BOTTLENECK]:g} s ({neck})",
            "quality": f"{r['reject']} rejects at the {neck} and IV test",
        },
    }


# --- Stations ---

def series(conn, station: str, t0: datetime, t1: datetime, points: int) -> list[float]:
    """The station's signal over [t0, t1] as up to `points` evenly spaced averages."""
    _, _, table, col, tcol = SIGNALS[station]
    bucket = max(60.0, (t1 - t0).total_seconds() / points)
    rows = conn.execute(
        f"""SELECT floor(extract(epoch FROM {tcol} - %(t0)s) / %(b)s) AS b, avg({col})
            FROM {table} WHERE station = %(st)s AND {tcol} > %(t0)s AND {tcol} <= %(t1)s AND {col} IS NOT NULL
            GROUP BY b ORDER BY b""",
        {"t0": t0, "t1": t1, "b": bucket, "st": station},
    ).fetchall()
    return [round(v, 2) for _, v in rows]


def stations(conn: psycopg.Connection, number: int | None) -> list[dict] | None:
    found = find_shift(conn, number)
    if not found:
        return None
    _, start, end, now = found
    t1 = min(end, now)
    tz = plant_tz()
    with conn.cursor(row_factory=dict_row) as cur:
        states = {r["station"]: r for r in cur.execute(
            "SELECT station, state, fault_code FROM machine_states WHERE ended_at IS NULL")}
        counts = {r["station"]: r for r in cur.execute(
            """SELECT station, count(*) AS cycles, count(*) FILTER (WHERE result = 'pass') AS good,
                      count(*) FILTER (WHERE result = 'reject') AS reject
               FROM module_steps WHERE completed_at > %s AND completed_at <= %s GROUP BY station""", (start, t1))}
        platen = cur.execute(
            "SELECT platen_temp_c FROM readings WHERE station = 'LAM-01' ORDER BY ts DESC LIMIT 1").fetchone()
    alerts = alerts_between(conn, start, t1)

    out = []
    for tag, name in NAMES.items():
        label, unit, *_ = SIGNALS[tag]
        trend = series(conn, tag, start, t1, 24)
        if tag == "LAM-01":
            value = round(platen["platen_temp_c"], 1) if platen else None
        else:
            value = round(fmean(trend), 1) if trend else None
        mine = [a for a in alerts if a["station"] == tag]  # newest first
        state = states.get(tag, {}).get("state", "idle")
        if state == "fault":
            shown = "fault"
        elif any(a["ended_at"] is None for a in mine):
            shown = "warn"
        else:
            shown = "run" if state == "running" else "idle"
        c = counts.get(tag, {})
        out.append({
            "id": tag, "name": name, "state": shown,
            "cycles": c.get("cycles", 0), "good": c.get("good", 0), "reject": c.get("reject", 0),
            "metric": {"label": label, "value": value, "unit": unit},
            "trend": trend,
            "band": list(PLATEN_SPEC_C) if tag == "LAM-01" else None,
            "note": f"{mine[0]['title']} · {span(mine[0]['started_at'], mine[0]['ended_at'], tz)}" if mine else None,
        })
    return out


def trend(conn: psycopg.Connection, station: str, hours: float) -> dict | None:
    now = latest_ts(conn)
    if now is None:
        return None
    t0, tz = now - timedelta(hours=hours), plant_tz()
    label, unit, *_ = SIGNALS[station]
    return {"station": station, "label": label, "unit": unit, "from": hm(t0, tz), "to": hm(now, tz),
            "band": list(PLATEN_SPEC_C) if station == "LAM-01" else None,
            "values": series(conn, station, t0, now, 48)}


# --- Alerts ---

def _alert(a: dict, tz: tzinfo) -> dict:
    return {
        "id": a["id"], "severity": a["severity"], "kind": a["kind"], "title": a["title"], "detail": a["detail"],
        "station": a["station"], "time": span(a["started_at"], a["ended_at"], tz),
        "started_at": a["started_at"], "ended_at": a["ended_at"], "active": a["ended_at"] is None,
        "acknowledged": a["acknowledged"],
    }


def alerts(conn: psycopg.Connection, severity: str | None, acknowledged: bool | None) -> list[dict]:
    """The last 24 h of alerts, plus any still active, newest first."""
    now = latest_ts(conn)
    if now is None:
        return []
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            """SELECT * FROM alerts WHERE (started_at > %(since)s OR ended_at IS NULL)
                 AND (%(sev)s::text IS NULL OR severity = %(sev)s)
                 AND (%(ack)s::boolean IS NULL OR acknowledged = %(ack)s)
               ORDER BY started_at DESC, id DESC""",
            {"since": now - ALERT_HISTORY, "sev": severity, "ack": acknowledged},
        ).fetchall()
    tz = plant_tz()
    return [_alert(a, tz) for a in rows]


def acknowledge(conn: psycopg.Connection, alert_id: int) -> dict | None:
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute("UPDATE alerts SET acknowledged = true WHERE id = %s RETURNING *", (alert_id,)).fetchone()
    return _alert(row, plant_tz()) if row else None


# --- Traceability ---

def trace(conn: psycopg.Connection, serial: str) -> dict | None:
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            """SELECT m.*, w.product FROM module_steps m LEFT JOIN work_orders w ON w.id = m.work_order
               WHERE m.serial = %s ORDER BY m.completed_at""", (serial,)).fetchall()
    if not rows:
        return None
    tz = plant_tz()
    lo, hi = PLATEN_SPEC_C
    product = rows[0]["product"]
    plate = NAMEPLATE.get(product, {})
    by = {r["station"]: r for r in rows}

    steps = []
    for r in rows:
        tag, result, note = r["station"], r["result"], None
        readings = [{"label": "Cycle", "value": f"{r['cycle_s']:.1f} s"}]
        if tag == "LAM-01":
            hot = r["lam_peak_c"] is not None and r["lam_peak_c"] > hi
            if r["lam_peak_c"] is not None:
                readings.insert(0, {"label": "Platen peak", "value": f"{r['lam_peak_c']:.1f} °C", **({"tone": "sun"} if hot else {})})
            if hot:
                result = "warn" if result == "pass" else result
                note = f"Platen peaked at {r['lam_peak_c']:.1f} °C during this module's cycle, above the {hi:g} °C limit."
                alert = conn.execute(
                    """SELECT started_at FROM alerts WHERE rule = 'platen_out_of_spec' AND started_at <= %(end)s
                         AND (ended_at IS NULL OR ended_at >= %(start)s) ORDER BY started_at LIMIT 1""",
                    {"start": r["completed_at"] - timedelta(seconds=r["cycle_s"]), "end": r["completed_at"]},
                ).fetchone()
                if alert:
                    note += f" The out-of-spec alert from {hm(alert[0], tz)} covers it."
        if tag == OUTPUT_STATION:
            readings = [{"label": "Pmax", "value": f"{r['pmax_w']:.1f} W", **({"tone": "crit"} if result == "reject" else {})},
                        {"label": "Voc", "value": f"{r['voc_v']:.2f} V"},
                        {"label": "Isc", "value": f"{r['isc_a']:.2f} A"}]
            if result == "reject" and "pmax_w" in plate and r["pmax_w"] < plate["pmax_w"][0]:
                note = f"Below the {plate['pmax_w'][0]:g} W nameplate."
        steps.append({"station": NAMES.get(tag, tag), "tag": tag, "time": hm(r["completed_at"], tz, seconds=True),
                      "result": result, "readings": readings, "note": note})

    ivt, lam = by.get(OUTPUT_STATION), by.get("LAM-01")
    vs = []
    if ivt:
        for key, param, symbol, unit, fmt in [("pmax_w", "Max power", "Pmax", "W", ".1f"),
                                               ("voc_v", "Open-circuit voltage", "Voc", "V", ".2f"),
                                               ("isc_a", "Short-circuit current", "Isc", "A", ".2f")]:
            vs.append({"param": param, "symbol": symbol, "value": format(ivt[key], fmt), "unit": unit,
                       "source": plate[key][1] if key in plate else "—"})
    if lam and lam["lam_peak_c"] is not None:
        vs.append({"param": "Laminator peak", "value": f"{lam['lam_peak_c']:.1f}", "unit": "°C",
                   "source": f"{lo:g}–{hi:g} °C (SOP)", **({"tone": "sun"} if lam["lam_peak_c"] > hi else {})})

    rejected = any(r["result"] == "reject" for r in rows)
    return {
        "serial": serial,
        "result": "reject" if rejected else "pass" if ivt else "run",  # run: still on the line
        "pmax_w": round(ivt["pmax_w"], 1) if ivt else None,
        "product": product,
        "work_order": rows[0]["work_order"],
        "line": 1,
        "shift": shift_window(rows[-1]["completed_at"], tz)[0],
        "steps": steps,
        "vs_nameplate": vs,
    }


# --- Shift report ---

ORDINAL = {1: "1st", 2: "2nd", 3: "3rd"}


def shift_report(conn: psycopg.Connection, number: int | None) -> dict | None:
    """A factual summary from the data. The agent will write the narrative and recommendations."""
    o = shift_oee(conn, number)
    if o is None:
        return None
    n, start, end, now = find_shift(conn, o["shift"])
    tz = plant_tz()
    shift_alerts = [a for a in alerts_between(conn, start, min(end, now)) if a["severity"] != "info"][::-1]

    happened = [f"- {span(a['started_at'], a['ended_at'], tz)} · **{a['title']}** ({a['detail']})" for a in shift_alerts[:8]]
    happened += [f"- {d['station_name']} stopped {d['minutes']:g} min: {d['reason']}" for d in o["downtime"][:4]]
    pct = lambda x: "—" if x is None else f"{x:.1%}"
    impact = (f"OEE {pct(o['oee'])} (availability {pct(o['availability'])}, performance {pct(o['performance'])}, "
              f"quality {pct(o['quality'])})")
    impact += f" against {pct(o['previous_shift_oee'])} on the previous shift." if o["previous_shift_oee"] is not None else "."
    impact += f" {o['good']:,} good modules, {o['reject']} rejected."
    return {
        "title": f"Line 1 · {ORDINAL[n]} shift summary",
        "generated": hm(now, tz),
        "line": 1, "shift": n,
        "oee": o,
        "sections": [
            {"heading": "What happened", "body": "\n".join(happened) or "No alerts or stops this shift."},
            {"heading": "Impact", "body": impact},
            {"heading": "For next shift",
             "body": "The copilot will write recommendations here once the agent is connected. "
                     "Until then, start from the alerts and stops above."},
        ],
    }
