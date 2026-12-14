from datetime import UTC, datetime, timedelta, timezone

import pytest

from aemet_weather.domain.time_rules import (
    InvalidDatetimeError,
    parse_instant,
    require_utc,
    to_local,
    wall_clock_between,
)
from tests.builders import utc


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("2026-07-01T14:00:00+02:00", utc(2026, 7, 1, 12), id="offset honoured"),
        pytest.param("2026-07-01T14:00:00-03:00", utc(2026, 7, 1, 17), id="negative offset"),
        pytest.param("2026-07-01T14:00:00Z", utc(2026, 7, 1, 14), id="Z is UTC"),
        pytest.param("2026-07-01T14:00:00", utc(2026, 7, 1, 12), id="naive in summer"),
        pytest.param("2026-01-15T14:00:00", utc(2026, 1, 15, 13), id="naive in winter"),
        pytest.param("2026-01-15T23:59:00", utc(2026, 1, 15, 22, 59), id="last hour of the day"),
        pytest.param(
            "2026-10-25T02:30:00", utc(2026, 10, 25, 0, 30), id="repeated hour reads as first"
        ),
        pytest.param(
            "2026-10-25T02:30:00+01:00",
            utc(2026, 10, 25, 1, 30),
            id="repeated hour, second with offset",
        ),
        pytest.param(
            "2026-03-29T02:30:00",
            utc(2026, 3, 29, 1, 30),
            id="skipped hour reads with offset before change",
        ),
    ],
)
def test_parse_instant_returns_the_utc_instant(text: str, expected: datetime) -> None:
    result = parse_instant(text)

    assert result == expected
    assert result.tzinfo is UTC


def test_skipped_hour_lands_one_hour_later_in_local_time() -> None:
    assert to_local(parse_instant("2026-03-29T02:30:00")).isoformat() == "2026-03-29T03:30:00+02:00"


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("2026-02-30T00:00:00", id="impossible date"),
        pytest.param("2026-01-01T24:00:00", id="hour 24"),
        pytest.param("2026-01-01", id="date only"),
        pytest.param("1700000000", id="unix seconds"),
        pytest.param("2026-01-01T10:00", id="no seconds"),
        pytest.param("2026-01-01T10", id="hour only"),
        pytest.param("20260101T100000", id="compact form"),
        pytest.param("2026-W01-4T10:00:00", id="week date"),
        pytest.param("2026-01-01T10:00:00.5", id="fractional seconds"),
        pytest.param("2026-01-01T10:00:00+0200", id="offset without colon"),
        pytest.param("2026-01-01T10:00:00+25:00", id="offset out of range"),
        pytest.param("2026-01-01t10:00:00", id="lowercase t"),
        pytest.param("2026-01-01T10:00:00z", id="lowercase z"),
        pytest.param("2026-01-01 10:00:00", id="space separator"),
        pytest.param(" 2026-01-01T10:00:00", id="leading space"),
        pytest.param("2026-01-01T10:00:00\n", id="trailing newline"),
        pytest.param("\uff12\uff10\uff12\uff16-01-01T10:00:00", id="fullwidth digits"),
        pytest.param("", id="empty"),
    ],
)
def test_parse_instant_rejects_anything_but_the_documented_format(text: str) -> None:
    with pytest.raises(InvalidDatetimeError, match=r"YYYY-MM-DDTHH:MM:SS"):
        parse_instant(text)


def test_invalid_datetime_error_is_a_value_error() -> None:
    assert issubclass(InvalidDatetimeError, ValueError)


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        pytest.param(utc(2026, 7, 1, 12), "2026-07-01T14:00:00+02:00", id="summer"),
        pytest.param(utc(2026, 1, 15, 13), "2026-01-15T14:00:00+01:00", id="winter"),
        pytest.param(utc(2026, 10, 25, 0, 30), "2026-10-25T02:30:00+02:00", id="first 02:30"),
        pytest.param(utc(2026, 10, 25, 1, 30), "2026-10-25T02:30:00+01:00", id="second 02:30"),
    ],
)
def test_to_local_shows_madrid_time_with_its_offset(instant: datetime, expected: str) -> None:
    assert to_local(instant).isoformat() == expected


def test_to_local_rejects_a_naive_time() -> None:
    with pytest.raises(ValueError, match="time zone"):
        to_local(datetime(2026, 7, 1, 12))  # noqa: DTZ001


def test_require_utc_accepts_a_utc_time() -> None:
    require_utc(utc(2026, 7, 1, 12), "start")


def test_require_utc_names_the_value_when_it_is_naive() -> None:
    with pytest.raises(ValueError, match="start needs a time zone"):
        require_utc(datetime(2026, 7, 1, 12), "start")  # noqa: DTZ001


def test_require_utc_names_the_value_when_it_has_another_offset() -> None:
    with pytest.raises(ValueError, match="end must be in UTC"):
        require_utc(datetime(2026, 7, 1, 14, tzinfo=timezone(timedelta(hours=2))), "end")


# Each period is one Madrid calendar month, given as UTC instants.
@pytest.mark.parametrize(
    ("start", "end"),
    [
        pytest.param(utc(2024, 12, 31, 23), utc(2025, 1, 31, 23), id="January"),
        pytest.param(utc(2025, 9, 30, 22), utc(2025, 10, 31, 23), id="October: 31 days 1 h"),
        pytest.param(utc(2025, 2, 28, 23), utc(2025, 3, 31, 22), id="March: 30 days 23 h"),
    ],
)
def test_wall_clock_between_counts_madrid_calendar_days(start: datetime, end: datetime) -> None:
    assert wall_clock_between(start, end) == timedelta(days=31)
