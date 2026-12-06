"""Read the simulator's registers over Modbus and print them decoded.

    python -m sim.peek            # once
    python -m sim.peek --watch 1  # every second

This is also the reference for how the collector should read the line.
"""

import argparse
import time
from datetime import datetime

from pymodbus.client import ModbusTcpClient

from .registers import BLOCK_WORDS, FAULTS, RESULTS, STATES, STATION_BASES, base_for, decode, fields_for

NAMES = {"STR-01": "Stringer", "LAM-01": "Laminator", "IVT-01": "IV tester"}


def read_all(client: ModbusTcpClient) -> dict:
    """One read per block: line + each station. Returns {block: {field: value}}."""
    out = {}
    for block in ["line", *STATION_BASES]:
        r = client.read_holding_registers(base_for(block), count=BLOCK_WORDS, device_id=1)
        if r.isError():
            raise RuntimeError(f"Reading {block} failed: {r}")
        out[block] = decode(fields_for(block), r.registers)
    return out


def describe(data: dict) -> str:
    line = data["line"]
    when = datetime.fromtimestamp(line["sim_time"]).strftime("%Y-%m-%d %H:%M:%S")
    rows = [f"sim time {when}   speed {line['speed']}x   heartbeat {line['heartbeat']}"]
    for tag in STATION_BASES:
        s = data[tag]
        state = STATES[s["state"]]
        if s["fault_code"]:
            state += f" ({FAULTS[tag][s['fault_code']]})"
        last = f"SN-{s['last_serial']:06d} {RESULTS[s['last_result']]}" if s["last_serial"] else "none yet"
        row = (f"{tag} {NAMES[tag]:<10} {state:<44} cycles {s['cycles']:>5}  good {s['good']:>5}  "
               f"reject {s['reject']:>4}  last {last}  {s['last_cycle_s']:.1f} s")
        if tag == "LAM-01":
            row += f"\n{'':18}platen {s['platen_temp_c']:.1f} °C (set {s['setpoint_c']:.1f})  last module peak {s['last_peak_c']:.1f} °C"
        if tag == "IVT-01":
            row += f"\n{'':18}Pmax {s['pmax_w']:.1f} W  Voc {s['voc_v']:.2f} V  Isc {s['isc_a']:.2f} A"
        rows.append(row)
    return "\n".join(rows)


def main() -> None:
    p = argparse.ArgumentParser(description="Read the line simulator's registers")
    p.add_argument("--host", default="localhost")
    p.add_argument("--port", type=int, default=5020)
    p.add_argument("--watch", type=float, help="repeat every N seconds")
    args = p.parse_args()

    client = ModbusTcpClient(args.host, port=args.port)
    if not client.connect():
        raise SystemExit(f"Can't connect to {args.host}:{args.port}. Is the simulator running?")
    try:
        while True:
            print(describe(read_all(client)), end="\n\n", flush=True)
            if not args.watch:
                break
            time.sleep(args.watch)
    except KeyboardInterrupt:
        pass
    finally:
        client.close()


if __name__ == "__main__":
    main()
