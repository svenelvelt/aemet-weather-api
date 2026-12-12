"""The Postgres store keeps the event loop free while it turns rows into observations."""

import asyncio
import time
from collections.abc import Sequence

import pytest

from aemet_weather.domain.chunks import Chunk
from aemet_weather.domain.models import Observation
from aemet_weather.storage import postgres
from aemet_weather.storage.postgres import PostgresStore
from tests.builders import utc
from tests.conftest import empty_database
from tests.contract.test_store_contract import JANUARY, month_of_readings
from tests.event_loop import EventLoopTicker

pytestmark = [pytest.mark.anyio, pytest.mark.integration]


def slow_conversion(rows: Sequence[object]) -> list[Observation]:
    """Converting rows that holds its thread for 0.3 s, like ten years of readings do."""
    time.sleep(0.3)
    return []


async def test_reading_many_rows_leaves_the_event_loop_free(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(postgres, "_observations_from", slow_conversion)
    ticker = EventLoopTicker()
    async with empty_database(database_url) as engine:
        store = PostgresStore(engine)
        readings = month_of_readings("89064", JANUARY)
        chunk = Chunk("89064", JANUARY.start, len(readings), utc(2026, 12, 11), "JCI")
        await store.save_month(chunk, readings)

        async with asyncio.timeout(5), asyncio.TaskGroup() as group:
            ticking = group.create_task(ticker.run())
            await store.observations("89064", JANUARY)
            ticking.cancel()

    # 0.3 s of blocking work: a free loop ticks about 30 times, a blocked one not at all.
    assert ticker.ticks >= 10
