from datetime import UTC, datetime, timedelta, timezone

import pytest

from aemet_weather.domain.ranges import InvalidRangeError, TimeRange
from tests.domain.builders import TEN_MINUTES, observation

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
