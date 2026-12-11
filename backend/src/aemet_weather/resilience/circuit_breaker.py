"""Failing fast while a service is down, instead of piling up calls on it."""

import logging
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from enum import StrEnum
from typing import Final

logger: Final = logging.getLogger(__name__)

# What callers are told while the single trial call runs: it usually takes
# about a second, after which the circuit is closed or open again.
_TRIAL_RETRY_AFTER: Final = timedelta(seconds=1)


class CircuitState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitOpenError(Exception):
    """A call refused without being attempted, because the last calls to the service all failed."""

    def __init__(self, retry_after: timedelta) -> None:
        super().__init__(f"circuit open; retry after {retry_after.total_seconds():.0f} s")
        self.retry_after = retry_after


class CircuitBreaker:
    """Stops calling a service after repeated failures, then tests it again.

    - Closed: calls go through. `failure_threshold` failures in a row open it.
    - Open: calls fail at once with `CircuitOpenError`. After `reset_after`
      it becomes half-open.
    - Half-open: one trial call goes through while others fail fast. If the
      trial succeeds the circuit closes; if it fails it opens again.

    `counts_as_failure` decides which errors mean the service is failing. Only
    a success resets the count. Any other error passes through and changes
    nothing, since it says nothing reliable about the service's health (an
    unusable answer about one month, or our own rate limiter refusing the
    call); a half-open trial ending that way lets the next caller try. A call
    that started before the circuit opened and fails later doesn't restart
    the wait.

    Meant for one asyncio event loop: state only changes between awaits, so
    no lock is needed. `clock` is a parameter so tests can move time.
    """

    def __init__(
        self,
        counts_as_failure: Callable[[Exception], bool],
        *,
        failure_threshold: int = 5,
        reset_after: timedelta = timedelta(seconds=60),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1:
            raise ValueError(f"failure_threshold must be at least 1, got {failure_threshold}")
        self._counts_as_failure = counts_as_failure
        self._failure_threshold = failure_threshold
        self._reset_after = reset_after
        self._clock = clock
        self._failures = 0
        self._opened_at: float | None = None
        self._trial_running = False

    @property
    def state(self) -> CircuitState:
        open_for = self._open_for()
        if open_for is None:
            return CircuitState.CLOSED
        return CircuitState.OPEN if open_for < self._reset_after else CircuitState.HALF_OPEN

    async def call[T](self, operation: Callable[[], Awaitable[T]]) -> T:
        open_for = self._open_for()
        if open_for is None:
            return await self._attempt(operation, trial=False)
        if open_for < self._reset_after:
            raise CircuitOpenError(self._reset_after - open_for)
        if self._trial_running:
            raise CircuitOpenError(_TRIAL_RETRY_AFTER)
        logger.info("circuit half-open: trying one call")
        self._trial_running = True
        try:
            return await self._attempt(operation, trial=True)
        finally:
            self._trial_running = False

    def _open_for(self) -> timedelta | None:
        """How long the circuit has been open, or None while it is closed."""
        if self._opened_at is None:
            return None
        return timedelta(seconds=self._clock() - self._opened_at)

    async def _attempt[T](self, operation: Callable[[], Awaitable[T]], *, trial: bool) -> T:
        try:
            result = await operation()
        except Exception as error:
            if self._counts_as_failure(error):
                self._record_failure(trial=trial)
            raise
        self._record_success()
        return result

    def _record_success(self) -> None:
        if self._opened_at is not None:
            logger.info("circuit closed")
        self._failures = 0
        self._opened_at = None

    def _record_failure(self, *, trial: bool) -> None:
        self._failures += 1
        if trial:
            self._open("circuit opened again: the trial call failed")
        elif self._opened_at is None and self._failures >= self._failure_threshold:
            self._open(f"circuit opened after {self._failures} consecutive failures")

    def _open(self, reason: str) -> None:
        self._opened_at = self._clock()
        logger.warning("%s; next trial call in %.0f s", reason, self._reset_after.total_seconds())
