import json
from pathlib import Path
from typing import Any

import pytest

from aemet_weather.aemet.errors import AemetError, AemetInvalidResponseError
from aemet_weather.aemet.records import ENCODING, parse_records
from tests.domain.builders import utc

FIXTURES = Path(__file__).parent.parent / "fixtures" / "aemet"


def record(**overrides: Any) -> dict[str, Any]:
    """One raw record shaped like AEMET's, with only the fields we use plus one we don't."""
    raw: dict[str, Any] = {
        "identificacion": "89064",
        "nombre": "JCI Estacion meteorologica",
        "fhora": "2025-01-15T00:10:00Z",
        "temp": 2.3,
        "pres": 977.0,
        "vel": 4.7,
        "hr": 98.0,
    }
    raw.update(overrides)
    return raw


def payload(*records: dict[str, Any]) -> bytes:
    return json.dumps(list(records), ensure_ascii=False).encode(ENCODING)


# --- The real recorded response ---------------------------------------------------------


def test_the_recorded_day_becomes_145_utc_observations() -> None:
    data = parse_records((FIXTURES / "datos_89064_2025-01-15.json").read_bytes(), "89064")

    assert data.station_name == "JCI Estacion meteorologica"
    assert len(data.observations) == 145
    first, last = data.observations[0], data.observations[-1]
    assert first.station_id == "89064"
    assert first.observed_at == utc(2025, 1, 15)
    assert (first.temperature, first.pressure, first.wind_speed) == (2.3, 977.0, 4.7)
    assert last.observed_at == utc(2025, 1, 16)


# --- Readings -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(record(temp="NaN"), id="the string NaN, as AEMET sends it"),
        pytest.param(record(temp=float("nan")), id="a bare NaN token"),
        pytest.param(record(temp=None), id="null"),
        pytest.param({k: v for k, v in record().items() if k != "temp"}, id="field absent"),
    ],
)
def test_a_missing_reading_becomes_none(raw: dict[str, Any]) -> None:
    [observation] = parse_records(payload(raw), "89064").observations

    assert observation.temperature is None
    assert observation.pressure == 977.0


def test_a_whole_number_reading_becomes_a_float() -> None:
    [observation] = parse_records(payload(record(pres=977)), "89064").observations

    assert observation.pressure == 977.0
    assert isinstance(observation.pressure, float)


def test_text_is_decoded_as_iso_8859_15() -> None:
    raw = record(nombre="Estación Gabriel de Castilla", identificacion="89070")

    data = parse_records(payload(raw), "89070")

    assert data.station_name == "Estación Gabriel de Castilla"


def test_an_empty_list_has_no_observations_and_no_name() -> None:
    data = parse_records(b"[]", "89064")

    assert data.observations == []
    assert data.station_name is None


# --- Responses we cannot trust ----------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(b"<html>Service Unavailable</html>", id="not JSON"),
        pytest.param(b'{"estado": 200}', id="an object instead of a list"),
        pytest.param(payload({k: v for k, v in record().items() if k != "fhora"}), id="no fhora"),
        pytest.param(payload(record(fhora="2025-01-15T00:10:00")), id="fhora without zone"),
        pytest.param(payload(record(fhora="yesterday")), id="fhora not a time"),
        pytest.param(payload(record(temp="warm")), id="reading not a number"),
        pytest.param(payload(record(temp=float("inf"))), id="reading infinite"),
        pytest.param(payload(record(identificacion="89070")), id="another station's data"),
    ],
)
def test_a_response_we_cannot_trust_raises_invalid_response(body: bytes) -> None:
    with pytest.raises(AemetInvalidResponseError, match="89064"):
        parse_records(body, "89064")


def test_invalid_response_is_an_aemet_error_and_not_retryable() -> None:
    assert issubclass(AemetInvalidResponseError, AemetError)
    assert AemetInvalidResponseError.retryable is False
