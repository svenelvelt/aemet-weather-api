"""The upstream call limiter, on a real Postgres and its clock."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import Row, func, insert, select
from sqlalchemy.ext.asyncio import AsyncEngine

from aemet_weather.ports import NoCallSlotError
from aemet_weather.storage import tables
from aemet_weather.storage.upstream_limiter import UpstreamRateLimiter
from tests.builders import utc
from tests.conftest import empty_database

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

MONTH = utc(2025, 1, 1)


@pytest.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    async with empty_database(database_url) as engine:
        yield engine


def limiter(
    engine: AsyncEngine, *, limit: int, window_s: float, max_wait_s: float
) -> UpstreamRateLimiter:
    return UpstreamRateLimiter(
        engine,
        limit=limit,
        window=timedelta(seconds=window_s),
        max_wait=timedelta(seconds=max_wait_s),
    )


async def call_rows(engine: AsyncEngine) -> list[Row[Any]]:
    async with engine.connect() as connection:
        query = select(tables.upstream_calls).order_by(tables.upstream_calls.c.called_at)
        return list(await connection.execute(query))


async def test_calls_up_to_the_limit_get_a_slot_at_once(engine: AsyncEngine) -> None:
    calls = limiter(engine, limit=3, window_s=60, max_wait_s=5)
    started = time.monotonic()

    slots = [await calls.acquire("89064", MONTH) for _ in range(3)]

    assert time.monotonic() - started < 1
    assert len({slot.id for slot in slots}) == 3
    rows = await call_rows(engine)
    assert [(r.station_id, r.month_start, r.outcome) for r in rows] == [("89064", MONTH, None)] * 3


async def test_a_call_that_would_wait_too_long_is_refused(engine: AsyncEngine) -> None:
    calls = limiter(engine, limit=2, window_s=60, max_wait_s=1)
    await calls.acquire("89064", MONTH)
    await calls.acquire("89064", MONTH)

    with pytest.raises(NoCallSlotError) as refused:
        await calls.acquire("89064", MONTH)

    assert timedelta(seconds=55) < refused.value.retry_after <= timedelta(seconds=60)
    assert len(await call_rows(engine)) == 2


async def test_a_call_waits_for_a_slot_that_frees_up_soon(
    engine: AsyncEngine, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="aemet_weather.storage.upstream_limiter")
    calls = limiter(engine, limit=2, window_s=1.5, max_wait_s=5)
    await calls.acquire("89064", MONTH)
    await calls.acquire("89064", MONTH)
    started = time.monotonic()

    await calls.acquire("89064", MONTH)

    assert time.monotonic() - started >= 1.3
    assert any("waiting" in r.getMessage() for r in caplog.records)


async def test_no_window_ever_holds_more_calls_than_the_limit(engine: AsyncEngine) -> None:
    # Many callers at once, as from several replicas: the advisory lock makes them
    # take turns, and the window slides (no burst where a fixed minute would reset).
    calls = limiter(engine, limit=3, window_s=1, max_wait_s=10)

    await asyncio.gather(*(calls.acquire("89064", MONTH) for _ in range(9)))

    times = [r.called_at for r in await call_rows(engine)]
    assert len(times) == 9
    for earlier, later in zip(times, times[3:], strict=False):
        assert later - earlier >= timedelta(seconds=1)


async def test_the_outcome_and_duration_are_recorded(engine: AsyncEngine) -> None:
    calls = limiter(engine, limit=3, window_s=60, max_wait_s=5)
    slot = await calls.acquire("89064", MONTH)

    await calls.record(slot, "AemetUnavailableError", timedelta(milliseconds=1234.4))

    [row] = await call_rows(engine)
    assert (row.outcome, row.duration_ms) == ("AemetUnavailableError", 1234)


async def test_audit_rows_older_than_a_week_are_deleted(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        for age in (timedelta(days=8), timedelta(days=6)):
            await connection.execute(
                insert(tables.upstream_calls).values(
                    called_at=func.clock_timestamp() - age, station_id="89064", month_start=MONTH
                )
            )

    await limiter(engine, limit=3, window_s=60, max_wait_s=5).acquire("89070", MONTH)

    assert [r.station_id for r in await call_rows(engine)] == ["89064", "89070"]


async def test_a_limit_below_one_is_refused(engine: AsyncEngine) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        limiter(engine, limit=0, window_s=60, max_wait_s=5)
