"""How the service's failures are answered over HTTP."""

from datetime import timedelta

import httpx
import pytest
from fastapi import HTTPException

from aemet_weather.aemet.errors import AemetInvalidResponseError, AemetUnavailableError
from aemet_weather.main import create_app
from aemet_weather.ports import StoreUnavailableError
from aemet_weather.service import LoadLimits
from tests.api.conftest import World
from tests.builders import utc
from tests.fakes import FailingStore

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


def assert_problem(response: httpx.Response, status: int, problem_type: str) -> dict[str, object]:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, object] = response.json()
    assert (body["type"], body["status"]) == (problem_type, status)
    return body


async def test_months_still_loading_answer_503_with_progress_and_retry_after(
    world: World, client: httpx.AsyncClient
) -> None:
    world.limits = LoadLimits(calls_per_request=1, retry_after=timedelta(seconds=20))
    world.rebuild()

    response = await client.get(URL, params=OCTOBER_AND_NOVEMBER)

    body = assert_problem(response, 503, "/problems/loading")
    assert response.headers["Retry-After"] == "20"
    assert (body["months_loaded"], body["months_total"]) == (1, 2)
    assert body["title"] == "Data is being loaded from AEMET"


async def test_aemet_down_answers_503_with_retry_after(
    world: World, client: httpx.AsyncClient
) -> None:
    world.source.fails("89064", NOVEMBER_START, AemetUnavailableError("down"))

    response = await client.get(URL, params=NOVEMBER)

    body = assert_problem(response, 503, "/problems/source-unavailable")
    assert body["title"] == "AEMET is unavailable"
    assert int(response.headers["Retry-After"]) >= 1


async def test_an_unusable_aemet_answer_is_502(world: World, client: httpx.AsyncClient) -> None:
    world.source.fails("89064", NOVEMBER_START, AemetInvalidResponseError("not JSON"))

    response = await client.get(URL, params=NOVEMBER)

    body = assert_problem(response, 502, "/problems/source-invalid-answer")
    assert "not JSON" not in str(body)


async def test_an_unavailable_database_answers_503_with_retry_after(
    world: World, client: httpx.AsyncClient
) -> None:
    world.store = FailingStore(StoreUnavailableError("the database is unavailable: OSError"))
    world.rebuild()

    response = await client.get(URL, params=NOVEMBER)

    body = assert_problem(response, 503, "/problems/store-unavailable")
    assert body["title"] == "The database is unavailable"
    assert response.headers["Retry-After"] == "10"
    assert "OSError" not in str(body)


async def test_a_bug_answers_500_without_internals(world: World, client: httpx.AsyncClient) -> None:
    world.store = FailingStore(RuntimeError("secret internals"))
    world.rebuild()

    response = await client.get(URL, params=NOVEMBER)

    body = assert_problem(response, 500, "/problems/internal-error")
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


async def test_an_unknown_path_answers_404_as_problem_details(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/nothing-here")

    body = assert_problem(response, 404, "about:blank")
    assert body["title"] == "Not Found"
    assert body["detail"] == "Nothing is found at /api/v1/nothing-here."


async def test_a_wrong_method_answers_405_as_problem_details_naming_the_allowed_ones(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post("/api/v1/stations")

    body = assert_problem(response, 405, "about:blank")
    assert body["title"] == "Method Not Allowed"
    assert body["detail"] == "POST is not allowed on /api/v1/stations; see the Allow header."
    assert response.headers["Allow"] == "GET"


async def refuse_with_conflict() -> None:
    raise HTTPException(status_code=409, detail="Already being changed elsewhere.")


async def test_other_framework_errors_keep_their_own_detail(world: World) -> None:
    app = create_app(world.settings)
    app.add_api_route("/conflict", refuse_with_conflict)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/conflict")

    body = assert_problem(response, 409, "about:blank")
    assert body["detail"] == "Already being changed elsewhere."
