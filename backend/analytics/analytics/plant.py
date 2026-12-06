"""The plant's fixed facts: stations, ideal cycle times, spec limits, shifts.

On a real line these come from machine specs and SOPs. Fault names come from
the register map, the same source the PLC documentation would be.
"""

import os
from datetime import datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo

from sim.registers import FAULTS

NAMES = {"STR-01": "Stringer", "LAM-01": "Laminator", "IVT-01": "IV tester"}
IDEAL_CYCLE_S = {"STR-01": 40.0, "LAM-01": 42.0, "IVT-01": 38.0}
BOTTLENECK = max(IDEAL_CYCLE_S, key=IDEAL_CYCLE_S.get)  # the slowest station sets the line's pace
OUTPUT_STATION = "IVT-01"                         # a module is finished when it passes IV test

PLATEN_SPEC_C = (145.0, 150.0)                    # SOP limits for the laminator platen
INTERLOCK = ("LAM-01", 3)                         # platen over-temperature: the laminator stopped itself

SHIFT_START_HOURS = (6, 14, 22)                   # three 8 h shifts, plant local time


def fault_reason(station: str, code: int) -> str:
    return FAULTS.get(station, {}).get(code, f"Fault {code}")


def plant_tz() -> tzinfo:
    """PLANT_TZ (e.g. America/Chicago), else this machine's local zone."""
    name = os.getenv("PLANT_TZ")
    return ZoneInfo(name) if name else datetime.now().astimezone().tzinfo


def shift_window(ts: datetime, tz: tzinfo) -> tuple[int, datetime, datetime]:
    """(shift number 1-3, start, end) of the shift that contains ts."""
    local = ts.astimezone(tz)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    starts = [midnight - timedelta(hours=24 - SHIFT_START_HOURS[-1])]
    starts += [midnight + timedelta(hours=h) for h in SHIFT_START_HOURS]
    start = max(s for s in starts if s <= local)
    return SHIFT_START_HOURS.index(start.hour) + 1, start, start + timedelta(hours=8)
