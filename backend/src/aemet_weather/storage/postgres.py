"""The observation store on Postgres."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, insert, select
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncEngine

from aemet_weather.domain.chunks import Chunk
from aemet_weather.domain.models import Observation
from aemet_weather.domain.ranges import TimeRange, month_of
from aemet_weather.storage import tables


class PostgresStore:
    """Keeps fetched months in Postgres. Implements the ObservationStore port."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def chunks(self, station_id: str, period: TimeRange) -> dict[datetime, Chunk]:
        query = select(tables.chunks).where(
            tables.chunks.c.station_id == station_id,
            tables.chunks.c.month_start >= month_of(period.start).start,
            tables.chunks.c.month_start < period.end,
        )
        async with self._engine.connect() as connection:
            rows = await connection.execute(query)
            return {
                row.month_start: Chunk(
                    row.station_id, row.month_start, row.row_count, row.fetched_at, row.station_name
                )
                for row in rows
            }

    async def save_month(self, chunk: Chunk, observations: Sequence[Observation]) -> None:
        chunk.check_matches(observations)
        month = month_of(chunk.month_start)
        async with self._engine.begin() as connection:  # one transaction: all or nothing
            await connection.execute(
                delete(tables.observations).where(
                    tables.observations.c.station_id == chunk.station_id,
                    tables.observations.c.observed_at >= month.start,
                    tables.observations.c.observed_at < month.end,
                )
            )
            if observations:
                await connection.execute(
                    insert(tables.observations),
                    [
                        {
                            "station_id": o.station_id,
                            "observed_at": o.observed_at,
                            "temperature": o.temperature,
                            "pressure": o.pressure,
                            "wind_speed": o.wind_speed,
                        }
                        for o in observations
                    ],
                )
            new_chunk = upsert(tables.chunks).values(
                station_id=chunk.station_id,
                month_start=chunk.month_start,
                row_count=chunk.row_count,
                station_name=chunk.station_name,
                fetched_at=chunk.fetched_at,
            )
            await connection.execute(
                new_chunk.on_conflict_do_update(
                    index_elements=[tables.chunks.c.station_id, tables.chunks.c.month_start],
                    set_={
                        "row_count": new_chunk.excluded.row_count,
                        "station_name": new_chunk.excluded.station_name,
                        "fetched_at": new_chunk.excluded.fetched_at,
                    },
                )
            )

    async def observations(self, station_id: str, period: TimeRange) -> list[Observation]:
        query = (
            select(tables.observations)
            .where(
                tables.observations.c.station_id == station_id,
                tables.observations.c.observed_at >= period.start,
                tables.observations.c.observed_at < period.end,
            )
            .order_by(tables.observations.c.observed_at)
        )
        async with self._engine.connect() as connection:
            rows = await connection.execute(query)
            return [
                Observation(
                    row.station_id, row.observed_at, row.temperature, row.pressure, row.wind_speed
                )
                for row in rows
            ]
