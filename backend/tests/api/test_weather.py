"""GET /api/v1/weather, over HTTP, with the service running on fakes."""

from datetime import timedelta
from typing import Any

import httpx
import pytest

from aemet_weather.aemet.errors import AemetUnavailableError
from aemet_weather.api.query import InvalidQueryError, weather_query
from aemet_weather.domain.chunks import Chunk
from aemet_weather.domain.models import Aggregation, Observation
from tests.api.conftest import NOW, World
from tests.builders import utc

pytestmark = pytest.mark.anyio

URL = "/api/v1/weather"
# 25 October 2026: Madrid's clocks go back at 03:00 CEST, so 02:00-03:00 happens twice.
DST_DAY = {"start": "2026-10-25T00:00:00", "end": "2026-10-26T00:00:00"}


def reading(hour: int, minute: int, temperature: float) -> Observation:
    """A reading on the DST day, given in UTC."""
    return Observation("89064", utc(2026, 10, 25, hour, minute), temperature, 990.0, None)


async def get(client: httpx.AsyncClient, **params: Any) -> httpx.Response:
    return await client.get(URL, params={"station": "89064", **DST_DAY, **params})


# --- Answers -----------------------------------------------------------------------------------


async def test_the_answer_echoes_the_query_in_madrid_time(client: httpx.AsyncClient) -> None:
    response = await get(client, aggregation="hourly", fields=["temperature"])

    assert response.status_code == 200
    body = response.json()
    assert {key: body[key] for key in ("aggregation", "timezone", "start", "end", "fields")} == {
        "aggregation": "hourly",
        "timezone": "Europe/Madrid",
        "start": "2026-10-25T00:00:00+02:00",
        "end": "2026-10-26T00:00:00+01:00",
        "fields": ["temperature"],
    }


async def test_hourly_buckets_on_the_dst_day_keep_both_two_oclock_hours_apart(
    client: httpx.AsyncClient, world: World
) -> None:
    # 00:00 and 01:00 UTC are both 02:xx in Madrid: first in summer time, then in winter time.
    await world.store_readings("89064", [reading(0, 0, -1.0), reading(1, 0, -3.0)])

    response = await get(client, aggregation="hourly", fields=["temperature"])

    data = response.json()["results"][0]["data"]
    assert len(data) == 25  # the day has 25 hours
    assert data[2:4] == [
        {"datetime": "2026-10-25T02:00:00+02:00", "temperature": -1.0},
        {"datetime": "2026-10-25T02:00:00+01:00", "temperature": -3.0},
    ]


async def test_raw_readings_show_only_the_requested_fields_and_missing_values_as_null(
    client: httpx.AsyncClient, world: World
) -> None:
    await world.store_readings("89064", [reading(10, 0, -1.5), reading(10, 10, -1.6)])

    response = await get(client, fields=["wind_speed", "temperature"])

    result = response.json()["results"][0]
    assert result["station_id"] == "89064"
    assert result["station"] == "JCI Est"  # the name AEMET gave, as the brief maps it
    assert result["data"][0] == {
        "datetime": "2026-10-25T11:00:00+01:00",
        "wind_speed": None,
        "temperature": -1.5,
    }


async def test_all_fields_are_returned_when_none_are_asked_for(client: httpx.AsyncClient) -> None:
    response = await get(client)

    assert response.json()["fields"] == ["temperature", "pressure", "wind_speed"]


