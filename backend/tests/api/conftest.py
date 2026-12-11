"""The app over HTTP, with the service running on fakes and an unreachable database."""

from collections.abc import AsyncIterator
from datetime import timedelta

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from aemet_weather.api.dependencies import Resources, get_resources
from aemet_weather.domain.chunks import Chunk, FreshnessPolicy
from aemet_weather.domain.models import Observation
from aemet_weather.main import create_app
from aemet_weather.ports import ObservationStore, is_outage, is_retryable
from aemet_weather.resilience.circuit_breaker import CircuitBreaker
from aemet_weather.resilience.retry import RetryPolicy
from aemet_weather.service import LoadLimits, WeatherService
from aemet_weather.settings import Settings
from tests.builders import utc
from tests.fakes import FakeRateLimiter, FakeSource, InMemoryStore

NOW = utc(2026, 12, 11, 12)


async def no_sleep(_: float) -> None:
    return None


class World:
    """What the app runs on in these tests: AEMET is a scripted source, the store is in memory.

    Change `source`, `store` or `limits`, then call `rebuild()` to give the app a
    service using them.
    """

    def __init__(self) -> None:
        self.settings = Settings(
            aemet_api_key=SecretStr("test-key"),
            database_url=SecretStr("postgresql+asyncpg://u:pw@localhost:9/nothing"),
            _env_file=None,
        )
        self.source = FakeSource()
        self.store: ObservationStore = InMemoryStore()
        self.limits = LoadLimits()
        self.service = self.rebuild()

    def rebuild(self) -> WeatherService:
        self.service = WeatherService(
            source=self.source,
            store=self.store,
            limiter=FakeRateLimiter(),
            retry=RetryPolicy(is_retryable, sleep=no_sleep),
            breaker=CircuitBreaker(is_outage),
            freshness=FreshnessPolicy(),
            limits=self.limits,
            clock=lambda: NOW,
        )
        return self.service

    async def store_readings(self, station_id: str, readings: list[Observation]) -> None:
        month_start = readings[0].observed_at.replace(day=1, hour=0, minute=0)
        chunk = Chunk(station_id, month_start, len(readings), NOW - timedelta(hours=1), "JCI Est")
        await self.store.save_month(chunk, readings)


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
async def engine(world: World) -> AsyncIterator[AsyncEngine]:
    """An engine for a database nobody listens for: the readiness check fails at once."""
    engine = create_async_engine(world.settings.database_url.get_secret_value())
    yield engine
    await engine.dispose()


@pytest.fixture
async def client(world: World, engine: AsyncEngine) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(world.settings)
    app.dependency_overrides[get_resources] = lambda: Resources(
        world.settings, engine, world.service
    )
    # Answer bugs with the app's 500 response instead of raising them into the test.
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
