"""What only the Postgres store can show: a failed save changes nothing."""

import pytest
from sqlalchemy.exc import IntegrityError

from aemet_weather.domain.chunks import Chunk
from aemet_weather.domain.models import Observation
from aemet_weather.domain.ranges import TimeRange
from aemet_weather.storage.postgres import PostgresStore
from tests.builders import TEN_MINUTES, utc
from tests.conftest import empty_database

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

JANUARY = TimeRange(utc(2025, 1, 1), utc(2025, 2, 1))


def reading(minutes: int, temperature: float) -> Observation:
    return Observation("89064", JANUARY.start + minutes * TEN_MINUTES, temperature, None, None)


async def test_a_failed_save_leaves_the_stored_month_as_it_was(database_url: str) -> None:
    async with empty_database(database_url) as engine:
        store = PostgresStore(engine)
        original = [reading(0, 1.0), reading(1, 1.0), reading(2, 1.0)]
        stored_chunk = Chunk("89064", JANUARY.start, 3, utc(2026, 12, 11, 9))
        await store.save_month(stored_chunk, original)
        # The same instant twice breaks the primary key, halfway through the save.
        broken = [reading(0, 2.0), reading(0, 2.0)]

        with pytest.raises(IntegrityError):
            await store.save_month(Chunk("89064", JANUARY.start, 2, utc(2026, 12, 11, 15)), broken)

        assert await store.observations("89064", JANUARY) == original
        assert await store.chunks("89064", JANUARY) == {JANUARY.start: stored_chunk}
