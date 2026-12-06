"""Print a shift's OEE, downtime and alerts.

    python -m analytics.report              # the current shift so far
    python -m analytics.report --previous   # the shift before it
"""

import argparse
import os
from datetime import datetime, timedelta, timezone

import psycopg

from . import store
from .oee import oee
from .plant import NAMES, plant_tz, shift_window


def pct(x):
    return "  —  " if x is None else f"{x:6.1%}"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--db", default=os.getenv("DATABASE_URL", "postgresql://solar:solar@localhost:5432/solar_line"))
    p.add_argument("--previous", action="store_true", help="report the previous shift")
    args = p.parse_args()

    tz = plant_tz()
    with psycopg.connect(args.db) as conn:
        now = store.latest_ts(conn) or datetime.now(timezone.utc)
        number, start, end = shift_window(now, tz)
        if args.previous:
            number, start, end = shift_window(start - timedelta(seconds=1), tz)
        result = oee(conn, start, end)
        alerts = store.alerts_between(conn, start, end)

    print(f"Shift {number} · {start:%a %d %b %H:%M}–{end:%H:%M} ({tz})")
    if result is None:
        print("No line data in this shift.")
        return
    hours = result["planned_s"] / 3600
    print(f"Scored {hours:.1f} h, {result['start'].astimezone(tz):%H:%M}–{result['end'].astimezone(tz):%H:%M}\n")
    print(f"{'':12}{'OEE':>7}{'Avail':>7}{'Perf':>7}{'Qual':>7}{'Good':>7}{'Reject':>7}{'Down':>8}")
    rows = [("Line", result)] + [(NAMES[t], s) for t, s in result["stations"].items()]
    for name, r in rows:
        print(f"{name:12}{pct(r['oee'])} {pct(r['availability'])} {pct(r['performance'])} {pct(r['quality'])}"
              f"{r['good']:7}{r['reject']:7}{r['downtime_s'] / 60:6.0f} m")

    if result["downtime"]:
        print("\nDowntime")
        for d in result["downtime"]:
            print(f"  {d['seconds'] / 60:5.1f} m  {d['station']}  {d['reason']}")

    print(f"\nAlerts ({len(alerts)})")
    for a in alerts:
        span = f"{a['started_at'].astimezone(tz):%H:%M}–" + (f"{a['ended_at'].astimezone(tz):%H:%M}" if a["ended_at"] else "now  ")
        print(f"  {span}  {a['severity']:4}  {a['station']}  {a['title']} · {a['detail']}")


if __name__ == "__main__":
    main()
