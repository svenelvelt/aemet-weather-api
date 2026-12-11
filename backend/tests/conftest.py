from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Final

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from testcontainers.community.postgres import PostgresContainer

BACKEND: Final = Path(__file__).parent.parent
# The newest major version Azure Database for PostgreSQL offers, as in production.
POSTGRES_IMAGE: Final = "postgres:18-alpine"


@pytest.fixture
def anyio_backend() -> str:
    """Run async tests on asyncio, the event loop the app runs on."""
    return "asyncio"


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """A real Postgres, migrated to the latest schema, shared by the whole run.

    Started only when an integration test asks for it (needs Docker).
    """
    with PostgresContainer(POSTGRES_IMAGE, driver="asyncpg") as postgres:
        url = postgres.get_connection_url()
        command.upgrade(alembic_config(url), "head")
        yield url


def alembic_config(url: str) -> Config:
    config = Config(BACKEND / "alembic.ini")
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    # Keep pytest's logging setup: alembic.ini's would replace it mid-run.
    config.attributes["configure_logging"] = False
    return config


@asynccontextmanager
async def empty_database(url: str) -> AsyncIterator[AsyncEngine]:
    """An engine on the shared test database, with every table emptied first."""
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("TRUNCATE observations, chunks, upstream_calls"))
        yield engine
    finally:
        await engine.dispose()
