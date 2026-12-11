"""How the service's failures are answered over HTTP."""

from collections.abc import Sequence
from datetime import datetime, timedelta

import httpx
import pytest

from aemet_weather.aemet.errors import AemetInvalidResponseError, AemetUnavailableError
from aemet_weather.domain.chunks import Chunk
from aemet_weather.domain.models import Observation
from aemet_weather.domain.ranges import TimeRange
from aemet_weather.ports import StoreUnavailableError
from aemet_weather.service import LoadLimits
from tests.api.conftest import World
from tests.builders import utc

pytestmark = pytest.mark.anyio

URL = "/api/v1/weather"
# In UTC, so each query covers exactly the (UTC) months the service loads one by one.
NOVEMBER = {"station": "89064", "start": "2026-11-01T00:00:00Z", "end": "2026-12-01T00:00:00Z"}
NOVEMBER_START = utc(2026, 11, 1)
OCTOBER_AND_NOVEMBER = {
    "station": "89064",
    "aggregation": "daily",
    "start": "2026-10-01T00:00:00Z",
    "end": "2026-12-01T00:00:00Z",
}


class FailingStore:
    """An ObservationStore whose every call raises `error`."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    async def chunks(self, station_id: str, period: TimeRange) -> dict[datetime, Chunk]:
        raise self.error

    async def save_month(self, chunk: Chunk, observations: Sequence[Observation]) -> None:
        raise self.error

    async def observations(self, station_id: str, period: TimeRange) -> list[Observation]:
        raise self.error


def assert_problem(response: httpx.Response, status: int) -> dict[str, object]:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, object] = response.json()
    assert body["status"] == status
    assert body["type"] == "about:blank"
    return body


async def test_months_still_loading_answer_503_with_progress_and_retry_after(
    world: World, client: httpx.AsyncClient
) -> None:
    world.limits = LoadLimits(calls_per_request=1, retry_after=timedelta(seconds=20))
    world.rebuild()

    response = await client.get(URL, params=OCTOBER_AND_NOVEMBER)

    body = assert_problem(response, 503)
    assert response.headers["Retry-After"] == "20"
    assert (body["months_loaded"], body["months_total"]) == (1, 2)
    assert body["title"] == "Data is being loaded from AEMET"


async def test_aemet_down_answers_503_with_retry_after(
    world: World, client: httpx.AsyncClient
) -> None:
    world.source.fails("89064", NOVEMBER_START, AemetUnavailableError("down"))

    response = await client.get(URL, params=NOVEMBER)

    body = assert_problem(response, 503)
    assert body["title"] == "AEMET is unavailable"
    assert int(response.headers["Retry-After"]) >= 1


async def test_an_unusable_aemet_answer_is_502(world: World, client: httpx.AsyncClient) -> None:
    world.source.fails("89064", NOVEMBER_START, AemetInvalidResponseError("not JSON"))

    response = await client.get(URL, params=NOVEMBER)

    body = assert_problem(response, 502)
    assert "not JSON" not in str(body)


async def test_an_unavailable_database_answers_503_with_retry_after(
    world: World, client: httpx.AsyncClient
) -> None:
    world.store = FailingStore(StoreUnavailableError("the database is unavailable: OSError"))
    world.rebuild()

    response = await client.get(URL, params=NOVEMBER)

    body = assert_problem(response, 503)
    assert body["title"] == "The database is unavailable"
    assert response.headers["Retry-After"] == "10"
    assert "OSError" not in str(body)


async def test_a_bug_answers_500_without_internals(world: World, client: httpx.AsyncClient) -> None:
    world.store = FailingStore(RuntimeError("secret internals"))
    world.rebuild()

    response = await client.get(URL, params=NOVEMBER)

    body = assert_problem(response, 500)
    assert "secret" not in response.text
    assert body["title"] == "Internal server error"


@pytest.mark.parametrize(
    ("wait", "header"),
    [
        (timedelta(seconds=20), "20"),
        (timedelta(seconds=7.1), "8"),
        (timedelta(seconds=0.2), "1"),
        (timedelta(0), "1"),
    ],
)
async def test_retry_after_rounds_up_to_whole_seconds(
    world: World, client: httpx.AsyncClient, wait: timedelta, header: str
) -> None:
    world.limits = LoadLimits(calls_per_request=1, retry_after=wait)
    world.rebuild()

    response = await client.get(URL, params=OCTOBER_AND_NOVEMBER)

    assert response.headers["Retry-After"] == header
