"""The observation store on Postgres."""

import asyncio
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Delete, Row, delete, insert, select
from sqlalchemy.dialects.postgresql import Insert
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncEngine

from aemet_weather.domain.chunks import Chunk
from aemet_weather.domain.models import Observation
from aemet_weather.domain.ranges import TimeRange, month_of
from aemet_weather.storage import tables
from aemet_weather.storage.connections import begin, connect


class PostgresStore:
    """Keeps fetched months in Postgres. Implements the ObservationStore port."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def chunks(self, station_id: str, period: TimeRange) -> dict[datetime, Chunk]:
        columns = tables.chunks.c
        query = select(tables.chunks).where(
            columns.station_id == station_id,
            columns.month_start >= month_of(period.start).start,
            columns.month_start < period.end,
        )
        async with connect(self._engine) as connection:
            rows = await connection.execute(query)
            stored = [_chunk_from(row) for row in rows]

        return {chunk.month_start: chunk for chunk in stored}

    async def save_month(self, chunk: Chunk, observations: Sequence[Observation]) -> None:
        chunk.check_matches(observations)
        delete_month = _delete_month(chunk.station_id, month_of(chunk.month_start))
        rows = [_row_of(observation) for observation in observations]
        upsert_chunk = _upsert_chunk(chunk)

        async with begin(self._engine) as connection:  # one transaction: all or nothing
            await connection.execute(delete_month)
            if rows:
                await connection.execute(insert(tables.observations), rows)
            await connection.execute(upsert_chunk)

    async def observations(self, station_id: str, period: TimeRange) -> list[Observation]:
        columns = tables.observations.c
        query = (
            select(tables.observations)
            .where(
                columns.station_id == station_id,
                columns.observed_at >= period.start,
                columns.observed_at < period.end,
            )
            .order_by(columns.observed_at)
        )
        async with connect(self._engine) as connection:
            result = await connection.execute(query)
            rows = result.all()

        # Ten years of readings are about half a million rows: turning them into
        # observations takes about a second, so it runs off the event loop.
        return await asyncio.to_thread(_observations_from, rows)

    async def source_name(self, station_id: str) -> str | None:
        columns = tables.chunks.c
        query = (
            select(columns.station_name)
            .where(columns.station_id == station_id, columns.station_name.is_not(None))
            .order_by(columns.month_start.desc())
            .limit(1)
        )
        async with connect(self._engine) as connection:
            name: str | None = await connection.scalar(query)

        return name


def _delete_month(station_id: str, month: TimeRange) -> Delete:
    """Delete a station's readings within one month."""
    columns = tables.observations.c
    return delete(tables.observations).where(
        columns.station_id == station_id,
        columns.observed_at >= month.start,
        columns.observed_at < month.end,
    )


def _upsert_chunk(chunk: Chunk) -> Insert:
    """Insert the chunk's record, or overwrite the one already stored for its month."""
    new_chunk = upsert(tables.chunks).values(
        station_id=chunk.station_id,
        month_start=chunk.month_start,
        row_count=chunk.row_count,
        station_name=chunk.station_name,
        fetched_at=chunk.fetched_at,
    )
    columns = tables.chunks.c
    return new_chunk.on_conflict_do_update(
        index_elements=[columns.station_id, columns.month_start],
        set_={
            "row_count": new_chunk.excluded.row_count,
            "station_name": new_chunk.excluded.station_name,
            "fetched_at": new_chunk.excluded.fetched_at,
        },
    )


def _row_of(observation: Observation) -> dict[str, Any]:
    return {
        "station_id": observation.station_id,
        "observed_at": observation.observed_at,
        "temperature": observation.temperature,
        "pressure": observation.pressure,
        "wind_speed": observation.wind_speed,
    }


def _chunk_from(row: Row[Any]) -> Chunk:
    return Chunk(
        station_id=row.station_id,
        month_start=row.month_start,
        row_count=row.row_count,
        fetched_at=row.fetched_at,
        station_name=row.station_name,
    )


def _observations_from(rows: Sequence[Row[Any]]) -> list[Observation]:
    return [_observation_from(row) for row in rows]


def _observation_from(row: Row[Any]) -> Observation:
    return Observation(
        station_id=row.station_id,
        observed_at=row.observed_at,
        temperature=row.temperature,
        pressure=row.pressure,
        wind_speed=row.wind_speed,
    )
