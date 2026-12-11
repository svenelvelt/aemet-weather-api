import io
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from testcontainers.community.postgres import PostgresContainer

from aemet_weather.logs import configure_logging

BACKEND: Final = Path(__file__).parent.parent
# The newest major version Azure Database for PostgreSQL offers, as in production.
POSTGRES_IMAGE: Final = "postgres:18-alpine"


@pytest.fixture
def anyio_backend() -> str:
    """Run async tests on asyncio, the event loop the app runs on."""
    return "asyncio"


@dataclass(frozen=True)
class _LoggerState:
    logger: logging.Logger
    level: int
    handlers: list[logging.Handler]
    propagate: bool
    disabled: bool

    @classmethod
    def of(cls, logger: logging.Logger) -> "_LoggerState":
        return cls(logger, logger.level, list(logger.handlers), logger.propagate, logger.disabled)

    def restore(self) -> None:
        self.logger.setLevel(self.level)
        self.logger.handlers = self.handlers
        self.logger.propagate = self.propagate
        self.logger.disabled = self.disabled


@pytest.fixture
def restored_logging() -> Iterator[None]:
    """Let a test configure the process's logging; put it back as it was afterwards."""
    names = ("", "httpx", "httpcore", "uvicorn", "uvicorn.error", "uvicorn.access")
    saved = [_LoggerState.of(logging.getLogger(name)) for name in names]
    yield
    for state in saved:
        state.restore()


@pytest.fixture
def log_output(restored_logging: None) -> io.StringIO:
    """The app's logging, as configured at startup but at DEBUG, written to a buffer."""
    output = io.StringIO()
    configure_logging(level="DEBUG", json_lines=False, stream=output)
    return output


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
