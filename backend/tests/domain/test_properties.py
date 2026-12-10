"""Properties that must hold for any date, any input and any server time zone."""

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta, timezone
from itertools import pairwise

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from aemet_weather.domain.aggregation import DataPoint, aggregate
from aemet_weather.domain.models import Aggregation, Field, Observation
from aemet_weather.domain.ranges import TimeRange
from aemet_weather.domain.time_rules import MADRID, parse_instant, to_local
from tests.domain.builders import ALL_FIELDS, TEN_MINUTES

ONE_HOUR = timedelta(hours=1)
FALL_BACK_2026 = date(2026, 10, 25)
SPRING_FORWARD_2026 = date(2026, 3, 29)

# Server zones chosen to break naive code: west and east of UTC, a half-hour
# offset, and Lord Howe, whose clocks move by only 30 minutes.
SERVER_TIME_ZONES = [
    "UTC",
    "Europe/Madrid",
    "America/New_York",
    "Pacific/Auckland",
    "Asia/Kolkata",
    "Australia/Lord_Howe",
]

days = st.dates(min_value=date(2000, 1, 1), max_value=date(2035, 12, 31))


def local_midnight(day: date) -> datetime:
    return datetime.combine(day, datetime.min.time(), tzinfo=MADRID)


def local_day(day: date) -> TimeRange:
    """The UTC instants of one Madrid calendar day."""
    return TimeRange(
        local_midnight(day).astimezone(UTC),
        local_midnight(day + timedelta(days=1)).astimezone(UTC),
    )


# --- Days that are 23, 24 or 25 hours long -------------------------------------------


@given(days)
@example(FALL_BACK_2026)
@example(SPRING_FORWARD_2026)
def test_hourly_has_one_bucket_per_hour_of_the_local_day(day: date) -> None:
    period = local_day(day)
    # Subtracting in UTC: two Madrid times would subtract as wall clock, always 24 h.
    hours_in_day = (period.end - period.start) // ONE_HOUR

    points = aggregate([], period, Aggregation.HOURLY, ALL_FIELDS)

    assert hours_in_day in {23, 24, 25}
    assert len(points) == hours_in_day
    instants = [point.at.astimezone(UTC) for point in points]
    assert all(later - earlier == ONE_HOUR for earlier, later in pairwise(instants))


@given(days)
@example(FALL_BACK_2026)
@example(SPRING_FORWARD_2026)
def test_daily_has_one_row_per_local_day_labelled_with_its_midnight(day: date) -> None:
    points = aggregate([], local_day(day), Aggregation.DAILY, ALL_FIELDS)

    assert [point.at for point in points] == [local_midnight(day)]


# --- Buckets tile the requested period -------------------------------------------------

instants = st.datetimes(
    min_value=datetime(2000, 1, 1),  # noqa: DTZ001 - hypothesis bounds are naive
    max_value=datetime(2035, 12, 31),  # noqa: DTZ001
    timezones=st.just(UTC),
).map(lambda t: t.replace(microsecond=0))

bucketed = st.sampled_from([Aggregation.HOURLY, Aggregation.DAILY, Aggregation.MONTHLY])


@st.composite
def periods(draw: st.DrawFn, max_length: timedelta = timedelta(days=100)) -> TimeRange:
    start = draw(instants)
    seconds = draw(st.integers(min_value=1, max_value=int(max_length.total_seconds())))
    return TimeRange(start, start + timedelta(seconds=seconds))


@given(periods(), bucketed)
def test_buckets_cover_the_period_without_gaps_or_extra_buckets(
    period: TimeRange, aggregation: Aggregation
) -> None:
    starts = [point.at for point in aggregate([], period, aggregation, ALL_FIELDS)]

    assert starts == sorted(starts)
    assert starts[0] <= period.start
    assert len(starts) == 1 or starts[1] > period.start
    assert starts[-1] < period.end


# --- Reading request times ------------------------------------------------------------

offsets = st.integers(min_value=-14 * 60, max_value=14 * 60).map(
    lambda minutes: timezone(timedelta(minutes=minutes))
)


@given(instants, offsets)
def test_a_time_with_an_offset_is_read_as_exactly_that_instant(
    instant: datetime, offset: timezone
) -> None:
    text = instant.astimezone(offset).isoformat()

    assert parse_instant(text) == instant


@given(instants.map(lambda t: t.replace(tzinfo=None)))
@example(datetime(2026, 10, 25, 2, 30))  # repeated hour  # noqa: DTZ001
@example(datetime(2026, 3, 29, 2, 30))  # skipped hour  # noqa: DTZ001
def test_a_time_without_offset_reads_as_madrid_wall_clock(wall_clock: datetime) -> None:
    local = to_local(parse_instant(wall_clock.isoformat())).replace(tzinfo=None)

    first, second = (wall_clock.replace(tzinfo=MADRID, fold=f).utcoffset() for f in (0, 1))
    assert first is not None
    assert second is not None
    if first < second:  # in the hour clocks skip: read with the offset before the change
        assert local == wall_clock + (second - first)
    else:  # everywhere else, including the repeated hour, the wall clock is kept
        assert local == wall_clock


# --- Results do not depend on the server's time zone ----------------------------------


@contextmanager
def server_time_zone(name: str) -> Iterator[None]:
    """Run as if the process had been started with TZ=name."""
    previous = os.environ.get("TZ")
    os.environ["TZ"] = name
    time.tzset()
    try:
        yield
    finally:
        if previous is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = previous
        time.tzset()


readings = st.one_of(st.none(), st.floats(min_value=-90, max_value=1100, allow_nan=False))


@st.composite
def observations_around(draw: st.DrawFn, period: TimeRange) -> list[Observation]:
    """Observations on the 10-minute grid, inside the period and a day either side."""
    first = (period.start - timedelta(days=1)).replace(minute=0, second=0)
    slots = int((period.end + timedelta(days=1) - first) // TEN_MINUTES)
    picked = draw(st.sets(st.integers(0, slots - 1), max_size=60))
    return [
        Observation(
            "89064",
            first + slot * TEN_MINUTES,
            draw(readings),
            draw(readings),
            draw(readings),
        )
        for slot in sorted(picked)
    ]


@st.composite
def scenarios(draw: st.DrawFn) -> tuple[TimeRange, Aggregation, list[Observation]]:
    period = draw(periods(max_length=timedelta(days=3)))
    return period, draw(st.sampled_from(Aggregation)), draw(observations_around(period))


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="time.tzset needs a Unix system")
@settings(deadline=None, max_examples=50)
@given(scenarios())
def test_results_are_the_same_in_every_server_time_zone(
    scenario: tuple[TimeRange, Aggregation, list[Observation]],
) -> None:
    period, aggregation, observations = scenario

    def run() -> list[tuple[str, dict[Field, float | None]]]:
        points: list[DataPoint] = aggregate(observations, period, aggregation, ALL_FIELDS)
        return [(point.at.isoformat(), dict(point.values)) for point in points]

    results = {}
    for name in SERVER_TIME_ZONES:
        with server_time_zone(name):
            results[name] = run()

    assert all(result == results["UTC"] for result in results.values())
