"""Measuring whether the event loop stays free while something runs."""

import asyncio
from dataclasses import dataclass

TICK_SECONDS = 0.01


@dataclass
class EventLoopTicker:
    """Counts how often a short sleep completes: a blocked event loop counts none.

    `run` loops until it is cancelled; tests cancel it once the work they watch is done.
    """

    ticks: int = 0

    async def run(self) -> None:
        while True:
            await asyncio.sleep(TICK_SECONDS)
            self.ticks += 1
