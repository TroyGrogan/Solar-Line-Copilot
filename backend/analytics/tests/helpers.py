from collector.tracker import Tracker
from sim.line import Line
from sim.registers import decode, encode, fields_for

START = 1_765_000_000  # simulated clock start, a fixed Unix time


class Feed:
    """The simulated line as the collector would store it: polled every `every` simulated seconds,
    passed through the real register encoding and the collector's tracker. Docker runs at speed 10
    with 1 s polls, which is the default here."""

    def __init__(self, line: Line, every: int = 10):
        self.line, self.every, self.tracker = line, every, Tracker()
        self.batches = []

    def run(self, seconds: int) -> list:
        """Advance the line; returns (ts, readings, steps) ticks, and keeps each Batch for storing."""
        ticks = []
        for _ in range(seconds // self.every):
            for _ in range(self.every):
                self.line.step()
            snap = self.line.snapshot()
            snap["line"]["speed"] = 1
            data = {block: decode(fields_for(block), encode(fields_for(block), v)) for block, v in snap.items()}
            batch = self.tracker.update(data)
            if batch:
                self.batches.append(batch)
                ticks.append((batch.ts, batch.readings, batch.steps))
        return ticks


def run_engine(engine, ticks) -> list:
    return [a for tick in ticks for a in engine.process(*tick)]
