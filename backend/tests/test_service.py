"""The weather use case, with fakes for the source, the store and the rate limiter."""

import asyncio
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import pytest

from aemet_weather import service as service_module
from aemet_weather.domain.aggregation import DataPoint
from aemet_weather.domain.chunks import Chunk, FreshnessPolicy
from aemet_weather.domain.models import Aggregation, Field, Observation, Station
from aemet_weather.domain.ranges import TimeRange
from aemet_weather.ports import (
    FetchResult,
    InvalidSourceResponseError,
    ObservationSource,
    ObservationStore,
    SourceError,
    is_outage,
    is_retryable,
)
from aemet_weather.resilience.circuit_breaker import CircuitBreaker
from aemet_weather.resilience.retry import RetryPolicy
from aemet_weather.service import (
    LoadingInProgressError,
    LoadLimits,
    SourceUnavailableError,
    UnusableSourceAnswerError,
    WeatherQuery,
    WeatherReport,
    WeatherService,
)
from tests.builders import ALL_FIELDS, TEN_MINUTES, utc
from tests.event_loop import EventLoopTicker
from tests.fakes import FakeRateLimiter, FakeSource, InMemoryStore

pytestmark = pytest.mark.anyio

NOW = utc(2026, 12, 11, 12)
JCI = Station("89064", "Juan Carlos I", date(1988, 1, 1))
GDC = Station("89070", "Gabriel de Castilla", date(2005, 1, 1))
MARCH = TimeRange(utc(2025, 3, 1), utc(2025, 4, 1))
APRIL = TimeRange(utc(2025, 4, 1), utc(2025, 5, 1))
MAY = TimeRange(utc(2025, 5, 1), utc(2025, 6, 1))
NOVEMBER = TimeRange(utc(2026, 11, 1), utc(2026, 12, 1))
DECEMBER_SO_FAR = TimeRange(utc(2026, 12, 1), NOW)
DECEMBER = TimeRange(utc(2026, 12, 1), utc(2027, 1, 1))


class SourceDownError(SourceError):
    retryable = True
    outage = True


class SourceGarbageError(InvalidSourceResponseError):
    pass


class SourceRefusesError(SourceError):
    """Like a quota refusal: an outage, but not worth retrying at once."""

    outage = True


async def no_sleep(_: float) -> None:
    return None


def slow_aggregate(*_: object) -> list[DataPoint]:
    """Aggregation that holds its thread for 0.3 s, like a ten-year series does."""
    time.sleep(0.3)
    return []


def readings(station: Station, month: TimeRange, count: int = 3) -> list[Observation]:
    return [
        Observation(station.id, month.start + i * TEN_MINUTES, -1.0 - i, 990.0, 5.0)
        for i in range(count)
    ]


@dataclass
class Setup:
    """The service and its fakes; each test changes what it needs first."""

    source: FakeSource = field(default_factory=FakeSource)
    store: ObservationStore = field(default_factory=InMemoryStore)
    limiter: FakeRateLimiter = field(default_factory=FakeRateLimiter)
    limits: LoadLimits = field(default_factory=LoadLimits)
    failure_threshold: int = 5

    def service(self, source: ObservationSource | None = None) -> WeatherService:
        return WeatherService(
            source=source or self.source,
            store=self.store,
            limiter=self.limiter,
            retry=RetryPolicy(is_retryable, sleep=no_sleep),
            breaker=CircuitBreaker(
                is_outage,
                failure_threshold=self.failure_threshold,
            ),
            freshness=FreshnessPolicy(),
            limits=self.limits,
            clock=lambda: NOW,
        )

    async def stored(self, station: Station, month: TimeRange, fetched_at: datetime) -> None:
        data = readings(station, month)
        await self.store.save_month(Chunk(station.id, month.start, len(data), fetched_at), data)


def query(
    period: TimeRange,
    *stations: Station,
    aggregation: Aggregation = Aggregation.NONE,
    fields: tuple[Field, ...] = ALL_FIELDS,
) -> WeatherQuery:
    return WeatherQuery(period, stations or (JCI,), aggregation, fields)


def temperatures(report: WeatherReport, index: int = 0) -> list[float | None]:
    return [point.values[Field.TEMPERATURE] for point in report.series[index].points]


async def settle() -> None:
    """Let every task that can run do so, until they all wait on something."""
    for _ in range(20):
        await asyncio.sleep(0)


# --- Loading and serving -----------------------------------------------------------------------


