import math
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from aemet_weather.domain.models import Aggregation, Field, Observation, Station, resolve_fields

OBSERVED_AT = datetime(2025, 1, 15, 12, 0, tzinfo=UTC)


def test_field_values_are_the_names_used_in_the_api() -> None:
    assert [f.value for f in Field] == ["temperature", "pressure", "wind_speed"]


def test_aggregation_values_are_the_names_used_in_the_api() -> None:
    assert [a.value for a in Aggregation] == ["none", "hourly", "daily", "monthly"]


def test_enums_parse_from_api_words() -> None:
    assert Field("wind_speed") is Field.WIND_SPEED
    assert Aggregation("daily") is Aggregation.DAILY


def test_station_is_an_immutable_value() -> None:
    station = Station(id="89064", name="Juan Carlos I", data_from=date(1988, 1, 1))

    assert station == Station(id="89064", name="Juan Carlos I", data_from=date(1988, 1, 1))
    with pytest.raises(AttributeError):
        station.name = "Other"  # type: ignore[misc]


def test_observation_keeps_missing_values_as_none() -> None:
    observation = Observation(
        station_id="89064",
        observed_at=OBSERVED_AT,
        temperature=-1.4,
        pressure=None,
        wind_speed=6.1,
    )

    assert observation.temperature == -1.4
    assert observation.pressure is None


def test_observation_rejects_a_naive_time() -> None:
    with pytest.raises(ValueError, match="time zone"):
        Observation(
            station_id="89064",
            observed_at=datetime(2025, 1, 15, 12, 0),  # noqa: DTZ001
            temperature=None,
            pressure=None,
            wind_speed=None,
        )


def test_observation_rejects_a_time_that_is_not_utc() -> None:
    madrid_winter = timezone(timedelta(hours=1))

    with pytest.raises(ValueError, match="UTC"):
        Observation(
            station_id="89064",
            observed_at=datetime(2025, 1, 15, 13, 0, tzinfo=madrid_winter),
            temperature=None,
            pressure=None,
            wind_speed=None,
        )


def test_observation_rejects_an_empty_station_id() -> None:
    with pytest.raises(ValueError, match="station_id"):
        Observation(
            station_id="",
            observed_at=OBSERVED_AT,
            temperature=None,
            pressure=None,
            wind_speed=None,
        )


def test_resolve_fields_returns_all_fields_when_none_are_requested() -> None:
    assert resolve_fields([]) == (Field.TEMPERATURE, Field.PRESSURE, Field.WIND_SPEED)


def test_resolve_fields_keeps_the_requested_order() -> None:
    assert resolve_fields([Field.WIND_SPEED, Field.TEMPERATURE]) == (
        Field.WIND_SPEED,
        Field.TEMPERATURE,
    )


def test_resolve_fields_drops_duplicates() -> None:
    assert resolve_fields([Field.PRESSURE, Field.PRESSURE, Field.TEMPERATURE]) == (
        Field.PRESSURE,
        Field.TEMPERATURE,
    )


@pytest.mark.parametrize(
    ("field", "expected"),
    [(Field.TEMPERATURE, -1.4), (Field.PRESSURE, None), (Field.WIND_SPEED, 6.1)],
)
def test_observation_value_reads_one_field(field: Field, expected: float | None) -> None:
    observation = Observation(
        station_id="89064",
        observed_at=OBSERVED_AT,
        temperature=-1.4,
        pressure=None,
        wind_speed=6.1,
    )

    assert observation.value(field) == expected


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("field", list(Field))
def test_observation_rejects_a_reading_that_is_not_finite(field: Field, bad: float) -> None:
    readings: dict[str, float | None] = {f.value: None for f in Field}
    readings[field.value] = bad

    with pytest.raises(ValueError, match=rf"{field.value} must be a finite number or None"):
        Observation(station_id="89064", observed_at=OBSERVED_AT, **readings)
