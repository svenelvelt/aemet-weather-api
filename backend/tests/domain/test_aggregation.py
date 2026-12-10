import math
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from aemet_weather.domain.aggregation import DataPoint, aggregate
from aemet_weather.domain.models import Aggregation, Field, Observation
from aemet_weather.domain.ranges import TimeRange
from tests.domain.builders import ALL_FIELDS, TEN_MINUTES, observation, utc

# The brief's days, as UTC instants of local midnight to local midnight.
FALL_BACK_DAY = TimeRange(
    datetime(2026, 10, 24, 22, tzinfo=UTC), datetime(2026, 10, 25, 23, tzinfo=UTC)
)
SPRING_FORWARD_DAY = TimeRange(
    datetime(2026, 3, 28, 23, tzinfo=UTC), datetime(2026, 3, 29, 22, tzinfo=UTC)
)


def every_ten_minutes(
    start: datetime, end: datetime, temperature: Callable[[datetime], float] = lambda _: 1.0
) -> list[Observation]:
    """A full 10-minute series over [start, end), temperature set per instant."""
    count = (end - start) // TEN_MINUTES
    times = [start + i * TEN_MINUTES for i in range(count)]
    return [observation(t, temperature=temperature(t)) for t in times]


def labels(points: list[DataPoint]) -> list[str]:
    return [point.at.isoformat() for point in points]


def temperatures(points: list[DataPoint]) -> list[float | None]:
    return [point.values[Field.TEMPERATURE] for point in points]


# --- The brief's DST examples ---------------------------------------------------


def test_brief_fall_back_hourly_repeats_the_two_oclock_hour() -> None:
    observations = every_ten_minutes(FALL_BACK_DAY.start, FALL_BACK_DAY.end)

    points = aggregate(observations, FALL_BACK_DAY, Aggregation.HOURLY, ALL_FIELDS)

    assert len(points) == 25
    assert labels(points)[1:5] == [
        "2026-10-25T01:00:00+02:00",
        "2026-10-25T02:00:00+02:00",
        "2026-10-25T02:00:00+01:00",
        "2026-10-25T03:00:00+01:00",
    ]


def test_brief_fall_back_daily_is_one_row_covering_25_hours() -> None:
    last_hour = FALL_BACK_DAY.end - timedelta(hours=1)
    outside = every_ten_minutes(
        FALL_BACK_DAY.start - timedelta(hours=1), FALL_BACK_DAY.start, lambda _: 100.0
    ) + every_ten_minutes(
        FALL_BACK_DAY.end, FALL_BACK_DAY.end + timedelta(hours=1), lambda _: 100.0
    )
    # 24 hours at 1.0 and the 25th at 26.0 average to exactly 2.0, but only if
    # all 25 hours, and nothing outside them, land in the one bucket.
    day = every_ten_minutes(
        FALL_BACK_DAY.start, FALL_BACK_DAY.end, lambda t: 26.0 if t >= last_hour else 1.0
    )

    points = aggregate(outside + day, FALL_BACK_DAY, Aggregation.DAILY, ALL_FIELDS)

    assert labels(points) == ["2026-10-25T00:00:00+02:00"]
    assert temperatures(points) == [2.0]


def test_brief_spring_forward_daily_is_one_row_covering_23_hours() -> None:
    last_hour = SPRING_FORWARD_DAY.end - timedelta(hours=1)
    outside = every_ten_minutes(
        SPRING_FORWARD_DAY.start - timedelta(hours=1), SPRING_FORWARD_DAY.start, lambda _: 100.0
    ) + every_ten_minutes(
        SPRING_FORWARD_DAY.end, SPRING_FORWARD_DAY.end + timedelta(hours=1), lambda _: 100.0
    )
    # 22 hours at 1.0 and the 23rd at 24.0 average to exactly 2.0.
    day = every_ten_minutes(
        SPRING_FORWARD_DAY.start, SPRING_FORWARD_DAY.end, lambda t: 24.0 if t >= last_hour else 1.0
    )

    points = aggregate(outside + day, SPRING_FORWARD_DAY, Aggregation.DAILY, ALL_FIELDS)

    assert labels(points) == ["2026-03-29T00:00:00+01:00"]
    assert temperatures(points) == [2.0]


def test_brief_spring_forward_hourly_has_no_two_oclock_bucket() -> None:
    observations = every_ten_minutes(SPRING_FORWARD_DAY.start, SPRING_FORWARD_DAY.end)

    points = aggregate(observations, SPRING_FORWARD_DAY, Aggregation.HOURLY, ALL_FIELDS)

    assert len(points) == 23
    assert labels(points)[1:3] == ["2026-03-29T01:00:00+01:00", "2026-03-29T03:00:00+02:00"]


