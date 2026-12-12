"""The station catalogue and the health checks."""

import httpx
import pytest

from aemet_weather.api.dependencies import Resources, get_resources
from aemet_weather.main import create_app
from tests.api.conftest import World
from tests.conftest import empty_database

pytestmark = pytest.mark.anyio


async def test_the_stations_are_the_configured_catalogue(
    world: World, client: httpx.AsyncClient
) -> None:
    response = await client.get("/api/v1/stations")

    assert response.status_code == 200
    assert response.json() == [
        {"id": "89064", "name": "Juan Carlos I"},
        {"id": "89070", "name": "Gabriel de Castilla"},
    ]
    assert world.source.calls == []


async def test_the_app_is_live_even_without_its_database(client: httpx.AsyncClient) -> None:
    response = await client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_the_app_is_not_ready_without_its_database(client: httpx.AsyncClient) -> None:
    response = await client.get("/health/ready")

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == "/problems/store-unavailable"
    assert "Retry-After" in response.headers


@pytest.mark.integration
async def test_the_app_is_ready_when_its_database_answers(world: World, database_url: str) -> None:
    app = create_app(world.settings)

    async with empty_database(database_url) as engine:
        resources = Resources(world.settings, engine, world.service)
        app.dependency_overrides[get_resources] = lambda: resources
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
    assert world.source.calls == []
