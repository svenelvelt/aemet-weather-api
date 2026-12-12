"""Small in-memory stand-ins for the ports, for the service's unit tests."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from aemet_weather.domain.chunks import Chunk
from aemet_weather.domain.models import Observation
from aemet_weather.domain.ranges import TimeRange, month_of, months
from aemet_weather.ports import CallSlot, FetchResult, NoCallSlotError


class InMemoryStore:
    """An ObservationStore in dictionaries. The contract tests keep it honest."""

    def __init__(self) -> None:
        self._chunks: dict[tuple[str, datetime], Chunk] = {}
        self._observations: dict[tuple[str, datetime], Observation] = {}

    async def chunks(self, station_id: str, period: TimeRange) -> dict[datetime, Chunk]:
        keys = ((station_id, month.start) for month in months(period))
        return {key[1]: self._chunks[key] for key in keys if key in self._chunks}

    async def save_month(self, chunk: Chunk, observations: Sequence[Observation]) -> None:
        chunk.check_matches(observations)
        month = month_of(chunk.month_start)
        for key in [k for k in self._observations if k[0] == chunk.station_id]:
            if month.contains(key[1]):
                del self._observations[key]
        for observation in observations:
            self._observations[observation.station_id, observation.observed_at] = observation
        self._chunks[chunk.station_id, chunk.month_start] = chunk

    async def observations(self, station_id: str, period: TimeRange) -> list[Observation]:
        selected = (
            o
            for (station, _), o in self._observations.items()
            if station == station_id and period.contains(o.observed_at)
        )
        return sorted(selected, key=lambda o: o.observed_at)

    async def source_name(self, station_id: str) -> str | None:
        named = [
            chunk
            for (station, _), chunk in self._chunks.items()
            if station == station_id and chunk.station_name is not None
        ]
        if not named:
            return None
        latest = max(named, key=lambda chunk: chunk.month_start)
        return latest.station_name


@dataclass
class FakeSource:
    """An ObservationSource answering from a script, keyed by station and month start.

    A month without a scripted answer has no data. Every call is recorded.
    While `hold` is set, calls wait for it, so tests can see calls overlap or
    outlast a deadline; `most_at_once` is the most calls running together.
    """

    answers: dict[tuple[str, datetime], FetchResult | Exception] = field(default_factory=dict)
    calls: list[tuple[str, TimeRange]] = field(default_factory=list)
    hold: asyncio.Event | None = None
    running: int = 0
    most_at_once: int = 0

    def returns(
        self,
        station_id: str,
        month_start: datetime,
        observations: list[Observation],
        *,
        station_name: str | None = "JCI Estacion meteorologica",
        remaining_calls: int | None = None,
    ) -> None:
        name = station_name if observations else None
        self.answers[station_id, month_start] = FetchResult(name, observations, remaining_calls)

    def fails(self, station_id: str, month_start: datetime, error: Exception) -> None:
        self.answers[station_id, month_start] = error

    async def fetch(self, station_id: str, period: TimeRange) -> FetchResult:
        self.calls.append((station_id, period))
        self.running += 1
        self.most_at_once = max(self.most_at_once, self.running)
        try:
            if self.hold is not None:
                await self.hold.wait()
        finally:
            self.running -= 1
        answer = self.answers.get((station_id, period.start))
        if isinstance(answer, Exception):
            raise answer
        return answer or FetchResult(None, [], remaining_calls=None)


@dataclass
class FakeRateLimiter:
    """A RateLimiter that grants `allowed` calls, then refuses with `retry_after`.

    Reservations and recorded outcomes are kept for assertions.
    """

    allowed: int | None = None
    retry_after: timedelta = timedelta(seconds=20)
    acquired: list[tuple[str, datetime]] = field(default_factory=list)
    recorded: list[tuple[CallSlot, str, timedelta]] = field(default_factory=list)

    async def acquire(self, station_id: str, month_start: datetime) -> CallSlot:
        if self.allowed is not None and len(self.acquired) >= self.allowed:
            raise NoCallSlotError(self.retry_after)
        self.acquired.append((station_id, month_start))
        return CallSlot(len(self.acquired))

    async def record(self, slot: CallSlot, outcome: str, duration: timedelta) -> None:
        self.recorded.append((slot, outcome, duration))


class FailingStore:
    """An ObservationStore whose every call raises `error`."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    async def chunks(self, station_id: str, period: TimeRange) -> dict[datetime, Chunk]:
        raise self.error

    async def save_month(self, chunk: Chunk, observations: Sequence[Observation]) -> None:
        raise self.error

    async def observations(self, station_id: str, period: TimeRange) -> list[Observation]:
        raise self.error

    async def source_name(self, station_id: str) -> str | None:
        raise self.error