# --- Means, gaps and edges --------------------------------------------------------


def test_hourly_bucket_is_the_mean_of_its_observations() -> None:
    period = TimeRange(utc(2026, 1, 15, 10), utc(2026, 1, 15, 11))
    observations = [
        observation(utc(2026, 1, 15, 10, 10 * i), temperature=float(i + 1)) for i in range(6)
    ]

    points = aggregate(observations, period, Aggregation.HOURLY, ALL_FIELDS)

    assert labels(points) == ["2026-01-15T11:00:00+01:00"]
    assert temperatures(points) == [3.5]


def test_missing_values_are_ignored_and_an_all_missing_field_is_none() -> None:
    period = TimeRange(utc(2026, 1, 15, 10), utc(2026, 1, 15, 11))
    observations = [
        observation(utc(2026, 1, 15, 10, 0), temperature=1.0, wind_speed=4.0),
        observation(utc(2026, 1, 15, 10, 10), temperature=None, wind_speed=None),
        observation(utc(2026, 1, 15, 10, 20), temperature=3.0, wind_speed=None),
    ]

    [point] = aggregate(observations, period, Aggregation.HOURLY, ALL_FIELDS)

    assert point.values == {Field.TEMPERATURE: 2.0, Field.PRESSURE: None, Field.WIND_SPEED: 4.0}


def test_bucket_without_observations_is_kept_with_none_values() -> None:
    period = TimeRange(utc(2026, 1, 15, 10), utc(2026, 1, 15, 13))
    observations = [
        observation(utc(2026, 1, 15, 10, 0), temperature=1.0),
        observation(utc(2026, 1, 15, 12, 0), temperature=3.0),
    ]

    points = aggregate(observations, period, Aggregation.HOURLY, ALL_FIELDS)

    assert labels(points) == [
        "2026-01-15T11:00:00+01:00",
        "2026-01-15T12:00:00+01:00",
        "2026-01-15T13:00:00+01:00",
    ]
    assert temperatures(points) == [1.0, None, 3.0]


def test_no_observations_gives_every_bucket_empty() -> None:
    period = TimeRange(utc(2026, 1, 15, 10), utc(2026, 1, 15, 13))

    points = aggregate([], period, Aggregation.HOURLY, ALL_FIELDS)

    assert len(points) == 3
    assert all(value is None for point in points for value in point.values.values())


def test_partial_edge_buckets_are_labelled_with_their_start() -> None:
    period = TimeRange(utc(2026, 1, 15, 10, 30), utc(2026, 1, 15, 12, 30))
    observations = every_ten_minutes(
        utc(2026, 1, 15, 10), utc(2026, 1, 15, 13), lambda t: float(t.minute)
    )

    points = aggregate(observations, period, Aggregation.HOURLY, ALL_FIELDS)

    assert labels(points) == [
        "2026-01-15T11:00:00+01:00",
        "2026-01-15T12:00:00+01:00",
        "2026-01-15T13:00:00+01:00",
    ]
    # First bucket: only minutes 30, 40, 50. Last: only 00, 10, 20.
    assert temperatures(points) == [40.0, 25.0, 10.0]


def test_observations_outside_the_period_are_ignored_even_if_unsorted() -> None:
    period = TimeRange(utc(2026, 1, 15, 10), utc(2026, 1, 15, 11))
    observations = [
        observation(utc(2026, 1, 15, 11, 0), temperature=100.0),
        observation(utc(2026, 1, 15, 10, 30), temperature=2.0),
        observation(utc(2026, 1, 15, 9, 50), temperature=100.0),
        observation(utc(2026, 1, 15, 10, 0), temperature=4.0),
    ]

    points = aggregate(observations, period, Aggregation.HOURLY, ALL_FIELDS)

    assert temperatures(points) == [3.0]


def test_daily_buckets_start_at_local_midnight_with_the_offset_of_that_day() -> None:
    period = TimeRange(utc(2026, 10, 24, 12), utc(2026, 10, 26, 12))

    points = aggregate([], period, Aggregation.DAILY, ALL_FIELDS)

    assert labels(points) == [
        "2026-10-24T00:00:00+02:00",
        "2026-10-25T00:00:00+02:00",
        "2026-10-26T00:00:00+01:00",
    ]


def test_monthly_buckets_follow_the_local_calendar_across_dst() -> None:
    period = TimeRange(utc(2026, 3, 15), utc(2026, 11, 1))  # ends 01:00 local on 1 Nov

    points = aggregate([], period, Aggregation.MONTHLY, ALL_FIELDS)

    assert labels(points) == [
        "2026-03-01T00:00:00+01:00",
        "2026-04-01T00:00:00+02:00",
        "2026-05-01T00:00:00+02:00",
        "2026-06-01T00:00:00+02:00",
        "2026-07-01T00:00:00+02:00",
        "2026-08-01T00:00:00+02:00",
        "2026-09-01T00:00:00+02:00",
        "2026-10-01T00:00:00+02:00",
        "2026-11-01T00:00:00+01:00",
    ]


