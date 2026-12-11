import logging
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
import respx
from pydantic import SecretStr

from aemet_weather.aemet.client import AemetClient
from aemet_weather.aemet.errors import (
    AemetAuthError,
    AemetBadRequestError,
    AemetDataExpiredError,
    AemetError,
    AemetInvalidResponseError,
    AemetRateLimitedError,
    AemetUnavailableError,
)
from aemet_weather.domain.ranges import TimeRange
from aemet_weather.ports import InvalidSourceResponseError, SourceError, is_outage, is_retryable
from tests.builders import aemet_fixture, utc

pytestmark = pytest.mark.anyio

BASE_URL = "https://opendata.aemet.example/opendata"
API_KEY = "test-key-that-must-never-leak"
# The recorded day: AEMET was asked for 2025-01-15T00:00:00 to 2025-01-16T00:00:00 (inclusive).
DAY = TimeRange(utc(2025, 1, 15), utc(2025, 1, 16))
INDEX_URL = (
    f"{BASE_URL}/api/antartida/datos/fechaini/2025-01-15T00:00:00UTC"
    "/fechafin/2025-01-15T23:59:59UTC/estacion/89064"
)
DATOS_URL = "https://opendata.aemet.es/opendata/sh/test-datos"  # placeholder in the fixture


def envelope(estado: int, descripcion: str = "") -> dict[str, object]:
    return {"descripcion": descripcion, "estado": estado}


@pytest.fixture
def aemet() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as router:
        yield router


@pytest.fixture
async def client() -> AsyncIterator[AemetClient]:
    async with httpx.AsyncClient() as http:
        yield AemetClient(http, SecretStr(API_KEY), BASE_URL)


# --- The two steps ---------------------------------------------------------------------------


async def test_fetch_follows_the_datos_link_and_returns_observations(
    aemet: respx.MockRouter, client: AemetClient
) -> None:
    aemet.get(INDEX_URL).respond(200, content=aemet_fixture("index_success.json"))
    aemet.get(DATOS_URL).respond(200, content=aemet_fixture("datos_89064_2025-01-15.json"))

    result = await client.fetch("89064", DAY)

    assert result.station_name == "JCI Estacion meteorologica"
    # AEMET returned 145 records including 2025-01-16T00:00; the half-open period excludes it.
    assert len(result.observations) == 144
    assert result.observations[-1].observed_at == utc(2025, 1, 15, 23, 50)


async def test_the_key_goes_in_a_header_on_step_one_only(
    aemet: respx.MockRouter, client: AemetClient
) -> None:
    index = aemet.get(INDEX_URL).respond(200, content=aemet_fixture("index_success.json"))
    datos = aemet.get(DATOS_URL).respond(200, content=aemet_fixture("datos_89064_2025-01-15.json"))

    await client.fetch("89064", DAY)

    assert index.calls.last.request.headers["api_key"] == API_KEY
    assert "api_key" not in datos.calls.last.request.headers
    for route in (index, datos):
        assert API_KEY not in str(route.calls.last.request.url)


async def test_no_data_is_an_empty_result_without_a_second_call(
    aemet: respx.MockRouter, client: AemetClient
) -> None:
    aemet.get(INDEX_URL).respond(200, content=aemet_fixture("index_no_data.json"))
    datos = aemet.get(DATOS_URL)

    result = await client.fetch("89064", DAY)

    assert result.observations == []
    assert result.station_name is None
    assert not datos.called


@pytest.mark.parametrize(
    "period",
    [
        pytest.param(TimeRange(utc(2025, 1, 1), utc(2025, 2, 1)), id="31-day January"),
        pytest.param(TimeRange(utc(2025, 2, 1), utc(2025, 3, 1)), id="28-day February"),
    ],
)
async def test_a_calendar_month_is_fetched(
    aemet: respx.MockRouter, client: AemetClient, period: TimeRange
) -> None:
    index = aemet.get(url__startswith=f"{BASE_URL}/api/antartida/").respond(
        200, content=aemet_fixture("index_no_data.json")
    )

    await client.fetch("89064", period)

    assert index.called


