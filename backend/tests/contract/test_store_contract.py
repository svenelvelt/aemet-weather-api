"""What every ObservationStore must do. Runs against each implementation."""

from collections.abc import AsyncIterator
from datetime import datetime

import pytest

from aemet_weather.domain.chunks import Chunk, ChunkStatus
from aemet_weather.domain.models import Observation
from aemet_weather.domain.ranges import TimeRange
from aemet_weather.ports import ObservationStore
from aemet_weather.storage.postgres import PostgresStore
from tests.builders import TEN_MINUTES, utc
from tests.conftest import empty_database
from tests.fakes import InMemoryStore

pytestmark = pytest.mark.anyio

JANUARY = TimeRange(utc(2025, 1, 1), utc(2025, 2, 1))
FEBRUARY = TimeRange(utc(2025, 2, 1), utc(2025, 3, 1))
FETCHED_AT = utc(2026, 12, 11, 9)


@pytest.fixture(params=["memory", pytest.param("postgres", marks=pytest.mark.integration)])
def backing(request: pytest.FixtureRequest) -> str | None:
    """The database URL for the Postgres run (started only then), None for the fake."""
    return request.getfixturevalue("database_url") if request.param == "postgres" else None


@pytest.fixture
async def store(backing: str | None) -> AsyncIterator[ObservationStore]:
    if backing is None:
        yield InMemoryStore()
        return
    async with empty_database(backing) as engine:
        yield PostgresStore(engine)


def reading(station_id: str, at: datetime, temperature: float = -1.0) -> Observation:
    return Observation(station_id, at, temperature, 990.0, 5.0)


def month_of_readings(station_id: str, month: TimeRange, count: int = 3) -> list[Observation]:
    return [reading(station_id, month.start + i * TEN_MINUTES) for i in range(count)]


def chunk_for(
    station_id: str,
    month: TimeRange,
    observations: list[Observation],
    name: str | None = "JCI Estacion",
) -> Chunk:
    return Chunk(station_id, month.start, len(observations), FETCHED_AT, name)


async def save(store: ObservationStore, station_id: str, month: TimeRange, count: int = 3) -> None:
    observations = month_of_readings(station_id, month, count)
    await store.save_month(chunk_for(station_id, month, observations), observations)


async def test_a_saved_month_reads_back_oldest_first(store: ObservationStore) -> None:
    observations = month_of_readings("89064", JANUARY)
    await store.save_month(chunk_for("89064", JANUARY, observations), list(reversed(observations)))

    assert await store.observations("89064", JANUARY) == observations


async def test_reading_keeps_the_period_half_open(store: ObservationStore) -> None:
    await save(store, "89064", JANUARY, count=6)
    start = JANUARY.start + TEN_MINUTES
    end = JANUARY.start + 4 * TEN_MINUTES

    result = await store.observations("89064", TimeRange(start, end))

    assert [o.observed_at for o in result] == [start, start + TEN_MINUTES, start + 2 * TEN_MINUTES]


async def test_reading_spans_months(store: ObservationStore) -> None:
    await save(store, "89064", JANUARY)
    await save(store, "89064", FEBRUARY)

    result = await store.observations("89064", TimeRange(JANUARY.start, FEBRUARY.end))

    assert len(result) == 6


async def test_stations_are_kept_apart(store: ObservationStore) -> None:
    await save(store, "89064", JANUARY, count=3)
    await save(store, "89070", JANUARY, count=2)

    assert len(await store.observations("89064", JANUARY)) == 3
    assert set((await store.chunks("89070", JANUARY)).values()) == {
        chunk_for("89070", JANUARY, month_of_readings("89070", JANUARY, 2))
    }


async def test_saving_a_month_again_replaces_it(store: ObservationStore) -> None:
    # The source is the truth: readings it no longer sends are dropped.
    await save(store, "89064", JANUARY, count=4)
    updated = [reading("89064", JANUARY.start + i * TEN_MINUTES, temperature=2.0) for i in range(2)]
    chunk = Chunk("89064", JANUARY.start, 2, utc(2026, 12, 11, 15), "JCI Estacion")

    await store.save_month(chunk, updated)

    assert await store.observations("89064", JANUARY) == updated
    assert await store.chunks("89064", JANUARY) == {JANUARY.start: chunk}


async def test_replacing_a_month_leaves_other_months_and_stations_alone(
    store: ObservationStore,
) -> None:
    await save(store, "89064", JANUARY)
    await save(store, "89064", FEBRUARY)
    await save(store, "89070", JANUARY)

    await store.save_month(Chunk("89064", JANUARY.start, 0, FETCHED_AT), [])

    assert await store.observations("89064", JANUARY) == []
    assert len(await store.observations("89064", FEBRUARY)) == 3
    assert len(await store.observations("89070", JANUARY)) == 3


async def test_an_empty_month_is_remembered(store: ObservationStore) -> None:
    chunk = Chunk("89064", JANUARY.start, 0, FETCHED_AT)

    await store.save_month(chunk, [])

    assert await store.observations("89064", JANUARY) == []
    stored = await store.chunks("89064", JANUARY)
    assert stored[JANUARY.start].status is ChunkStatus.EMPTY


async def test_chunks_are_the_stored_months_overlapping_the_period(
    store: ObservationStore,
) -> None:
    await save(store, "89064", JANUARY)
    await save(store, "89064", FEBRUARY)
    end_of_january = TimeRange(utc(2025, 1, 31), utc(2025, 2, 1))

    assert list(await store.chunks("89064", end_of_january)) == [JANUARY.start]
    assert list(await store.chunks("89064", TimeRange(utc(2025, 1, 31), utc(2025, 2, 2)))) == [
        JANUARY.start,
        FEBRUARY.start,
    ]


async def test_months_never_saved_have_no_chunk(store: ObservationStore) -> None:
    assert await store.chunks("89064", JANUARY) == {}
    assert await store.observations("89064", JANUARY) == []


async def test_readings_that_do_not_match_the_month_are_refused(store: ObservationStore) -> None:
    february_reading = [reading("89064", FEBRUARY.start)]

    with pytest.raises(ValueError, match="outside"):
        await store.save_month(chunk_for("89064", JANUARY, february_reading), february_reading)

    assert await store.chunks("89064", JANUARY) == {}


async def test_the_source_name_is_the_one_in_the_latest_month(store: ObservationStore) -> None:
    january = month_of_readings("89064", JANUARY)
    february = month_of_readings("89064", FEBRUARY)
    await store.save_month(chunk_for("89064", FEBRUARY, february, "JCI new name"), february)
    await store.save_month(chunk_for("89064", JANUARY, january, "JCI old name"), january)

    assert await store.source_name("89064") == "JCI new name"


async def test_a_later_month_without_a_name_keeps_the_earlier_name(
    store: ObservationStore,
) -> None:
    january = month_of_readings("89064", JANUARY)
    await store.save_month(chunk_for("89064", JANUARY, january, "JCI Estacion"), january)
    await store.save_month(chunk_for("89064", FEBRUARY, [], None), [])

    assert await store.source_name("89064") == "JCI Estacion"


async def test_a_station_the_source_never_named_has_no_source_name(
    store: ObservationStore,
) -> None:
    await store.save_month(chunk_for("89064", JANUARY, [], None), [])

    assert await store.source_name("89064") is None
    assert await store.source_name("89070") is None
