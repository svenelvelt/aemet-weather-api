"""The Alembic migrations, on a real Postgres."""

import logging

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, inspect
from sqlalchemy.ext.asyncio import create_async_engine

from aemet_weather.storage.tables import metadata
from tests.conftest import alembic_config

pytestmark = pytest.mark.integration


def schema_differences(connection: Connection) -> list[object]:
    return list(compare_metadata(MigrationContext.configure(connection), metadata))


def table_names(connection: Connection) -> set[str]:
    return set(inspect(connection).get_table_names())


@pytest.mark.anyio
async def test_the_migrated_schema_matches_the_table_definitions(database_url: str) -> None:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            assert await connection.run_sync(table_names) >= {
                "observations",
                "chunks",
                "upstream_calls",
            }
            assert await connection.run_sync(schema_differences) == []
    finally:
        await engine.dispose()


def test_the_migrations_can_be_undone_and_applied_again(database_url: str) -> None:
    config = alembic_config(database_url)

    command.downgrade(config, "base")
    command.upgrade(config, "head")


def test_running_migrations_leaves_logging_alone(database_url: str) -> None:
    root = logging.getLogger()
    before = (root.level, list(root.handlers))

    command.upgrade(alembic_config(database_url), "head")

    assert (root.level, list(root.handlers)) == before