async def test_a_month_never_stored_is_fetched_stored_and_served() -> None:
    setup = Setup()
    setup.source.returns(JCI.id, MARCH.start, readings(JCI, MARCH))

    report = await setup.service().weather(query(MARCH))

    assert temperatures(report) == [-1.0, -2.0, -3.0]
    assert not report.stale
    assert setup.source.calls == [(JCI.id, MARCH)]
    assert [outcome for _, outcome, _ in setup.limiter.recorded] == ["data"]
    assert (await setup.store.chunks(JCI.id, MARCH))[MARCH.start].row_count == 3


async def test_the_series_is_aggregated_as_asked() -> None:
    setup = Setup()
    setup.source.returns(JCI.id, MARCH.start, readings(JCI, MARCH))
    first_day = TimeRange(MARCH.start, MARCH.start + timedelta(hours=2))

    report = await setup.service().weather(
        query(first_day, aggregation=Aggregation.HOURLY, fields=(Field.PRESSURE,))
    )

    assert [dict(p.values) for p in report.series[0].points] == [
        {Field.PRESSURE: 990.0},
        {Field.PRESSURE: None},
    ]


async def test_a_fresh_month_is_served_without_calling_the_source() -> None:
    setup = Setup()
    await setup.stored(JCI, MARCH, fetched_at=NOW - timedelta(days=100))

    report = await setup.service().weather(query(MARCH))

    assert temperatures(report) == [-1.0, -2.0, -3.0]
    assert setup.source.calls == []


async def test_a_month_without_data_is_stored_as_empty_and_served_as_no_data() -> None:
    setup = Setup()

    report = await setup.service().weather(query(MARCH))

    assert report.series[0].points == []
    assert (await setup.store.chunks(JCI.id, MARCH))[MARCH.start].row_count == 0
    assert [outcome for _, outcome, _ in setup.limiter.recorded] == ["empty"]


async def test_stations_keep_their_order_and_the_name_the_source_gives_them() -> None:
    setup = Setup()
    setup.source.returns(JCI.id, MARCH.start, readings(JCI, MARCH), station_name="JCI Estacion")

    report = await setup.service().weather(query(MARCH, GDC, JCI))

    assert [(s.station_id, s.station_name) for s in report.series] == [
        ("89070", "Gabriel de Castilla"),  # never named by the source: the catalogue's name
        ("89064", "JCI Estacion"),
    ]


async def test_a_station_keeps_its_source_name_for_a_period_without_data() -> None:
    setup = Setup()
    setup.source.returns(JCI.id, MARCH.start, readings(JCI, MARCH), station_name="JCI Estacion")
    service = setup.service()
    await service.weather(query(MARCH))

    report = await service.weather(query(APRIL))

    assert report.series[0].points == []
    assert report.series[0].station_name == "JCI Estacion"


