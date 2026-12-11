"""One attempt at fetching a station's observations from AEMET OpenData.

AEMET answers in two steps: the endpoint returns a short-lived `datos` link, and
that link returns the records. Errors arrive as HTTP 200 with the real status in
the body's `estado`, so `estado` decides, not the HTTP status.

The client never retries: every call must take a slot from the shared rate
limiter, so retrying is left to the caller's retry policy, guided by each
error's `retryable` flag.
"""

import logging
import time
from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Final
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

from aemet_weather.aemet.errors import (
    AemetAuthError,
    AemetBadRequestError,
    AemetDataExpiredError,
    AemetError,
    AemetInvalidResponseError,
    AemetRateLimitedError,
    AemetUnavailableError,
)
from aemet_weather.aemet.records import parse_records, read_json
from aemet_weather.domain.models import Observation
from aemet_weather.domain.ranges import TimeRange
from aemet_weather.ports import FetchResult

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL: Final = "https://opendata.aemet.es/opendata"
# AEMET takes the key in this header (never in the URL, which logs and traces record).
API_KEY_HEADER: Final = "api_key"
_ONE_SECOND: Final = timedelta(seconds=1)
# AEMET refuses ranges over one month (estado 400) and still counts the call.
_LONGEST_PERIOD: Final = timedelta(days=31)
# Calls AEMET still allows on this endpoint in the current minute.
_QUOTA_HEADER: Final = "Remaining-request-endpoint"


class _Envelope(BaseModel):
    """The envelope AEMET wraps every step-one answer and every error in.

    Names mirror AEMET's JSON:

    - `estado`: the real status, as an HTTP code (200 success, 404 no data or an
      expired link, 401 bad key, 429 quota used up)
    - `descripcion`: a short message in Spanish, e.g. "datos expirados"
    - `datos`: on success, the short-lived link to download the records from
    """

    model_config = ConfigDict(extra="ignore")

    estado: int
    descripcion: str = ""
    datos: str | None = None


class AemetClient:
    """Fetches 10-minute observations of AEMET's Antarctic stations."""

    def __init__(
        self, http: httpx.AsyncClient, api_key: SecretStr, base_url: str = DEFAULT_BASE_URL
    ) -> None:
        self._http = http
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")

    async def fetch(self, station_id: str, period: TimeRange) -> FetchResult:
        """Return the station's observations within `period` (half-open, UTC).

        A period without data gives an empty result, not an error. A period over
        31 days is a bug in the caller, refused before spending quota.
        """
        if period.end - period.start > _LONGEST_PERIOD:
            raise ValueError(
                "AEMET serves at most 31 days per call, "
                f"got {period.start.isoformat()} to {period.end.isoformat()}"
            )

        index, remaining_calls = await self._index(station_id, period)
        if index.estado == HTTPStatus.NOT_FOUND:
            return FetchResult(None, [], remaining_calls)
        if index.datos is None:
            raise AemetInvalidResponseError(f"AEMET gave no datos link for station {station_id}")

        station_name, observations = await self._download(index.datos, station_id)
        # AEMET's range includes both ends; keep ours half-open even if it sends more.
        in_period = period.select(observations)
        return FetchResult(station_name, in_period, remaining_calls)

    async def _index(self, station_id: str, period: TimeRange) -> tuple[_Envelope, int | None]:
        """Step one: ask for the records, get a `datos` link (or 404: no data)."""
        url = self._index_url(station_id, period)
        headers = {API_KEY_HEADER: self._api_key.get_secret_value()}
        started = time.perf_counter()
        response = await self._get(url, headers=headers)

        envelope = _parse_envelope(read_json(response.content))
        remaining_calls = _remaining_calls(response.headers.get(_QUOTA_HEADER))
        remaining = "?" if remaining_calls is None else str(remaining_calls)
        logger.info(
            "AEMET index %s %s..%s: estado=%s remaining=%s in %.0f ms",
            station_id,
            period.start.isoformat(),
            period.end.isoformat(),
            envelope.estado,
            remaining,
            _elapsed_ms(started),
        )

        if envelope.estado not in {HTTPStatus.OK, HTTPStatus.NOT_FOUND}:
            raise _error_for(envelope, station_id)
        return envelope, remaining_calls

    def _index_url(self, station_id: str, period: TimeRange) -> str:
        # AEMET includes both ends, so stop one second before our exclusive end.
        first = _aemet_time(period.start)
        last = _aemet_time(period.end - _ONE_SECOND)
        station = quote(station_id, safe="")
        path = f"/api/antartida/datos/fechaini/{first}/fechafin/{last}/estacion/{station}"
        return self._base_url + path

    async def _download(
        self, datos_url: str, station_id: str
    ) -> tuple[str | None, list[Observation]]:
        """Step two: fetch the records from the signed link (no key needed)."""
        started = time.perf_counter()
        response = await self._get(datos_url)
        raw = read_json(response.content)
        if isinstance(raw, dict):  # an error envelope instead of a list of records
            raise _error_for(_parse_envelope(raw), station_id)

        station_name, observations = parse_records(raw, station_id)
        logger.info(
            "AEMET datos %s: %d records in %.0f ms",
            station_id,
            len(observations),
            _elapsed_ms(started),
        )
        return station_name, observations

    async def _get(self, url: str, headers: dict[str, str] | None = None) -> httpx.Response:
        try:
            response = await self._http.get(url, headers=headers)
        except httpx.TransportError as error:  # timeouts, refused or dropped connections
            raise AemetUnavailableError(f"AEMET unreachable: {type(error).__name__}") from error
        if response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            raise AemetRateLimitedError("AEMET answered HTTP 429")
        if response.is_server_error:
            raise AemetUnavailableError(f"AEMET answered HTTP {response.status_code}")
        return response


def _elapsed_ms(started: float) -> float:
    """Milliseconds since a `time.perf_counter()` reading."""
    return (time.perf_counter() - started) * 1000


def _aemet_time(instant: datetime) -> str:
    return instant.strftime("%Y-%m-%dT%H:%M:%SUTC")


def _remaining_calls(header: str | None) -> int | None:
    """The quota header as a count, or None when it is missing or unreadable."""
    if header is None:
        return None
    if header.isdecimal():
        return int(header)
    logger.warning("AEMET sent an unreadable %s header: %r", _QUOTA_HEADER, header)
    return None


def _parse_envelope(raw: object) -> _Envelope:
    try:
        return _Envelope.model_validate(raw)
    except ValidationError as error:
        raise AemetInvalidResponseError(f"unexpected AEMET answer: {error}") from error


def _error_for(envelope: _Envelope, station_id: str) -> AemetError:
    """The typed error for a non-success `estado`."""
    detail = f"AEMET estado {envelope.estado} ({envelope.descripcion}) for station {station_id}"
    match envelope.estado:
        case HTTPStatus.UNAUTHORIZED | HTTPStatus.FORBIDDEN:
            logger.critical("AEMET rejected the API key: check AEMET_API_KEY. %s", detail)
            return AemetAuthError(detail)
        case HTTPStatus.TOO_MANY_REQUESTS:
            return AemetRateLimitedError(detail)
        case HTTPStatus.BAD_REQUEST:
            return AemetBadRequestError(detail)
        case HTTPStatus.NOT_FOUND:
            # Only step two gets here: step one's 404 means "no data" and is handled before.
            return AemetDataExpiredError(f"AEMET datos link expired for station {station_id}")
        case estado if httpx.codes.is_server_error(estado):
            return AemetUnavailableError(detail)
        case _:
            return AemetInvalidResponseError(detail)