async def test_a_period_longer_than_aemet_allows_is_refused_without_a_call(
    aemet: respx.MockRouter, client: AemetClient
) -> None:
    # AEMET refuses more than one month with estado 400, and the refusal still uses quota.
    index = aemet.get(url__startswith=f"{BASE_URL}/api/antartida/")

    with pytest.raises(ValueError, match="at most 31 days"):
        await client.fetch("89064", TimeRange(utc(2025, 1, 1), utc(2025, 2, 1, 0, 10)))

    assert not index.called


# --- estado in the body decides, not the HTTP status ------------------------------------------


@pytest.mark.parametrize(
    ("estado", "error"),
    [
        (401, AemetAuthError),
        (403, AemetAuthError),
        (429, AemetRateLimitedError),
        (400, AemetBadRequestError),
        (500, AemetUnavailableError),
        (418, AemetInvalidResponseError),
    ],
)
async def test_step_one_estado_maps_to_a_typed_error(
    aemet: respx.MockRouter, client: AemetClient, estado: int, error: type[AemetError]
) -> None:
    aemet.get(INDEX_URL).respond(200, json=envelope(estado))

    with pytest.raises(error):
        await client.fetch("89064", DAY)


async def test_success_without_a_datos_link_is_invalid(
    aemet: respx.MockRouter, client: AemetClient
) -> None:
    aemet.get(INDEX_URL).respond(200, json=envelope(200, "exito"))

    with pytest.raises(AemetInvalidResponseError):
        await client.fetch("89064", DAY)


@pytest.mark.parametrize(
    "body",
    [pytest.param([], id="a list"), pytest.param({"descripcion": "exito"}, id="no estado")],
)
async def test_step_one_without_a_status_envelope_is_invalid(
    aemet: respx.MockRouter, client: AemetClient, body: object
) -> None:
    aemet.get(INDEX_URL).respond(200, json=body)

    with pytest.raises(AemetInvalidResponseError):
        await client.fetch("89064", DAY)


async def test_an_expired_datos_link_is_a_retryable_error(
    aemet: respx.MockRouter, client: AemetClient
) -> None:
    aemet.get(INDEX_URL).respond(200, content=aemet_fixture("index_success.json"))
    aemet.get(DATOS_URL).respond(200, json=envelope(404, "datos expirados"))

    with pytest.raises(AemetDataExpiredError):
        await client.fetch("89064", DAY)


async def test_a_rate_limit_on_step_two_is_a_rate_limit_error(
    aemet: respx.MockRouter, client: AemetClient
) -> None:
    aemet.get(INDEX_URL).respond(200, content=aemet_fixture("index_success.json"))
    aemet.get(DATOS_URL).respond(200, json=envelope(429, "Too Many Requests"))

    with pytest.raises(AemetRateLimitedError):
        await client.fetch("89064", DAY)


@pytest.mark.parametrize(
    ("http_status", "error"),
    [(503, AemetUnavailableError), (429, AemetRateLimitedError)],
)
async def test_an_http_error_without_a_json_body_maps_by_status(
    aemet: respx.MockRouter, client: AemetClient, http_status: int, error: type[AemetError]
) -> None:
    aemet.get(INDEX_URL).respond(http_status, text="<html>busy</html>")

    with pytest.raises(error):
        await client.fetch("89064", DAY)


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectTimeout("connect timed out"),
        httpx.ReadTimeout("read timed out"),
        httpx.ConnectError("connection refused"),
    ],
)
@pytest.mark.parametrize("step", ["index", "datos"])
async def test_network_failures_on_either_step_are_unavailable(
    aemet: respx.MockRouter, client: AemetClient, failure: httpx.TransportError, step: str
) -> None:
    index = aemet.get(INDEX_URL).respond(200, content=aemet_fixture("index_success.json"))
    datos = aemet.get(DATOS_URL).respond(200, content=aemet_fixture("datos_89064_2025-01-15.json"))
    (index if step == "index" else datos).side_effect = failure

    with pytest.raises(AemetUnavailableError):
        await client.fetch("89064", DAY)


# --- Which errors are worth retrying ----------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "retryable", "outage"),
    [
        (AemetUnavailableError, True, True),
        (AemetRateLimitedError, False, True),
        (AemetDataExpiredError, True, False),
        (AemetAuthError, False, True),
        (AemetBadRequestError, False, False),
        (AemetInvalidResponseError, False, False),
    ],
)
def test_each_error_says_whether_a_retry_can_help_and_whether_it_is_an_outage(
    error: type[AemetError], retryable: bool, outage: bool
) -> None:
    assert issubclass(error, SourceError)
    assert (error.retryable, error.outage) == (retryable, outage)


