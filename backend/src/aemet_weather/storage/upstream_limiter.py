"""The limit on calls to the upstream source, shared by every replica."""

import asyncio
import logging
import time
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy import Select, delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from aemet_weather.ports import CallSlot, NoCallSlotError
from aemet_weather.storage import tables
from aemet_weather.storage.connections import begin

logger = logging.getLogger(__name__)

# Any fixed number works, as long as nothing else in the database locks it.
# These are the bytes of "AEMET", so it is easy to recognise in pg_locks.
_LOCK_ID: Final = 0x41454D4554
_KEEP_CALLS_FOR: Final = timedelta(days=7)


class UpstreamRateLimiter:
    """At most `limit` calls to the source in any `window`, across all replicas.

    Kept in Postgres. The window slides: a fixed per-minute counter would
    allow `limit` calls at the end of one minute and `limit` more at the start
    of the next. Each call is a row in `upstream_calls`, timed by the database
    clock so replicas with skewed clocks agree, and counted under an advisory
    lock so two replicas can't both take the last slot. Implements the
    RateLimiter port.
    """

    def __init__(
        self,
        engine: AsyncEngine,
        *,
        limit: int = 15,
        window: timedelta = timedelta(seconds=60),
        max_wait: timedelta = timedelta(seconds=5),
    ) -> None:
        if limit < 1:
            raise ValueError(f"limit must be at least 1, got {limit}")
        self._engine = engine
        self._limit = limit
        self._window = window
        self._max_wait = max_wait

    async def acquire(self, station_id: str, month_start: datetime) -> CallSlot:
        """Reserve one call to the source, waiting briefly if none is free.

        Gives up within `max_wait`: each round either reserves a call, refuses,
        or sleeps only as long as the budget still allows.
        """
        give_up_at = time.monotonic() + self._max_wait.total_seconds()
        while True:
            try:
                return await self._reserve(station_id, month_start)
            except NoCallSlotError as busy:
                wait = busy.retry_after.total_seconds()
                if time.monotonic() + wait > give_up_at:
                    raise
                logger.info("all %d calls in use; waiting %.1f s for one", self._limit, wait)
                await asyncio.sleep(wait)

    async def record(self, slot: CallSlot, outcome: str, duration: timedelta) -> None:
        duration_ms = round(duration / timedelta(milliseconds=1))
        statement = (
            update(tables.upstream_calls)
            .where(tables.upstream_calls.c.id == slot.id)
            .values(outcome=outcome, duration_ms=duration_ms)
        )
        async with begin(self._engine) as connection:
            await connection.execute(statement)

    async def _reserve(self, station_id: str, month_start: datetime) -> CallSlot:
        """Reserve a call, or raise NoCallSlotError saying when one frees up.

        One transaction holding the advisory lock until it ends, so callers on
        every replica take turns.
        """
        take_turn = select(func.pg_advisory_xact_lock(_LOCK_ID))
        delete_old_calls = delete(tables.upstream_calls).where(
            tables.upstream_calls.c.called_at < func.clock_timestamp() - _KEEP_CALLS_FOR
        )
        time_until_free = self._time_until_free()
        reserve_call = (
            insert(tables.upstream_calls)
            .values(
                called_at=func.clock_timestamp(), station_id=station_id, month_start=month_start
            )
            .returning(tables.upstream_calls.c.id)
        )

        async with begin(self._engine) as connection:
            await connection.execute(take_turn)
            await connection.execute(delete_old_calls)
            free_in: timedelta | None = await connection.scalar(time_until_free)
            if free_in is not None:
                raise NoCallSlotError(free_in)
            reserved = await connection.execute(reserve_call)
            slot_id = reserved.scalar_one()

        return CallSlot(slot_id)

    def _time_until_free(self) -> Select[tuple[timedelta]]:
        """How long until a call is free, or no row while one is free now.

        Finds the limit-th newest call in the window: while it is in the
        window, all calls are in use, and a slot frees up when it leaves.
        """
        called_at = tables.upstream_calls.c.called_at
        return (
            select(called_at + self._window - func.clock_timestamp())
            .where(called_at > func.clock_timestamp() - self._window)
            .order_by(called_at.desc())
            .offset(self._limit - 1)
            .limit(1)
        )
