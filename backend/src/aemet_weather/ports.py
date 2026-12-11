"""What the weather service needs from the outside world.

The AEMET client and the Postgres storage implement these; the service's unit
tests use small fakes instead. The service depends only on these interfaces.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from aemet_weather.domain.chunks import Chunk
from aemet_weather.domain.models import Observation
from aemet_weather.domain.ranges import TimeRange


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
    """Where observations come from: AEMET."""

    async def fetch(self, station_id: str, period: TimeRange) -> FetchResult:
        """The station's observations within `period`, at most one month."""
        ...


class ObservationStore(Protocol):
    """Where fetched months are kept, and read back from."""

    async def chunks(self, station_id: str, period: TimeRange) -> dict[datetime, Chunk]:
        """The station's stored months that overlap `period`, by month start."""
        ...

    async def save_month(self, chunk: Chunk, observations: Sequence[Observation]) -> None:
        """Store one fetched month and its chunk record, all or nothing.

        Saving a month again updates the observations it has again, adds new
        ones and replaces the chunk record. `chunk.row_count` is
        `len(observations)`.
        """
        ...

    async def observations(self, station_id: str, period: TimeRange) -> list[Observation]:
        """The station's stored observations within `period`, oldest first."""
        ...


@dataclass(frozen=True, slots=True)
class CallSlot:
    """A reserved AEMET call, to report the outcome of once it is made."""

    id: int


class NoCallSlotError(Exception):
    """Our own rate limiter has no free AEMET call within its wait limit.

    Not AEMET's quota error: AEMET was not called. `retry_after` is when a
    slot frees up.
    """

    def __init__(self, retry_after: timedelta) -> None:
        super().__init__(
            f"no AEMET call slot free; retry after {retry_after.total_seconds():.0f} s"
        )
        self.retry_after = retry_after


class RateLimiter(Protocol):
    """Keeps all replicas together under the AEMET call limit."""

    async def acquire(self, station_id: str, month_start: datetime) -> CallSlot:
        """Reserve one AEMET call, waiting briefly if none is free.

        Raises NoCallSlotError if the wait would be too long.
        """
        ...

    async def record(self, slot: CallSlot, outcome: str, duration: timedelta) -> None:
        """Note how the call went (`data`, `empty` or the error's class name)."""
        ...