def test_an_unparseable_answer_is_the_generic_invalid_response() -> None:
    assert issubclass(AemetInvalidResponseError, InvalidSourceResponseError)


# --- Remaining quota ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "index_fixture", ["index_success.json", "index_no_data.json"], ids=["data", "no data"]
)
async def test_remaining_calls_come_from_the_step_one_header(
    aemet: respx.MockRouter, client: AemetClient, index_fixture: str
) -> None:
    aemet.get(INDEX_URL).respond(
        200,
        content=aemet_fixture(index_fixture),
        headers={"Remaining-request-endpoint": "18"},
    )
    aemet.get(DATOS_URL).respond(
        200,
        content=aemet_fixture("datos_89064_2025-01-15.json"),
        headers={"Remaining-request-endpoint": "99"},
    )

    result = await client.fetch("89064", DAY)

    assert result.remaining_calls == 18


async def test_a_missing_quota_header_gives_no_count(
    aemet: respx.MockRouter, client: AemetClient
) -> None:
    aemet.get(INDEX_URL).respond(200, content=aemet_fixture("index_no_data.json"))

    assert (await client.fetch("89064", DAY)).remaining_calls is None


@pytest.mark.parametrize("value", ["", "many", "1.5", "-1"])
async def test_an_unreadable_quota_header_gives_no_count_and_a_warning(
    aemet: respx.MockRouter, client: AemetClient, caplog: pytest.LogCaptureFixture, value: str
) -> None:
    aemet.get(INDEX_URL).respond(
        200,
        content=aemet_fixture("index_no_data.json"),
        headers={"Remaining-request-endpoint": value},
    )

    result = await client.fetch("89064", DAY)

    assert result.remaining_calls is None
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [f"AEMET sent an unreadable Remaining-request-endpoint header: {value!r}"]


# --- Logging ------------------------------------------------------------------------------


async def test_each_call_is_logged_with_estado_and_quota_but_never_the_key(
    aemet: respx.MockRouter, client: AemetClient, caplog: pytest.LogCaptureFixture
) -> None:
    signed_link = f"{DATOS_URL}?Expires=1&Signature=secret-signature"
    aemet.get(INDEX_URL).respond(
        200,
        json={**envelope(200, "exito"), "datos": signed_link},
        headers={"Remaining-request-endpoint": "18"},
    )
    aemet.get(signed_link).respond(200, content=aemet_fixture("datos_89064_2025-01-15.json"))
    caplog.set_level(logging.DEBUG)

    await client.fetch("89064", DAY)

    ours = [r.getMessage() for r in caplog.records if r.name == "aemet_weather.aemet.client"]
    assert ours[0].startswith("AEMET index 89064")
    assert "estado=200" in ours[0]
    assert "remaining=18" in ours[0]
    assert not any("secret-signature" in message for message in ours)
    # httpx itself logs request URLs (the app's logging setup quiets it); the key is in
    # a header, so it appears in no log line at all.
    assert API_KEY not in caplog.text


async def test_an_auth_failure_is_logged_as_critical_without_the_key(
    aemet: respx.MockRouter, client: AemetClient, caplog: pytest.LogCaptureFixture
) -> None:
    aemet.get(INDEX_URL).respond(200, json=envelope(401, "API key invalido"))

    with pytest.raises(AemetAuthError):
        await client.fetch("89064", DAY)

    assert any(r.levelno == logging.CRITICAL for r in caplog.records)
    assert API_KEY not in caplog.text


@pytest.mark.parametrize(
    ("error", "retryable", "outage"),
    [
        (AemetUnavailableError("down"), True, True),
        (AemetDataExpiredError("expired"), True, False),
        (AemetRateLimitedError("quota"), False, True),
        (AemetInvalidResponseError("garbage"), False, False),
        (RuntimeError("a bug"), False, False),
    ],
)
def test_the_retry_and_circuit_rules_read_the_error_flags(
    error: Exception, retryable: bool, outage: bool
) -> None:
    assert (is_retryable(error), is_outage(error)) == (retryable, outage)