async def test_stations_come_back_in_request_order_without_duplicates(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get(URL, params={**DST_DAY, "station": ["89070", "89064", "89070"]})

    results = response.json()["results"]
    assert [r["station_id"] for r in results] == ["89070", "89064"]
    assert results[0]["data"] == []


async def test_stale_data_is_flagged_in_a_header(client: httpx.AsyncClient, world: World) -> None:
    december = Observation("89064", utc(2026, 12, 1), -1.0, 990.0, 5.0)
    chunk = Chunk("89064", utc(2026, 12, 1), 1, NOW - timedelta(hours=7))
    await world.store.save_month(chunk, [december])
    world.source.fails("89064", utc(2026, 12, 1), AemetUnavailableError("down"))

    fresh = await get(client)
    stale = await client.get(
        URL,
        params={"station": "89064", "start": "2026-12-01T00:00:00Z", "end": "2026-12-11T00:00:00Z"},
    )

    assert "x-data-stale" not in fresh.headers
    assert stale.headers["x-data-stale"] == "true"


# --- Invalid queries ---------------------------------------------------------------------------


async def problems(response: httpx.Response) -> dict[str, str]:
    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert (body["type"], body["status"]) == ("/problems/invalid-query", 422)
    return {error["param"]: error["message"] for error in body["errors"]}


@pytest.mark.parametrize(
    "start",
    ["2026-10-25", "2026-02-30T00:00:00", "1761350400", "2026-10-25T00:00", "yesterday"],
)
async def test_a_start_that_does_not_follow_the_format_is_refused(
    client: httpx.AsyncClient, start: str
) -> None:
    found = await problems(await get(client, start=start))

    assert "YYYY-MM-DDTHH:MM:SS" in found["start"]


async def test_every_problem_is_reported_at_once(client: httpx.AsyncClient) -> None:
    response = await client.get(
        URL, params={"start": "soon", "end": "later", "station": ["89064", "99999"]}
    )

    found = await problems(response)

    assert set(found) == {"start", "end", "station"}
    assert "99999" in found["station"]


async def test_a_start_after_the_end_is_refused(client: httpx.AsyncClient) -> None:
    found = await problems(
        await get(client, start="2026-10-26T00:00:00", end="2026-10-25T00:00:00")
    )

    assert "after start" in found["end"]


@pytest.mark.parametrize(
    ("aggregation", "end", "allowed"),
    [("none", "2026-11-26T00:00:01", 31), ("daily", "2036-10-26T00:00:00", 3653)],
)
async def test_a_range_too_long_for_its_aggregation_is_refused(
    client: httpx.AsyncClient, aggregation: str, end: str, allowed: int
) -> None:
    found = await problems(await get(client, aggregation=aggregation, end=end))

    assert f"{allowed} days" in found["end"]


async def test_the_longest_raw_range_is_answered(client: httpx.AsyncClient) -> None:
    response = await get(client, start="2015-01-01T00:00:00", end="2015-02-01T00:00:00")

    assert response.status_code == 200


@pytest.mark.parametrize(
    ("aggregation", "start", "end"),
    [
        (Aggregation.NONE, "2015-01-01T00:00:00", "2015-02-01T00:00:00"),
        (Aggregation.DAILY, "2015-01-01T00:00:00", "2025-01-01T00:00:00"),
    ],
)
def test_the_longest_allowed_ranges_make_a_query(
    world: World, aggregation: Aggregation, start: str, end: str
) -> None:
    query = weather_query(
        start=start,
        end=end,
        station_ids=["89064"],
        aggregation=aggregation,
        fields=[],
        settings=world.settings,
    )

    assert query.period.end - query.period.start in {timedelta(days=31), timedelta(days=3653)}


@pytest.mark.parametrize(
    ("start", "end", "accepted"),
    [
        pytest.param("2025-10-01T00:00:00", "2025-11-01T00:00:00", True, id="October"),
        pytest.param("2025-10-01T00:00:00", "2025-11-01T00:00:01", False, id="October + 1 s"),
        pytest.param("2025-03-02T00:00:00", "2025-04-02T00:00:00", True, id="31 days over March"),
        pytest.param(
            "2025-03-02T00:00:00", "2025-04-02T00:00:01", False, id="31 days over March + 1 s"
        ),
    ],
)
def test_range_limits_count_madrid_calendar_days_whatever_the_clock_changes(
    world: World, start: str, end: str, accepted: bool
) -> None:
    # Madrid's October lasts 31 days and an hour, its March 31 days less an hour.
    assert makes_a_query(world, start, end, Aggregation.NONE) is accepted


def makes_a_query(world: World, start: str, end: str, aggregation: Aggregation) -> bool:
    try:
        weather_query(
            start=start,
            end=end,
            station_ids=["89064"],
            aggregation=aggregation,
            fields=[],
            settings=world.settings,
        )
    except InvalidQueryError:
        return False
    return True


@pytest.mark.parametrize(
    ("params", "param"),
    [
        pytest.param({"station": []}, "station", id="no station"),
        pytest.param({"aggregation": "weekly"}, "aggregation", id="unknown aggregation"),
        pytest.param({"fields": ["humidity"]}, "fields", id="unknown field"),
        pytest.param({"start": None}, "start", id="no start"),
    ],
)
async def test_missing_or_unknown_values_are_refused(
    client: httpx.AsyncClient, params: dict[str, Any], param: str
) -> None:
    query = {"station": "89064", **DST_DAY, **params}
    query = {key: value for key, value in query.items() if value is not None}

    found = await problems(await client.get(URL, params=query))

    assert param in found


async def test_the_api_documentation_describes_the_weather_endpoint(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/openapi.json")

    operation = response.json()["paths"][URL]["get"]
    params = {param["name"] for param in operation["parameters"]}
    assert params == {"start", "end", "station", "aggregation", "fields"}
    assert "application/problem+json" in operation["responses"]["422"]["content"]


@pytest.mark.parametrize(("status", "model"), [("422", "InvalidQueryOut"), ("502", "ProblemOut")])
async def test_the_api_documentation_gives_each_error_its_problem_details_schema(
    client: httpx.AsyncClient, status: str, model: str
) -> None:
    response = await client.get("/openapi.json")

    operation = response.json()["paths"][URL]["get"]
    content = operation["responses"][status]["content"]
    assert content["application/problem+json"]["schema"] == {
        "$ref": f"#/components/schemas/{model}"
    }


async def test_the_api_documentation_says_a_503_may_or_may_not_report_loading_progress(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/openapi.json")

    operation = response.json()["paths"][URL]["get"]
    content = operation["responses"]["503"]["content"]
    assert content["application/problem+json"]["schema"] == {
        "anyOf": [
            {"$ref": "#/components/schemas/LoadingOut"},
            {"$ref": "#/components/schemas/ProblemOut"},
        ]
    }


def allowed_values(schema: dict[str, Any]) -> set[str]:
    """The values a JSON schema allows: one (`const`) or several (`enum`)."""
    if "const" in schema:
        return {schema["const"]}
    return set(schema["enum"])


@pytest.mark.parametrize(
    ("model", "types"),
    [
        ("InvalidQueryOut", {"/problems/invalid-query"}),
        ("LoadingOut", {"/problems/loading"}),
        (
            "ProblemOut",
            {
                "/problems/source-unavailable",
                "/problems/source-invalid-answer",
                "/problems/store-unavailable",
                "/problems/internal-error",
                "about:blank",
            },
        ),
    ],
)
async def test_the_api_documentation_lists_the_problem_types_of_each_error_model(
    client: httpx.AsyncClient, model: str, types: set[str]
) -> None:
    response = await client.get("/openapi.json")

    schema = response.json()["components"]["schemas"][model]
    assert "type" in schema["required"]
    assert allowed_values(schema["properties"]["type"]) == types
