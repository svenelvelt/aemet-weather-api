"""The weather use case: load the months a request needs, then read and aggregate them."""

import asyncio
import logging
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Final

from aemet_weather.domain.aggregation import DataPoint, aggregate
from aemet_weather.domain.chunks import Chunk, ChunkStatus, FreshnessPolicy
from aemet_weather.domain.loading import LoadPlan, MonthLoad, plan_loads
from aemet_weather.domain.models import Aggregation, Field, Station
from aemet_weather.domain.ranges import TimeRange
from aemet_weather.ports import (
    FetchResult,
    InvalidSourceResponseError,
    NoCallSlotError,
    ObservationSource,
    ObservationStore,
    RateLimiter,
    SourceError,
)
from aemet_weather.resilience.circuit_breaker import CircuitBreaker, CircuitOpenError
from aemet_weather.resilience.retry import RetryPolicy
from aemet_weather.resilience.single_flight import SingleFlight

logger = logging.getLogger(__name__)

# What a month's load may fail with and still leave the service working: the
# source's own errors, an open circuit, or our rate limiter refusing. Anything
# else (a bug, the database being down) is raised to the caller as it is.
_LOAD_FAILURES: Final = (SourceError, CircuitOpenError, NoCallSlotError)


class WeatherServiceError(Exception):
    """Base for the answers the service gives instead of data."""


class SourceUnavailableError(WeatherServiceError):
    """A month never stored could not be loaded: the source is down or refusing calls."""

    def __init__(self, retry_after: timedelta) -> None:
        super().__init__(
            f"the source is unavailable; retry after {retry_after.total_seconds():.0f} s"
        )
        self.retry_after = retry_after


class UnusableSourceAnswerError(WeatherServiceError):
    """A month never stored could not be loaded: the source's answer was unusable."""


class LoadingInProgressError(WeatherServiceError):
    """Months are still missing; the ones loaded so far are kept, and a retry continues."""

    def __init__(self, months_loaded: int, months_total: int, retry_after: timedelta) -> None:
        super().__init__(
            f"loaded {months_loaded} of {months_total} months; "
            f"retry after {retry_after.total_seconds():.0f} s"
        )
        self.months_loaded = months_loaded
        self.months_total = months_total
        self.retry_after = retry_after


@dataclass(frozen=True, slots=True)
class WeatherQuery:
    """A validated request: the stations are from the catalogue, in request order."""

    period: TimeRange
    stations: tuple[Station, ...]
    aggregation: Aggregation
    fields: tuple[Field, ...]


@dataclass(frozen=True, slots=True)
class StationSeries:
    station_id: str
    station_name: str
    points: list[DataPoint]


@dataclass(frozen=True, slots=True)
class WeatherReport:
    """One series per requested station. `stale`: some stored months could not be rechecked."""

    series: tuple[StationSeries, ...]
    stale: bool


@dataclass(frozen=True, slots=True)
class LoadLimits:
    """How much one request may load from the source.

    - `calls_per_request`: months fetched per request; the rest wait for a retry.
    - `concurrent_fetches`: months fetched at once (the shared limiter still
      caps the total across replicas).
    - `deadline`: how long a request waits for the source in total. Fetches
      still running then are not cancelled: they finish and save in the
      background, and the retry finds their months stored.
    - `retry_after`: suggested wait before retrying when loading continues.
    - `min_remaining_calls`: stop starting fetches once the source says it
      accepts fewer calls than this for now.
    """

    calls_per_request: int = 10
    concurrent_fetches: int = 4
    deadline: timedelta = timedelta(seconds=20)
    retry_after: timedelta = timedelta(seconds=20)
    min_remaining_calls: int = 3


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class _LoadingState:
    """What one request's loading tasks share.

    `gate` caps how many months load at once. `outcomes` holds each finished
    month's error, or None if it loaded. `quota_low` is set once the source
    says it accepts few more calls, so no further fetches start.
    """

    gate: asyncio.Semaphore
    outcomes: dict[MonthLoad, Exception | None] = field(default_factory=dict)
    quota_low: bool = False


