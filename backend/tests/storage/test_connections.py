"""Connection failures become StoreUnavailableError; other database errors keep their type."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import cast

import pytest
from sqlalchemy import exc
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from aemet_weather.domain.ranges import TimeRange
from aemet_weather.ports import CallSlot, StoreUnavailableError
from aemet_weather.storage import connections
from aemet_weather.storage.connections import check_database, connect
from aemet_weather.storage.postgres import PostgresStore
from aemet_weather.storage.upstream_limiter import UpstreamRateLimiter
from tests.builders import utc
from tests.conftest import empty_database

pytestmark = pytest.mark.anyio

JANUARY = TimeRange(utc(2025, 1, 1), utc(2025, 2, 1))


@pytest.fixture
async def unreachable() -> AsyncIterator[AsyncEngine]:
    """An engine for a database nobody listens for: connecting is refused at once."""
    engine = create_async_engine("postgresql+asyncpg://u:pw@localhost:9/nothing")
    yield engine
    await engine.dispose()


async def test_reading_from_an_unreachable_database_says_the_store_is_unavailable(
    unreachable: AsyncEngine,
) -> None:
    store = PostgresStore(unreachable)

    with pytest.raises(StoreUnavailableError, match="OSError"):
        await store.observations("89064", JANUARY)


async def test_the_rate_limiter_on_an_unreachable_database_says_the_store_is_unavailable(
    unreachable: AsyncEngine,
) -> None:
    limiter = UpstreamRateLimiter(unreachable, max_wait=timedelta(seconds=1))

    with pytest.raises(StoreUnavailableError):
        await limiter.acquire("89064", JANUARY.start)


async def test_recording_a_call_on_an_unreachable_database_says_the_store_is_unavailable(
    unreachable: AsyncEngine,
) -> None:
    limiter = UpstreamRateLimiter(unreachable, max_wait=timedelta(seconds=1))

    with pytest.raises(StoreUnavailableError):
        await limiter.record(CallSlot(1), "ok", timedelta(milliseconds=5))


async def test_an_unreachable_database_is_not_ready(unreachable: AsyncEngine) -> None:
    with pytest.raises(StoreUnavailableError):
        await check_database(unreachable)


@pytest.mark.integration
async def test_a_running_database_is_ready(database_url: str) -> None:
    async with empty_database(database_url) as engine:
        await check_database(engine)


class FailingEngine:
    """Stands in for an AsyncEngine whose connections fail with `error`, or hang."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[None]:
        if self.error is None:
            await asyncio.sleep(10)  # never answers
        else:
            raise self.error
        yield


def broken(error_type: type[exc.DBAPIError]) -> exc.DBAPIError:
    return error_type("SELECT 1", None, Exception("connection lost"))


@pytest.mark.parametrize(
    "error",
    [
        ConnectionRefusedError(),
        broken(exc.OperationalError),
        broken(exc.InterfaceError),
        exc.TimeoutError("pool exhausted"),
    ],
    ids=["refused", "operational", "interface", "pool timeout"],
)
async def test_connection_failures_say_the_store_is_unavailable(error: Exception) -> None:
    engine = cast(AsyncEngine, FailingEngine(error))

    with pytest.raises(StoreUnavailableError):
        async with connect(engine):
            pass


async def test_an_error_in_what_was_asked_keeps_its_type() -> None:
    engine = cast(AsyncEngine, FailingEngine(broken(exc.IntegrityError)))

    with pytest.raises(exc.IntegrityError):
        async with connect(engine):
            pass


async def test_a_database_that_does_not_answer_in_time_is_not_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(connections, "_READY_TIMEOUT", timedelta(milliseconds=10))
    engine = cast(AsyncEngine, FailingEngine())

    with pytest.raises(StoreUnavailableError, match="in time"):
        await check_database(engine)
