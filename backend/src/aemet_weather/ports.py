"""What the weather service needs from the outside world.

The AEMET client and the Postgres storage implement these; the service's unit
tests use small fakes instead. The service depends only on these interfaces.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import ClassVar, Protocol

from aemet_weather.domain.chunks import Chunk
from aemet_weather.domain.models import Observation
from aemet_weather.domain.ranges import TimeRange


class SourceError(Exception):
    """Base for a source's failures, saying how the service should treat each.

    `retryable`: a retry soon may succeed. `outage`: the source itself looks
    down or is refusing us, so it counts towards opening the circuit.
    """

    retryable: ClassVar[bool] = False
    outage: ClassVar[bool] = False


class InvalidSourceResponseError(SourceError):
    """The source answered with something that can't be parsed or trusted."""


def is_retryable(error: Exception) -> bool:
    """The rule for the retry policy: retry a source's errors marked retryable."""
    return isinstance(error, SourceError) and error.retryable


def is_outage(error: Exception) -> bool:
    """The rule for the circuit breaker: count a source's errors marked as outages."""
    return isinstance(error, SourceError) and error.outage


@dataclass(frozen=True, slots=True)
class FetchResult:
    """What a source returned for one station and period.

    `station_name` is the source's name for the station, or None when it sent no
    records. `remaining_calls` is how many more calls the source says it accepts
    for now, or None if it doesn't say.
    """

    station_name: str | None
    observations: list[Observation]
    remaining_calls: int | None


class ObservationSource(Protocol):
    """Where observations come from, such as AEMET."""

    async def fetch(self, station_id: str, period: TimeRange) -> FetchResult:
        """The station's observations within `period`, at most one month."""
        ...


class ObservationStore(Protocol):
    """Where fetched months are kept, and read back from."""

    async def chunks(self, station_id: str, period: TimeRange) -> dict[datetime, Chunk]:
        """The station's stored months that overlap `period`, by month start."""
        ...

    async def save_month(self, chunk: Chunk, observations: Sequence[Observation]) -> None:
        """Store one fetched month, all or nothing.

        `chunk` is the new record for the month and `observations` its readings,
        both from the same fetch; they replace whatever was stored for that
        station and month. The source is the truth, so readings it no longer
        sends are dropped. Raises ValueError if the two don't match.
        """
        ...

    async def observations(self, station_id: str, period: TimeRange) -> list[Observation]:
        """The station's stored observations within `period`, oldest first."""
        ...

    async def source_name(self, station_id: str) -> str | None:
        """The station's name as the source gave it in the latest stored month that has one.

        None if no stored month has a name (the source only names a station
        when it sends readings).
        """
        ...


class StoreUnavailableError(Exception):
    """The store can't be reached: refused, lost or too slow to connect.

    Not for errors in what was asked of it (such as a broken constraint): those
    are bugs and keep their own type.
    """


@dataclass(frozen=True, slots=True)
class CallSlot:
    """A reserved call to the source, to report the outcome of once it is made."""

    id: int


class NoCallSlotError(Exception):
    """Our own rate limiter has no free call to the source within its wait limit.

    Not the source's quota error: the source was not called. `retry_after` is
    when a slot frees up.
    """

    def __init__(self, retry_after: timedelta) -> None:
        super().__init__(f"no call slot free; retry after {retry_after.total_seconds():.0f} s")
        self.retry_after = retry_after


class RateLimiter(Protocol):
    """Keeps all replicas together under the source's call limit."""

    async def acquire(self, station_id: str, month_start: datetime) -> CallSlot:
        """Reserve one call to the source, waiting briefly if none is free.

        Raises NoCallSlotError if the wait would be too long.
        """
        ...

    async def record(self, slot: CallSlot, outcome: str, duration: timedelta) -> None:
        """Note how the call went (`data`, `empty` or the error's class name)."""
        ...
