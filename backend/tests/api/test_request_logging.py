"""Each request gets an id on its log lines and its response, and one summary line."""

import io
import re

import httpx
import pytest
import respx
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from aemet_weather.aemet.client import AemetClient
from aemet_weather.api.dependencies import Resources, get_resources
from aemet_weather.domain.chunks import FreshnessPolicy
from aemet_weather.main import create_app
from aemet_weather.ports import is_outage, is_retryable
from aemet_weather.resilience.circuit_breaker import CircuitBreaker
from aemet_weather.resilience.retry import RetryPolicy
from aemet_weather.service import WeatherService
from tests.api.conftest import NOW, World
from tests.fakes import FailingStore, FakeRateLimiter, InMemoryStore
from tests.mock_aemet import BASE_URL, DATOS_HOST, MockAemet

pytestmark = pytest.mark.anyio

URL = "/api/v1/weather"
QUERY = {"station": "89064", "start": "2026-11-01T00:00:00Z", "end": "2026-11-02T00:00:00Z"}
API_KEY = "the-real-key-must-never-be-logged"


async def test_a_response_carries_a_new_request_id(client: httpx.AsyncClient) -> None:
    response = await client.get("/health/live")

    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Request-ID"])


async def test_the_callers_request_id_is_kept(client: httpx.AsyncClient) -> None:
    response = await client.get("/health/live", headers={"X-Request-ID": "caller-42"})

    assert response.headers["X-Request-ID"] == "caller-42"


@pytest.mark.parametrize("given", ["", "a" * 65, "two words", "forged\nINFO line"])
async def test_an_unsafe_request_id_is_replaced(client: httpx.AsyncClient, given: str) -> None:
    response = await client.get("/health/live", headers={"X-Request-ID": given})

    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Request-ID"])


async def test_each_request_logs_one_summary_line_with_its_id(
    client: httpx.AsyncClient, log_output: io.StringIO
) -> None:
    await client.get(URL, params=QUERY, headers={"X-Request-ID": "req-1"})

    summaries = [line for line in log_output.getvalue().splitlines() if " -> " in line]
    assert len(summaries) == 1
    assert "[req-1] GET /api/v1/weather?station=89064" in summaries[0]
    assert "-> 200 in " in summaries[0]


async def test_lines_logged_while_answering_carry_the_request_id(
    world: World, client: httpx.AsyncClient, log_output: io.StringIO
) -> None:
    await client.get(URL, params=QUERY, headers={"X-Request-ID": "req-1"})

    service_lines = [line for line in log_output.getvalue().splitlines() if "stored" in line]
    assert service_lines
    assert all("[req-1]" in line for line in service_lines)


async def test_a_bug_is_logged_once_with_its_traceback_and_request_id(
    world: World, client: httpx.AsyncClient, log_output: io.StringIO
) -> None:
    world.store = FailingStore(RuntimeError("secret internals"))
    world.rebuild()

    response = await client.get(URL, params=QUERY, headers={"X-Request-ID": "req-1"})

    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "req-1"
    assert "secret" not in response.text
    logged = log_output.getvalue()
    assert logged.count("Traceback") == 1
    assert "[req-1] unexpected error answering GET /api/v1/weather" in logged
    assert "RuntimeError: secret internals" in logged
    assert "-> 500 in " in logged


async def test_the_api_key_and_signed_links_never_reach_the_logs(
    world: World, engine: AsyncEngine, log_output: io.StringIO
) -> None:
    """A whole request through the real AEMET client, logging everything at DEBUG."""
    app = create_app(world.settings)
    with respx.mock(assert_all_called=False) as router:
        aemet = MockAemet(router)
        async with httpx.AsyncClient() as http:
            service = WeatherService(
                source=AemetClient(http, SecretStr(API_KEY), BASE_URL),
                store=InMemoryStore(),
                limiter=FakeRateLimiter(),
                retry=RetryPolicy(is_retryable),
                breaker=CircuitBreaker(is_outage),
                freshness=FreshnessPolicy(),
                clock=lambda: NOW,
            )
            resources = Resources(world.settings, engine, service)
            app.dependency_overrides[get_resources] = lambda: resources
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.get(URL, params=QUERY)

    logged = log_output.getvalue()
    assert response.status_code == 200
    assert aemet.index.called
    assert "AEMET index 89064" in logged
    assert API_KEY not in logged
    assert DATOS_HOST not in logged
