from sim.line import Line
from sim.registers import decode, encode, fields_for


def poll(line: Line, speed: int = 1) -> dict:
    """What the collector would read over Modbus right now: values pass through the real register encoding."""
    snap = line.snapshot()
    snap["line"]["speed"] = speed
    return {block: decode(fields_for(block), encode(fields_for(block), values)) for block, values in snap.items()}


def run(line: Line, seconds: int) -> None:
    for _ in range(seconds):
        line.step()