class WeatherService:
    """Answers weather queries from the store, loading missing or outdated months first.

    Each month is loaded in a single flight (concurrent requests share one
    fetch), and the flight reads the month again first, in case another
    request has just stored it. A fetch takes a rate limiter slot per attempt,
    with retries around the circuit breaker: retry -> breaker -> limiter -> fetch.
    """

    def __init__(
        self,
        *,
        source: ObservationSource,
        store: ObservationStore,
        limiter: RateLimiter,
        retry: RetryPolicy,
        breaker: CircuitBreaker,
        freshness: FreshnessPolicy,
        limits: LoadLimits = LoadLimits(),
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._source = source
        self._store = store
        self._limiter = limiter
        self._retry = retry
        self._breaker = breaker
        self._freshness = freshness
        self._limits = limits
        self._clock = clock
        self._flights: SingleFlight[tuple[str, datetime], int | None] = SingleFlight()

    async def weather(self, query: WeatherQuery) -> WeatherReport:
        """Load what the query needs, then read and aggregate each station's series.

        Raises LoadingInProgressError, SourceUnavailableError or
        UnusableSourceAnswerError when a month never stored is still missing.
        """
        stored = {}
        for station in query.stations:
            stored[station.id] = await self._store.chunks(station.id, query.period)

        plan = plan_loads(
            query.period,
            query.stations,
            stored,
            policy=self._freshness,
            now=self._clock(),
            budget=self._limits.calls_per_request,
        )
        stations = {station.id: station for station in query.stations}
        outcomes = await self._load(plan.to_load, stations)
        stale = self._judge(plan, outcomes)

        series = []
        for station in query.stations:
            series.append(await self._series(station, query))
        return WeatherReport(tuple(series), stale)

    # --- Loading ----------------------------------------------------------------------------

    async def _load(
        self, loads: Sequence[MonthLoad], stations: Mapping[str, Station]
    ) -> dict[MonthLoad, Exception | None]:
        """Load months, a few at a time, until done or out of time.

        Returns each finished month's error, or None if it loaded. Months
        missing from the result were not loaded: the deadline passed, or the
        source said its quota is nearly used up.
        """
        loading = _LoadingState(asyncio.Semaphore(self._limits.concurrent_fetches))
        deadline = self._limits.deadline.total_seconds()
        try:
            async with asyncio.timeout(deadline), asyncio.TaskGroup() as group:
                for load in loads:
                    station = stations[load.station_id]
                    group.create_task(self._load_one(load, station, loading))
        except TimeoutError:
            still_running = len(loads) - len(loading.outcomes)
            logger.warning(
                "request deadline reached; %d months keep loading in the background",
                still_running,
            )
        return loading.outcomes

    async def _load_one(self, load: MonthLoad, station: Station, loading: _LoadingState) -> None:
        """Load one month when the request's gate lets it, unless the quota ran low."""
        async with loading.gate:
            if loading.quota_low:
                return

            key = (station.id, load.month.start)
            load_month = partial(self._load_month, station, load.month)
            try:
                remaining_calls = await self._flights.run(key, load_month)
            except Exception as error:  # judged per month in _judge
                loading.outcomes[load] = error
                return

            loading.outcomes[load] = None
            self._note_quota(remaining_calls, loading)

    def _note_quota(self, remaining_calls: int | None, loading: _LoadingState) -> None:
        """Stop this request's further fetches once the source has few calls left."""
        if remaining_calls is None or remaining_calls >= self._limits.min_remaining_calls:
            return
        logger.warning("the source accepts only %d more calls for now", remaining_calls)
        loading.quota_low = True

    async def _load_month(self, station: Station, month: TimeRange) -> int | None:
        """Fetch and store one month unless it was stored meanwhile; return the quota left."""
        stored = await self._store.chunks(station.id, month)
        chunk = stored.get(month.start)
        now = self._clock()
        if not self._freshness.should_fetch(month, chunk, data_from=station.data_from, now=now):
            logger.info("%s %s was stored meanwhile", station.id, month.start.date())
            return None

        fetch = partial(self._fetch_guarded, station.id, month)
        result = await self._retry.run(fetch)
        await self._save(station, month, result)
        return result.remaining_calls

    async def _fetch_guarded(self, station_id: str, month: TimeRange) -> FetchResult:
        """One attempt through the circuit breaker."""
        fetch = partial(self._fetch, station_id, month)
        return await self._breaker.call(fetch)

    async def _fetch(self, station_id: str, month: TimeRange) -> FetchResult:
        """One attempt: take a rate limiter slot, call the source, note how it went."""
        slot = await self._limiter.acquire(station_id, month.start)
        started = time.monotonic()
        try:
            result = await self._source.fetch(station_id, month)
        except Exception as error:
            await self._limiter.record(slot, type(error).__name__, _since(started))
            raise

        status = ChunkStatus.DATA if result.observations else ChunkStatus.EMPTY
        await self._limiter.record(slot, status, _since(started))
        return result

    async def _save(self, station: Station, month: TimeRange, result: FetchResult) -> None:
        """Replace the stored month with what the source returned."""
        chunk = Chunk(
            station_id=station.id,
            month_start=month.start,
            row_count=len(result.observations),
            fetched_at=self._clock(),
            station_name=result.station_name,
        )
        await self._store.save_month(chunk, result.observations)
        logger.info("%s %s stored: %d readings", station.id, month.start.date(), chunk.row_count)

    # --- Judging the outcome ----------------------------------------------------------------

    def _judge(self, plan: LoadPlan, outcomes: Mapping[MonthLoad, Exception | None]) -> bool:
        """Raise if a month never stored is still missing; else say whether the answer is stale."""
        _raise_unexpected(outcomes)
        unfinished = [load for load in plan.to_load if not _loaded(load, outcomes)]
        self._raise_if_missing(plan, unfinished, outcomes)
        return _is_stale(plan, unfinished)

    def _raise_if_missing(
        self,
        plan: LoadPlan,
        unfinished: Sequence[MonthLoad],
        outcomes: Mapping[MonthLoad, Exception | None],
    ) -> None:
        """Raise the caller's error if a month never stored is still missing."""
        missing = [load for load in unfinished if not load.recheck]
        if not missing and not plan.missing_deferred:
            return

        errors = _errors_of(missing, outcomes)
        if not _only_refused_slots(errors):
            raise _caller_error(errors, self._limits.retry_after) from errors[0]

        still_missing = len(missing) + plan.missing_deferred
        months_loaded = plan.months_total - still_missing
        retry_after = _longest_wait(errors, self._limits.retry_after)
        raise LoadingInProgressError(months_loaded, plan.months_total, retry_after)

    # --- Reading ----------------------------------------------------------------------------

    async def _series(self, station: Station, query: WeatherQuery) -> StationSeries:
        """Read one station's stored readings for the period and aggregate them.

        The name is the one the source gives the station, as the API's output
        maps it, from the latest stored month that has one, so it is the same
        whatever period is asked for. The catalogue's name stands in only while
        the source has never named the station.
        """
        observations = await self._store.observations(station.id, query.period)
        source_name = await self._store.source_name(station.id)
        name = source_name or station.name

        # Averaging years of readings takes a while; run it off the event loop,
        # so other requests and health checks are answered meanwhile.
        aggregate_series = partial(
            aggregate, observations, query.period, query.aggregation, query.fields
        )
        points = await asyncio.to_thread(aggregate_series)
        return StationSeries(station.id, name, points)


def _loaded(load: MonthLoad, outcomes: Mapping[MonthLoad, Exception | None]) -> bool:
    """The month finished loading without an error."""
    return load in outcomes and outcomes[load] is None


def _errors_of(
    loads: Iterable[MonthLoad], outcomes: Mapping[MonthLoad, Exception | None]
) -> list[Exception]:
    """The errors these months failed with; months cut off have none."""
    errors = []
    for load in loads:
        error = outcomes.get(load)
        if error is not None:
            errors.append(error)
    return errors


def _raise_unexpected(outcomes: Mapping[MonthLoad, Exception | None]) -> None:
    """Re-raise an error that isn't a load failure, such as a bug or the database being down."""
    for error in outcomes.values():
        if error is not None and not isinstance(error, _LOAD_FAILURES):
            raise error


def _is_stale(plan: LoadPlan, unfinished: Sequence[MonthLoad]) -> bool:
    """Whether stored months are served without the recheck they were due."""
    not_rechecked = len(unfinished) + plan.rechecks_deferred
    if not_rechecked == 0:
        return False
    logger.warning("serving stored data for %d months that were not rechecked", not_rechecked)
    return True


def _only_refused_slots(errors: Sequence[Exception]) -> bool:
    """Every failure was our own rate limiter saying "not yet", which is loading, not an outage."""
    return all(isinstance(error, NoCallSlotError) for error in errors)


def _caller_error(errors: Sequence[Exception], default_wait: timedelta) -> WeatherServiceError:
    """The answer for months that failed to load: unusable answers first, else unavailable."""
    if any(isinstance(error, InvalidSourceResponseError) for error in errors):
        return UnusableSourceAnswerError("the source's answer could not be used")
    return SourceUnavailableError(_longest_wait(errors, default_wait))


def _longest_wait(errors: Sequence[Exception], default_wait: timedelta) -> timedelta:
    """The longest wait the errors name, so a retry comes after every one; else the default."""
    waits = []
    for error in errors:
        if isinstance(error, CircuitOpenError | NoCallSlotError):
            waits.append(error.retry_after)
    return max(waits, default=default_wait)


def _since(started: float) -> timedelta:
    """The time elapsed since a `time.monotonic()` reading."""
    return timedelta(seconds=time.monotonic() - started)
