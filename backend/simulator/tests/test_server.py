"""End to end: line -> registers -> Modbus TCP -> client -> decoded values."""

import asyncio
import socket

import pytest
from pymodbus.client import ModbusTcpClient

from sim.line import Line
from sim.peek import read_all
from sim.server import make_server, publish


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_client_reads_what_the_line_reports():
    async def scenario():
        port = free_port()
        line = Line(seed=11, start_time=1_765_000_000)
        for _ in range(1800):
            line.step()
        server = make_server("127.0.0.1", port)
        serving = asyncio.create_task(server.serve_forever())
        try:
            await publish(server, line, speed=10)
            await asyncio.sleep(0.2)

            def read():  # the real peek code, on a thread so the server loop keeps running
                client = ModbusTcpClient("127.0.0.1", port=port)
                assert client.connect()
                try:
                    return read_all(client)
                finally:
                    client.close()

            return line.snapshot(), await asyncio.to_thread(read)
        finally:
            await server.shutdown()
            serving.cancel()

    expected, got = asyncio.run(scenario())
    assert got["line"]["sim_time"] == 1_765_000_000 + 1800
    assert got["line"]["speed"] == 10
    for tag in ("STR-01", "LAM-01", "IVT-01"):
        for name, value in expected[tag].items():
            assert got[tag][name] == pytest.approx(value, abs=0.051), (tag, name)
    assert got["IVT-01"]["cycles"] > 0