async def test_a_slow_aggregation_leaves_the_event_loop_free(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(service_module, "aggregate", slow_aggregate)
    setup = Setup()
    setup.source.returns(JCI.id, MARCH.start, readings(JCI, MARCH))
    ticker = EventLoopTicker()

    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        ticking = group.create_task(ticker.run())
        await setup.service().weather(query(MARCH))
        ticking.cancel()

    # 0.3 s of blocking work: a free loop ticks about 30 times, a blocked one not at all.
    assert ticker.ticks >= 10


# --- Budget and resuming ----------------------------------------------------------------------


async def test_months_beyond_the_budget_answer_loading_and_a_retry_continues() -> None:
    setup = Setup(limits=LoadLimits(calls_per_request=2, retry_after=timedelta(seconds=30)))
    service = setup.service()
    spring = TimeRange(MARCH.start, MAY.end)

    with pytest.raises(LoadingInProgressError) as loading:
        await service.weather(query(spring))
    report = await service.weather(query(spring))

    error = loading.value
    assert (error.months_loaded, error.months_total, error.retry_after) == (
        2,
        3,
        timedelta(seconds=30),
    )
    assert [period for _, period in setup.source.calls] == [MARCH, APRIL, MAY]
    assert not report.stale


async def test_a_recheck_left_out_by_the_budget_serves_stored_data_as_stale() -> None:
    setup = Setup(limits=LoadLimits(calls_per_request=1))
    await setup.stored(JCI, DECEMBER, fetched_at=NOW - timedelta(hours=7))

    report = await setup.service().weather(query(TimeRange(NOVEMBER.start, NOW)))

    assert report.stale
    assert setup.source.calls == [(JCI.id, NOVEMBER)]
    assert temperatures(report) == [-1.0, -2.0, -3.0]


# --- Failures ---------------------------------------------------------------------------------


async def test_a_month_never_stored_that_fails_makes_the_request_unavailable() -> None:
    setup = Setup(limits=LoadLimits(retry_after=timedelta(seconds=25)))
    setup.source.returns(JCI.id, MARCH.start, readings(JCI, MARCH))
    setup.source.fails(JCI.id, APRIL.start, SourceDownError())

    with pytest.raises(SourceUnavailableError) as unavailable:
        await setup.service().weather(query(TimeRange(MARCH.start, APRIL.end)))

    assert unavailable.value.retry_after == timedelta(seconds=25)
    assert MARCH.start in await setup.store.chunks(JCI.id, MARCH)  # kept for the retry


async def test_an_unusable_answer_for_a_month_never_stored_is_its_own_error() -> None:
    setup = Setup()
    setup.source.fails(JCI.id, MARCH.start, SourceGarbageError())

    with pytest.raises(UnusableSourceAnswerError):
        await setup.service().weather(query(MARCH))


async def test_a_refusal_by_our_rate_limiter_is_loading_with_its_wait_not_an_outage() -> None:
    setup = Setup(limiter=FakeRateLimiter(allowed=1, retry_after=timedelta(seconds=45)))
    service = setup.service()
    spring = TimeRange(MARCH.start, MAY.end)

    with pytest.raises(LoadingInProgressError) as loading:
        await service.weather(query(spring))

    error = loading.value
    assert (error.months_loaded, error.months_total, error.retry_after) == (
        1,
        3,
        timedelta(seconds=45),
    )
    assert len(setup.source.calls) == 1


async def test_an_outage_outweighs_a_refusal_by_our_rate_limiter() -> None:
    setup = Setup(
        limiter=FakeRateLimiter(allowed=1, retry_after=timedelta(seconds=45)),
        limits=LoadLimits(concurrent_fetches=1),
    )
    setup.source.fails(JCI.id, MARCH.start, SourceRefusesError())

    with pytest.raises(SourceUnavailableError) as unavailable:
        await setup.service().weather(query(TimeRange(MARCH.start, APRIL.end)))

    assert unavailable.value.retry_after == timedelta(seconds=45)
    assert setup.source.calls == [(JCI.id, MARCH)]


async def test_an_open_circuit_says_when_to_retry_and_stops_the_retries() -> None:
    setup = Setup(failure_threshold=1)
    setup.source.fails(JCI.id, MARCH.start, SourceDownError())

    with pytest.raises(SourceUnavailableError) as unavailable:
        await setup.service().weather(query(MARCH))

    assert timedelta(seconds=59) < unavailable.value.retry_after <= timedelta(seconds=60)
    assert len(setup.source.calls) == 1  # the retry met the open circuit, not the source


async def test_a_retryable_failure_is_retried_and_each_attempt_takes_a_slot() -> None:
    setup = Setup()
    flaky = FlakySource(failures=1, answer=FetchResult("JCI", readings(JCI, MARCH), None))

    report = await setup.service(flaky).weather(query(MARCH))

    assert temperatures(report) == [-1.0, -2.0, -3.0]
    assert [outcome for _, outcome, _ in setup.limiter.recorded] == ["SourceDownError", "data"]


async def test_a_failed_recheck_serves_the_stored_data_as_stale() -> None:
    setup = Setup()
    await setup.stored(JCI, DECEMBER, fetched_at=NOW - timedelta(hours=7))
    setup.source.fails(JCI.id, DECEMBER.start, SourceDownError())

    report = await setup.service().weather(query(DECEMBER_SO_FAR))

    assert report.stale
    assert temperatures(report) == [-1.0, -2.0, -3.0]


async def test_an_unexpected_error_is_raised_as_it_is() -> None:
    setup = Setup()
    setup.source.fails(JCI.id, MARCH.start, RuntimeError("a bug"))

    with pytest.raises(RuntimeError, match="a bug"):
        await setup.service().weather(query(MARCH))


# --- Concurrency, quota and deadline -----------------------------------------------------------


async def test_concurrent_requests_for_the_same_month_share_one_fetch() -> None:
    setup = Setup(source=FakeSource(hold=asyncio.Event()))
    setup.source.returns(JCI.id, MARCH.start, readings(JCI, MARCH))
    service = setup.service()

    async with asyncio.TaskGroup() as group:
        first = group.create_task(service.weather(query(MARCH)))
        second = group.create_task(service.weather(query(MARCH)))
        await settle()
        assert setup.source.hold is not None
        setup.source.hold.set()

    assert setup.source.calls == [(JCI.id, MARCH)]
    assert temperatures(first.result()) == temperatures(second.result()) == [-1.0, -2.0, -3.0]


async def test_a_month_stored_just_before_its_flight_is_not_fetched_again() -> None:
    setup = Setup()
    await setup.stored(JCI, MARCH, fetched_at=NOW - timedelta(days=100))
    # The request's first look at the store misses the month, as if another
    # request stored it right after: the flight's own read must catch it.
    setup.store = FirstLookMisses(setup.store)

    report = await setup.service().weather(query(MARCH))

    assert setup.source.calls == []
    assert temperatures(report) == [-1.0, -2.0, -3.0]


async def test_at_most_four_months_are_fetched_at_once() -> None:
    setup = Setup(source=FakeSource(hold=asyncio.Event()))
    service = setup.service()

    async with asyncio.TaskGroup() as group:
        group.create_task(service.weather(query(TimeRange(utc(2025, 1, 1), utc(2025, 7, 1)))))
        await settle()
        running_while_held = setup.source.running
        assert setup.source.hold is not None
        setup.source.hold.set()

    assert running_while_held == 4
    assert setup.source.most_at_once == 4
    assert len(setup.source.calls) == 6


async def test_a_nearly_used_up_quota_stops_further_fetches() -> None:
    setup = Setup(limits=LoadLimits(concurrent_fetches=1))
    setup.source.returns(JCI.id, MARCH.start, readings(JCI, MARCH), remaining_calls=2)

    with pytest.raises(LoadingInProgressError) as loading:
        await setup.service().weather(query(TimeRange(MARCH.start, MAY.end)))

    assert (loading.value.months_loaded, loading.value.months_total) == (1, 3)
    assert setup.source.calls == [(JCI.id, MARCH)]


async def test_at_the_deadline_the_request_answers_and_the_fetch_finishes_in_the_background() -> (
    None
):
    setup = Setup(
        source=FakeSource(hold=asyncio.Event()),
        limits=LoadLimits(deadline=timedelta(milliseconds=50)),
    )
    setup.source.returns(JCI.id, MARCH.start, readings(JCI, MARCH))

    with pytest.raises(LoadingInProgressError) as loading:
        async with asyncio.timeout(1):  # fail, not hang, if the deadline doesn't work
            await setup.service().weather(query(MARCH))
    assert setup.source.hold is not None
    setup.source.hold.set()
    await settle()

    assert (loading.value.months_loaded, loading.value.months_total) == (0, 1)
    assert MARCH.start in await setup.store.chunks(JCI.id, MARCH)


async def test_a_recheck_cut_by_the_deadline_serves_stored_data_as_stale() -> None:
    setup = Setup(
        source=FakeSource(hold=asyncio.Event()),
        limits=LoadLimits(deadline=timedelta(milliseconds=50)),
    )
    await setup.stored(JCI, DECEMBER, fetched_at=NOW - timedelta(hours=7))

    async with asyncio.timeout(1):  # fail, not hang, if the deadline doesn't work
        report = await setup.service().weather(query(DECEMBER_SO_FAR))
    assert setup.source.hold is not None
    setup.source.hold.set()
    await settle()

    assert report.stale
    assert temperatures(report) == [-1.0, -2.0, -3.0]


# --- Test doubles only these tests need --------------------------------------------------------


@dataclass
class FlakySource:
    """Fails with SourceDownError `failures` times, then answers."""

    failures: int
    answer: FetchResult
    calls: list[tuple[str, TimeRange]] = field(default_factory=list)

    async def fetch(self, station_id: str, period: TimeRange) -> FetchResult:
        self.calls.append((station_id, period))
        if len(self.calls) <= self.failures:
            raise SourceDownError
        return self.answer


class FirstLookMisses:
    """A store whose first `chunks` read finds nothing."""

    def __init__(self, inner: ObservationStore) -> None:
        self._inner = inner
        self._looked = False

    async def chunks(self, station_id: str, period: TimeRange) -> dict[datetime, Chunk]:
        if not self._looked:
            self._looked = True
            return {}
        return await self._inner.chunks(station_id, period)

    async def save_month(self, chunk: Chunk, observations: Sequence[Observation]) -> None:
        await self._inner.save_month(chunk, observations)

    async def observations(self, station_id: str, period: TimeRange) -> list[Observation]:
        return await self._inner.observations(station_id, period)

    async def source_name(self, station_id: str) -> str | None:
        return await self._inner.source_name(station_id)


async def test_the_default_clock_is_utc() -> None:
    setup = Setup()
    await setup.stored(JCI, MARCH, fetched_at=NOW)
    service = WeatherService(
        source=setup.source,
        store=setup.store,
        limiter=setup.limiter,
        retry=RetryPolicy(lambda _: False),
        breaker=CircuitBreaker(lambda _: False),
        freshness=FreshnessPolicy(),
    )

    report = await service.weather(query(MARCH))  # a clock not in UTC is refused

    assert temperatures(report) == [-1.0, -2.0, -3.0]
