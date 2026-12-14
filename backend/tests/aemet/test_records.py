import json
import logging
from typing import Any

import pytest

from aemet_weather.aemet.errors import AemetInvalidResponseError
from aemet_weather.aemet.records import ENCODING, parse_records, read_json
from aemet_weather.domain.models import Observation
from tests.builders import aemet_fixture, utc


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


def parse(body: bytes, station_id: str = "89064") -> tuple[str | None, list[Observation]]:
    return parse_records(read_json(body), station_id)


# --- The real recorded response ---------------------------------------------------------


def test_the_recorded_day_becomes_145_utc_observations() -> None:
    station_name, observations = parse(aemet_fixture("datos_89064_2025-01-15.json"))

    assert station_name == "JCI Estacion meteorologica"
    assert len(observations) == 145
    first, last = observations[0], observations[-1]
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
    _, [observation] = parse(payload(raw))

    assert observation.temperature is None
    assert observation.pressure == 977.0


def test_a_whole_number_reading_becomes_a_float() -> None:
    _, [observation] = parse(payload(record(pres=977)))

    assert observation.pressure == 977.0
    assert isinstance(observation.pressure, float)


def test_text_is_decoded_as_iso_8859_15() -> None:
    raw = record(nombre="Estación Gabriel de Castilla", identificacion="89070")

    station_name, _ = parse(payload(raw), "89070")

    assert station_name == "Estación Gabriel de Castilla"


def test_an_empty_list_has_no_observations_and_no_name() -> None:
    assert parse(b"[]") == (None, [])


def test_a_repeated_time_keeps_its_first_reading_and_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Two readings at one instant would break the store's primary key and fail
    # the whole month, so the repeat is dropped (written differently, same instant).
    first = record(fhora="2025-01-15T00:10:00Z", temp=2.3)
    repeat = record(fhora="2025-01-15T00:10:00+00:00", temp=9.9)
    later = record(fhora="2025-01-15T00:20:00Z", temp=2.4)

    _, observations = parse(payload(first, repeat, later))

    assert [(o.observed_at, o.temperature) for o in observations] == [
        (utc(2025, 1, 15, 0, 10), 2.3),
        (utc(2025, 1, 15, 0, 20), 2.4),
    ]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == ["AEMET sent 1 repeated readings for station 89064; kept the first of each"]


# --- Responses we cannot trust ----------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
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
        parse(body)


def test_read_json_rejects_a_body_that_is_not_json() -> None:
    with pytest.raises(AemetInvalidResponseError, match="not JSON"):
        read_json(b"<html>Service Unavailable</html>")


def test_read_json_decodes_iso_8859_15() -> None:
    assert read_json('{"descripcion": "éxito"}'.encode(ENCODING)) == {"descripcion": "éxito"}
