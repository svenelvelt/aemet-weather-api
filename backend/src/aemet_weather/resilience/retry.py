"""Retrying operations that fail for passing reasons."""

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Final

logger: Final = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Runs an operation up to `attempts` times while it fails with a retryable error.

    Before retry n, it waits a random share of `base_delay * 2**(n - 1)`,
    capped at `max_delay` ("full jitter"): callers that failed together don't
    all come back at the same moment. Other errors, and cancellation, are
    raised at once. `sleep` and `jitter` (a number from 0 to 1) are parameters
    so tests need no real waiting or randomness.
    """

    retryable: Callable[[Exception], bool]
    attempts: int = 3
    base_delay: timedelta = timedelta(seconds=1)
    max_delay: timedelta = timedelta(seconds=10)
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    jitter: Callable[[], float] = random.random

    def __post_init__(self) -> None:
        if self.attempts < 1:
            raise ValueError(f"attempts must be at least 1, got {self.attempts}")

    async def run[T](self, operation: Callable[[], Awaitable[T]]) -> T:
        for retry in range(1, self.attempts):
            try:
                return await operation()
            except Exception as error:
                if not self.retryable(error):
                    raise
                delay = self._delay(retry)
                logger.warning(
                    "attempt %d of %d failed with %s; retrying in %.2f s",
                    retry,
                    self.attempts,
                    type(error).__name__,
                    delay,
                )
                await self.sleep(delay)
        return await operation()  # the last attempt: any error goes to the caller

    def _delay(self, retry: int) -> float:
        backoff = min(self.max_delay, self.base_delay * (1 << (retry - 1)))
        return backoff.total_seconds() * self.jitter()
