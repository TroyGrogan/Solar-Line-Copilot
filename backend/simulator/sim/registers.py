"""Modbus register map: the contract between the simulator and the collector.

All values are holding registers (function code 3) on device id 1.
Each register is an unsigned 16-bit word. Two rules cover everything:

- Decimals are scaled integers: 152.4 °C with scale 10 is stored as 1524.
- 32-bit values take two registers, high word first (big-endian word order).

A field is (offset, words, scale). Offsets are relative to the block's base address.
"""

BLOCK_WORDS = 30  # one block per station; plenty of room to add fields

LINE_BASE = 0
STATION_BASES = {"STR-01": 100, "LAM-01": 200, "IVT-01": 300}
TOTAL_WORDS = 400

LINE_FIELDS = {
    "sim_time": (0, 2, 1),   # simulated Unix time, seconds. Timestamp readings with this, not wall time.
    "speed": (2, 1, 1),      # how many simulated seconds pass per real second
    "heartbeat": (3, 1, 1),  # +1 every simulated second, wraps at 65535. If it stops changing, data is stale.
}

STATION_FIELDS = {
    "state": (0, 1, 1),         # 0 idle, 1 running, 2 fault
    "fault_code": (1, 1, 1),    # 0 none; see FAULTS
    "cycles": (2, 2, 1),        # modules completed (good + reject)
    "good": (4, 2, 1),
    "reject": (6, 2, 1),
    "last_cycle_s": (8, 1, 10), # duration of the last completed cycle
    "last_serial": (10, 2, 1),  # serial of the last completed module (SN-000123 -> 123)
    "last_result": (12, 1, 1),  # 0 none yet, 1 pass, 2 reject
}

EXTRA_FIELDS = {
    "LAM-01": {
        "platen_temp_c": (20, 1, 10),
        "setpoint_c": (21, 1, 10),
        "last_peak_c": (22, 1, 10),  # hottest platen reading during the last module's cycle
    },
    "IVT-01": {
        "pmax_w": (20, 1, 10),  # measured on the last tested module
        "voc_v": (21, 1, 100),
        "isc_a": (22, 1, 100),
    },
}

STATES = {0: "idle", 1: "running", 2: "fault"}
RESULTS = {0: "none", 1: "pass", 2: "reject"}
FAULTS = {
    "STR-01": {1: "Cell feed jam", 2: "Soldering head error"},
    "LAM-01": {1: "Vacuum pump fault", 2: "Lid sensor fault", 3: "Platen over-temperature interlock"},
    "IVT-01": {1: "Flash lamp fault", 2: "Contact probe error"},
}


def fields_for(block: str) -> dict:
    """Field table for 'line' or a station tag."""
    if block == "line":
        return LINE_FIELDS
    return {**STATION_FIELDS, **EXTRA_FIELDS.get(block, {})}


def base_for(block: str) -> int:
    return LINE_BASE if block == "line" else STATION_BASES[block]


def encode(fields: dict, values: dict) -> list[int]:
    """Turn {name: value} into a block of BLOCK_WORDS registers."""
    words = [0] * BLOCK_WORDS
    for name, (offset, size, scale) in fields.items():
        raw = int(round(values.get(name, 0) * scale))
        if not 0 <= raw < 2 ** (16 * size):
            raise ValueError(f"{name}={values.get(name)} does not fit in {size} register(s) at scale {scale}")
        if size == 2:
            words[offset], words[offset + 1] = raw >> 16, raw & 0xFFFF
        else:
            words[offset] = raw
    return words


def decode(fields: dict, words: list[int]) -> dict:
    """Turn a block of registers back into {name: value}."""
    out = {}
    for name, (offset, size, scale) in fields.items():
        raw = (words[offset] << 16) | words[offset + 1] if size == 2 else words[offset]
        out[name] = raw / scale if scale != 1 else raw
    return out
