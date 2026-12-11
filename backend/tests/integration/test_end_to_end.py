"""The whole service on a real Postgres, with only AEMET replaced by a mock over HTTP."""

import json
import re
import time
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import respx
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from aemet_weather.aemet.client import AemetClient
from aemet_weather.domain.chunks import FreshnessPolicy
from aemet_weather.domain.models import Aggregation, Field, Station
from aemet_weather.domain.ranges import TimeRange, month_of
from aemet_weather.domain.time_rules import parse_instant
from aemet_weather.ports import SourceError
from aemet_weather.resilience.circuit_breaker import CircuitBreaker
from aemet_weather.resilience.retry import RetryPolicy
from aemet_weather.service import WeatherQuery, WeatherService
from aemet_weather.storage import tables
from aemet_weather.storage.postgres import PostgresStore
from aemet_weather.storage.upstream_limiter import UpstreamRateLimiter
from tests.builders import ALL_FIELDS, TEN_MINUTES, utc
from tests.conftest import empty_database

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

BASE_URL = "https://opendata.aemet.example/opendata"
DATOS_HOST = "https://datos.aemet.example"
NOW = utc(2026, 12, 11, 12)
JCI = Station("89064", "Juan Carlos I", date(1988, 1, 1))


class MockAemet:
    """AEMET's two steps over HTTP: an index answer with a `datos` link, then the records.

    Each month gets a reading every 10 minutes; the temperature is the day of the
    month, so daily means are easy to check.
    """

    def __init__(self, router: respx.MockRouter) -> None:
        index_url = re.escape(BASE_URL) + (
            r"/api/antartida/datos/fechaini/(?P<first>[^/]+)/fechafin/[^/]+/estacion/(?P<station>\w+)"
        )
        datos_url = re.escape(DATOS_HOST) + r"/(?P<station>\w+)/(?P<first>[^/]+)"
        self.index = router.get(url__regex=index_url).mock(side_effect=self._index)
        self.datos = router.get(url__regex=datos_url).mock(side_effect=self._datos)

    def _index(self, request: httpx.Request, station: str, first: str) -> httpx.Response:
        answer = {"descripcion": "exito", "estado": 200, "datos": f"{DATOS_HOST}/{station}/{first}"}
        return httpx.Response(200, json=answer, headers={"Remaining-request-endpoint": "18"})

    def _datos(self, request: httpx.Request, station: str, first: str) -> httpx.Response:
        start = datetime.strptime(first, "%Y-%m-%dT%H:%M:%SUTC").replace(tzinfo=UTC)
        month = month_of(start)
        records = []
        observed_at = month.start
        while observed_at < month.end:
            records.append(_record(station, observed_at))
            observed_at += TEN_MINUTES
        body = json.dumps(records).encode("iso-8859-15")
        return httpx.Response(200, content=body)


def _record(station: str, observed_at: datetime) -> dict[str, object]:
    return {
        "identificacion": station,
        "nombre": "JCI Estacion meteorologica",
        "fhora": observed_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "temp": float(observed_at.day),
        "pres": 990.0,
        "vel": "NaN",
    }


@pytest.fixture
def aemet() -> Iterator[MockAemet]:
    with respx.mock(assert_all_called=False) as router:
        yield MockAemet(router)


@pytest.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    async with empty_database(database_url) as engine:
        yield engine


@pytest.fixture
async def service(engine: AsyncEngine) -> AsyncIterator[WeatherService]:
    async with httpx.AsyncClient() as http:
        yield WeatherService(
            source=AemetClient(http, SecretStr("test-key"), BASE_URL),
            store=PostgresStore(engine),
            limiter=UpstreamRateLimiter(engine),
            retry=RetryPolicy(lambda e: isinstance(e, SourceError) and e.retryable),
            breaker=CircuitBreaker(lambda e: isinstance(e, SourceError) and e.outage),
            freshness=FreshnessPolicy(),
            clock=lambda: NOW,
        )


def daily(start: str, end: str) -> WeatherQuery:
    """A daily query for Madrid-time bounds, as a caller would send them."""
    period = TimeRange(parse_instant(start), parse_instant(end))
    return WeatherQuery(period, (JCI,), Aggregation.DAILY, ALL_FIELDS)


async def test_a_cold_request_loads_from_aemet_and_a_repeat_is_served_from_postgres(
    aemet: MockAemet, service: WeatherService, engine: AsyncEngine
) -> None:
    spring = daily("2025-03-01T00:00:00", "2025-06-01T00:00:00")

    first = await service.weather(spring)
    second = await service.weather(spring)

    points = first.series[0].points
    assert len(points) == 92  # March, April and May, in Madrid days
    # Madrid is UTC+1 in March: its 2 March runs from 1 March 23:00 UTC, so one
    # hour of readings says "day 1" and 23 hours say "day 2".
    assert points[1].values[Field.TEMPERATURE] == round((6 * 1 + 138 * 2) / 144, 2)
    assert points[1].values[Field.WIND_SPEED] is None
    assert first.series[0].station_name == "JCI Estacion meteorologica"
    assert not first.stale
    assert second == first
    # Four UTC months: Madrid's 1 March begins on 28 February at 23:00 UTC.
    # The repeat came from Postgres, so AEMET was asked once per month.
    assert aemet.index.call_count == 4
    async with engine.connect() as connection:
        outcomes = await connection.scalars(select(tables.upstream_calls.c.outcome))
        assert list(outcomes) == ["data"] * 4


async def test_ten_stored_years_are_read_and_aggregated_quickly(
    aemet: MockAemet, service: WeatherService, engine: AsyncEngine
) -> None:
    # Every UTC month the Madrid decade touches, from December 2014 on.
    await _store_readings(engine, TimeRange(utc(2014, 12, 1), utc(2025, 1, 1)))

    started = time.perf_counter()
    report = await service.weather(daily("2015-01-01T00:00:00", "2025-01-01T00:00:00"))
    elapsed = time.perf_counter() - started

    assert len(report.series[0].points) == 3653
    assert aemet.index.call_count == 0
    assert elapsed < 10, f"reading 10 years took {elapsed:.1f} s"


async def _store_readings(engine: AsyncEngine, period: TimeRange) -> None:
    """Fill the store directly, a reading every 10 minutes, as if every month were fetched."""
    readings = text("""
        INSERT INTO observations (station_id, observed_at, temperature, pressure, wind_speed)
        SELECT '89064', t, -1.0, 990.0, 5.0
        FROM generate_series(
            CAST(:start AS timestamptz),
            CAST(:end AS timestamptz) - interval '10 minutes',
            interval '10 minutes'
        ) AS t
    """)
    months = text("""
        INSERT INTO chunks (station_id, month_start, station_name, row_count, fetched_at)
        SELECT '89064', m, 'JCI Estacion meteorologica', 4464, :fetched_at
        FROM generate_series(
            CAST(:start AS timestamptz),
            CAST(:end AS timestamptz) - interval '1 month',
            interval '1 month'
        ) AS m
    """)
    values = {"start": period.start, "end": period.end, "fetched_at": NOW - timedelta(days=1)}
    async with engine.begin() as connection:
        await connection.execute(text("SET LOCAL TIME ZONE 'UTC'"))
        await connection.execute(readings, values)
        await connection.execute(months, values)
        stored = await connection.scalar(select(func.count()).select_from(tables.observations))
    assert stored == (period.end - period.start) / TEN_MINUTES
