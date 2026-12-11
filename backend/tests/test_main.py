import logging

import pytest
from fastapi import FastAPI, Request
from opentelemetry.sdk.trace import TracerProvider
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from aemet_weather import __version__
from aemet_weather.api.dependencies import Resources, get_resources
from aemet_weather.logs import JsonLinesFormatter
from aemet_weather.main import app_from_environment, create_app
from aemet_weather.service import WeatherService
from aemet_weather.settings import Settings

pytestmark = pytest.mark.anyio


def settings() -> Settings:
    # Nothing listens there: startup must not need the database.
    return Settings(
        aemet_api_key=SecretStr("test-key"),
        database_url=SecretStr("postgresql+asyncpg://u:pw@localhost:9/nothing"),
        _env_file=None,
    )


async def test_startup_creates_the_shared_resources_and_shutdown_closes_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    disposed: list[AsyncEngine] = []
    original_dispose = AsyncEngine.dispose

    async def dispose(engine: AsyncEngine, close: bool = True) -> None:
        disposed.append(engine)
        await original_dispose(engine, close)

    monkeypatch.setattr(AsyncEngine, "dispose", dispose)
    app = create_app(settings())

    async with app.router.lifespan_context(app):
        resources = app.state.resources
        assert isinstance(resources, Resources)
        assert isinstance(resources.service, WeatherService)
        assert resources.engine.url.database == "nothing"
        assert disposed == []

    assert disposed == [resources.engine]


def test_the_app_says_what_it_is() -> None:
    app = create_app(settings())

    assert (app.title, app.version) == ("AEMET Antarctic weather", __version__)


@pytest.mark.usefixtures("restored_logging")
def test_tracing_is_off_unless_the_environment_turns_it_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AEMET_API_KEY", "test-key")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:pw@localhost:9/nothing")

    untraced = app_from_environment()
    monkeypatch.setenv("OTEL_ENABLED", "true")
    traced = app_from_environment()

    assert untraced.state.tracing is None
    assert isinstance(traced.state.tracing, TracerProvider)
    traced.state.tracing.shutdown()


@pytest.mark.usefixtures("restored_logging")
def test_the_app_can_be_configured_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AEMET_API_KEY", "test-key")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:pw@localhost:9/nothing")
    monkeypatch.setenv("LOG_FORMAT", "json")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")

    app = app_from_environment()

    assert isinstance(app, FastAPI)
    assert app.state.settings.aemet_api_key.get_secret_value() == "test-key"
    root = logging.getLogger()
    assert root.level == logging.WARNING
    assert isinstance(root.handlers[0].formatter, JsonLinesFormatter)


def request_to(app: FastAPI) -> Request:
    return Request({"type": "http", "app": app})


async def test_handlers_get_the_resources_of_a_started_app() -> None:
    app = create_app(settings())

    async with app.router.lifespan_context(app):
        resources = get_resources(request_to(app))

    assert resources is app.state.resources


def test_an_app_that_was_not_started_has_no_resources_to_give() -> None:
    app = create_app(settings())

    with pytest.raises(TypeError, match="without its resources"):
        get_resources(request_to(app))
