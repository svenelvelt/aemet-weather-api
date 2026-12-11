"""Opening database connections, with connection failures reported as StoreUnavailableError."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import timedelta
from typing import Final

from sqlalchemy import exc, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from aemet_weather.ports import StoreUnavailableError

_READY_TIMEOUT: Final = timedelta(seconds=2)


@asynccontextmanager
async def connect(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """A connection for reading; see `AsyncEngine.connect`."""
    with _unavailable_on_connection_errors():
        async with engine.connect() as connection:
            yield connection


@asynccontextmanager
async def begin(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """A connection in a transaction, committed at the end; see `AsyncEngine.begin`."""
    with _unavailable_on_connection_errors():
        async with engine.begin() as connection:
            yield connection


async def check_database(engine: AsyncEngine) -> None:
    """Raise StoreUnavailableError unless the database answers within a moment."""
    try:
        async with asyncio.timeout(_READY_TIMEOUT.total_seconds()), connect(engine) as connection:
            await connection.execute(text("SELECT 1"))
    except TimeoutError as error:
        raise StoreUnavailableError("the database did not answer in time") from error


@contextmanager
def _unavailable_on_connection_errors() -> Iterator[None]:
    try:
        yield
    except (OSError, exc.OperationalError, exc.InterfaceError, exc.TimeoutError) as error:
        # OSError: refused or unknown host (asyncpg doesn't wrap these).
        # OperationalError, InterfaceError: the connection broke during a query.
        # TimeoutError: no pooled connection became free in time.
        raise StoreUnavailableError(
            f"the database is unavailable: {type(error).__name__}"
        ) from error
