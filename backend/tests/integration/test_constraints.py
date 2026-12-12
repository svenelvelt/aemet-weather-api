"""The database refuses rows that break its rules, whatever code wrote them."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import Table, insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from aemet_weather.storage.tables import chunks, upstream_calls
from tests.builders import utc
from tests.conftest import empty_database

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

CHUNK: dict[str, Any] = {
    "station_id": "89064",
    "month_start": utc(2025, 1, 1),
    "row_count": 4464,
    "fetched_at": utc(2026, 12, 11),
}
CALL: dict[str, Any] = {
    "called_at": utc(2026, 12, 11),
    "station_id": "89064",
    "month_start": utc(2025, 1, 1),
}


@pytest.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    """Empty tables, so rows other tests left behind can't clash with the ones tried here."""
    async with empty_database(database_url) as engine:
        yield engine


async def accepts(engine: AsyncEngine, table: Table, row: dict[str, Any]) -> bool:
    """Whether the database stores the row (always rolled back afterwards)."""
    async with engine.connect() as connection:
        try:
            await connection.execute(insert(table).values(row))
        except IntegrityError:
            return False
        finally:
            await connection.rollback()
    return True


async def test_valid_rows_are_stored(engine: AsyncEngine) -> None:
    assert await accepts(engine, chunks, CHUNK)
    assert await accepts(engine, chunks, CHUNK | {"row_count": 0})
    assert await accepts(engine, upstream_calls, CALL | {"outcome": "data", "duration_ms": 0})


async def test_a_negative_row_count_is_refused(engine: AsyncEngine) -> None:
    assert not await accepts(engine, chunks, CHUNK | {"row_count": -1})


async def test_a_negative_call_duration_is_refused(engine: AsyncEngine) -> None:
    assert not await accepts(engine, upstream_calls, CALL | {"duration_ms": -1})
