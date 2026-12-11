from datetime import UTC, datetime, timedelta, timezone

import pytest

from aemet_weather.domain.ranges import InvalidRangeError, TimeRange, month_of, months
from tests.builders import TEN_MINUTES, observation, utc

START = datetime(2026, 10, 24, 22, 0, tzinfo=UTC)
END = datetime(2026, 10, 25, 23, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        pytest.param(START - TEN_MINUTES, False, id="before start"),
        pytest.param(START, True, id="start is included"),
        pytest.param(START + TEN_MINUTES, True, id="inside"),
        pytest.param(END - TEN_MINUTES, True, id="last slot before end"),
        pytest.param(END, False, id="end is excluded"),
    ],
)
def test_contains_is_half_open(instant: datetime, expected: bool) -> None:
    assert TimeRange(START, END).contains(instant) is expected


def test_select_keeps_only_observations_inside_the_range_in_order() -> None:
    times = [START - TEN_MINUTES, START, START + TEN_MINUTES, END - TEN_MINUTES, END]

    selected = TimeRange(START, END).select(observation(t) for t in times)

    assert [o.observed_at for o in selected] == times[1:4]


def test_adjacent_ranges_never_select_the_same_observation() -> None:
    middle = START + timedelta(hours=12)
    observations = [observation(START + i * TEN_MINUTES) for i in range(25 * 6)]

    first = TimeRange(START, middle).select(observations)
    second = TimeRange(middle, END).select(observations)

    assert len(first) + len(second) == len(observations)
    assert not {o.observed_at for o in first} & {o.observed_at for o in second}


@pytest.mark.parametrize(
    "end",
    [pytest.param(START, id="empty"), pytest.param(START - TEN_MINUTES, id="reversed")],
)
def test_range_requires_start_before_end(end: datetime) -> None:
    with pytest.raises(InvalidRangeError, match="start must be before end"):
        TimeRange(START, end)


def test_invalid_range_error_is_a_value_error() -> None:
    assert issubclass(InvalidRangeError, ValueError)


def test_range_rejects_a_naive_bound() -> None:
    with pytest.raises(ValueError, match="time zone"):
        TimeRange(datetime(2026, 10, 24, 22, 0), END)  # noqa: DTZ001


def test_range_rejects_a_bound_that_is_not_utc() -> None:
    madrid_summer = timezone(timedelta(hours=2))

    with pytest.raises(ValueError, match="UTC"):
        TimeRange(START, datetime(2026, 10, 26, 1, 0, tzinfo=madrid_summer))


def test_range_is_an_immutable_value() -> None:
    time_range = TimeRange(START, END)

    assert time_range == TimeRange(START, END)
    with pytest.raises(AttributeError):
        time_range.end = START  # type: ignore[misc]


@pytest.mark.parametrize(
    ("start", "end", "expected_starts"),
    [
        pytest.param(utc(2025, 1, 10), utc(2025, 1, 20), [utc(2025, 1, 1)], id="inside one month"),
        pytest.param(utc(2025, 1, 1), utc(2025, 2, 1), [utc(2025, 1, 1)], id="exactly one month"),
        pytest.param(
            utc(2025, 1, 31, 23, 50),
            utc(2025, 2, 1, 0, 10),
            [utc(2025, 1, 1), utc(2025, 2, 1)],
            id="ten minutes either side of a month edge",
        ),
        pytest.param(
            utc(2024, 12, 15),
            utc(2025, 1, 15),
            [utc(2024, 12, 1), utc(2025, 1, 1)],
            id="December into January",
        ),
        pytest.param(
            utc(2025, 1, 1),
            utc(2025, 1, 1, 0, 10),
            [utc(2025, 1, 1)],
            id="first ten minutes of a month",
        ),
    ],
)
def test_months_lists_every_utc_month_the_period_touches(
    start: datetime, end: datetime, expected_starts: list[datetime]
) -> None:
    assert [m.start for m in months(TimeRange(start, end))] == expected_starts


def test_months_are_whole_calendar_months_including_leap_february() -> None:
    result = months(TimeRange(utc(2024, 2, 10), utc(2024, 3, 10)))

    assert result == [
        TimeRange(utc(2024, 2, 1), utc(2024, 3, 1)),
        TimeRange(utc(2024, 3, 1), utc(2024, 4, 1)),
    ]
    assert result[0].end - result[0].start == timedelta(days=29)


def test_months_ignore_the_server_time_zone_and_count_in_utc() -> None:
    # 2025-02-01T00:30+01:00 is still January in UTC.
    start = datetime(2025, 2, 1, 0, 30, tzinfo=timezone(timedelta(hours=1))).astimezone(UTC)

    assert [m.start for m in months(TimeRange(start, utc(2025, 2, 2)))] == [
        utc(2025, 1, 1),
        utc(2025, 2, 1),
    ]


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        pytest.param(utc(2025, 1, 1), (utc(2025, 1, 1), utc(2025, 2, 1)), id="first instant"),
        pytest.param(
            utc(2025, 1, 31, 23, 50), (utc(2025, 1, 1), utc(2025, 2, 1)), id="last ten minutes"
        ),
        pytest.param(utc(2024, 12, 15), (utc(2024, 12, 1), utc(2025, 1, 1)), id="December"),
    ],
)
def test_month_of_is_the_utc_month_containing_an_instant(
    instant: datetime, expected: tuple[datetime, datetime]
) -> None:
    assert month_of(instant) == TimeRange(*expected)