def test_monthly_bucket_covers_the_whole_local_month() -> None:
    march = TimeRange(utc(2026, 2, 28, 23), utc(2026, 3, 31, 22))
    observations = [
        observation(utc(2026, 2, 28, 22, 50), temperature=100.0),  # 23:50 on 28 Feb local
        observation(utc(2026, 2, 28, 23, 0), temperature=1.0),  # 00:00 on 1 Mar local
        observation(utc(2026, 3, 31, 21, 50), temperature=3.0),  # 23:50 on 31 Mar local
        observation(utc(2026, 3, 31, 22, 0), temperature=100.0),  # 00:00 on 1 Apr local
    ]

    points = aggregate(observations, march, Aggregation.MONTHLY, ALL_FIELDS)

    assert labels(points) == ["2026-03-01T00:00:00+01:00"]
    assert temperatures(points) == [2.0]


def test_means_are_rounded_to_two_decimals() -> None:
    period = TimeRange(utc(2026, 1, 15, 10), utc(2026, 1, 15, 11))
    observations = [
        observation(utc(2026, 1, 15, 10, 0), temperature=0.0),
        observation(utc(2026, 1, 15, 10, 10), temperature=0.0),
        observation(utc(2026, 1, 15, 10, 20), temperature=1.0),
    ]

    points = aggregate(observations, period, Aggregation.HOURLY, ALL_FIELDS)

    assert temperatures(points) == [0.33]


def test_only_requested_fields_are_returned_in_the_requested_order() -> None:
    period = TimeRange(utc(2026, 1, 15, 10), utc(2026, 1, 15, 11))
    observations = [observation(utc(2026, 1, 15, 10), 1.0, 990.0, 5.0)]

    [point] = aggregate(
        observations, period, Aggregation.HOURLY, (Field.WIND_SPEED, Field.TEMPERATURE)
    )

    assert list(point.values.items()) == [(Field.WIND_SPEED, 5.0), (Field.TEMPERATURE, 1.0)]


# --- aggregation=none -------------------------------------------------------------


def test_none_returns_raw_observations_in_local_time_and_order() -> None:
    period = TimeRange(utc(2026, 10, 25, 0, 50), utc(2026, 10, 25, 1, 20))
    observations = [
        observation(utc(2026, 10, 25, 1, 10), temperature=-1.23456),
        observation(utc(2026, 10, 25, 0, 40), temperature=100.0),  # before the period
        observation(utc(2026, 10, 25, 0, 50), temperature=2.0),
        observation(utc(2026, 10, 25, 1, 20), temperature=100.0),  # at the end: excluded
    ]

    points = aggregate(observations, period, Aggregation.NONE, (Field.TEMPERATURE,))

    assert labels(points) == ["2026-10-25T02:50:00+02:00", "2026-10-25T02:10:00+01:00"]
    assert temperatures(points) == [2.0, -1.23456]


def test_none_keeps_an_observation_whose_fields_are_all_missing() -> None:
    period = TimeRange(utc(2026, 1, 15, 10), utc(2026, 1, 15, 11))

    points = aggregate(
        [observation(utc(2026, 1, 15, 10, 20))], period, Aggregation.NONE, ALL_FIELDS
    )

    assert labels(points) == ["2026-01-15T11:20:00+01:00"]
    assert all(value is None for value in points[0].values.values())


@pytest.mark.parametrize("aggregation", list(Aggregation))
def test_every_label_is_in_madrid_time(aggregation: Aggregation) -> None:
    period = TimeRange(utc(2026, 7, 1), utc(2026, 7, 2))
    observations = every_ten_minutes(period.start, period.end)

    points = aggregate(observations, period, aggregation, ALL_FIELDS)

    assert points
    assert {str(point.at.tzinfo) for point in points} == {"Europe/Madrid"}


def test_a_mean_that_rounds_to_zero_is_never_negative_zero() -> None:
    period = TimeRange(utc(2026, 1, 15, 10), utc(2026, 1, 15, 11))

    [point] = aggregate(
        [observation(utc(2026, 1, 15, 10), temperature=-0.004)],
        period,
        Aggregation.HOURLY,
        ALL_FIELDS,
    )

    value = point.values[Field.TEMPERATURE]
    assert value == 0.0
    assert math.copysign(1.0, value) == 1.0  # -0.0 == 0.0 is true, so check the sign itself
