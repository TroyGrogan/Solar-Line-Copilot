"""Run the line and serve it as a Modbus TCP device.

    python -m sim.server --speed 10

Every simulated second the line steps once and all registers are rewritten.
At --speed 10, one real second is ten simulated seconds.
"""

import argparse
import asyncio
import logging
import os
import time

from pymodbus.server import ModbusTcpServer
from pymodbus.simulator import SimData, SimDevice
from pymodbus.simulator.simutils import DataType

from .line import Line
from .registers import TOTAL_WORDS, base_for, encode, fields_for

DEVICE_ID = 1
HOLDING_REGISTERS = 3  # Modbus function code for holding registers


def make_server(host: str, port: int) -> ModbusTcpServer:
    device = SimDevice(id=DEVICE_ID, simdata=[SimData(0, values=[0] * TOTAL_WORDS, datatype=DataType.REGISTERS)])
    return ModbusTcpServer(device, address=(host, port))


async def publish(server: ModbusTcpServer, line: Line, speed: int) -> None:
    """Write the line's current values into the registers."""
    snap = line.snapshot()
    snap["line"]["speed"] = speed
    for block, values in snap.items():
        await server.async_setValues(DEVICE_ID, HOLDING_REGISTERS, base_for(block), encode(fields_for(block), values))


async def run(host: str, port: int, speed: int, line: Line) -> None:
    server = make_server(host, port)
    serving = asyncio.create_task(server.serve_forever())
    logging.info("Modbus TCP on %s:%d, speed %dx", host, port, speed)
    loop = asyncio.get_running_loop()
    next_tick = loop.time()
    try:
        while True:
            line.step()
            await publish(server, line, speed)
            # Schedule against the clock so slow steps don't make the simulation fall behind.
            next_tick += 1 / speed
            await asyncio.sleep(max(0.0, next_tick - loop.time()))
    finally:
        await server.shutdown()
        serving.cancel()


def main() -> None:
    p = argparse.ArgumentParser(description="Solar line Modbus simulator")
    p.add_argument("--host", default=os.getenv("SIM_HOST", "0.0.0.0"))
    p.add_argument("--port", type=int, default=int(os.getenv("SIM_PORT", "5020")))
    p.add_argument("--speed", type=int, default=int(os.getenv("SIM_SPEED", "1")), help="simulated seconds per real second")
    p.add_argument("--seed", type=int, default=int(os.environ["SIM_SEED"]) if os.getenv("SIM_SEED") else None)
    p.add_argument("--first-serial", type=int, default=int(os.getenv("SIM_FIRST_SERIAL", "1")),
                   help="serial number of the first module, to continue numbering after a restart")
    p.add_argument("--drift-now", action="store_true", help="start a laminator temperature drift right away")
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    line = Line(seed=args.seed, start_time=int(time.time()), first_serial=args.first_serial)
    if args.drift_now:
        line.start_drift(amount_c=5.0, hold_s=1800)
    try:
        asyncio.run(run(args.host, args.port, args.speed, line))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
