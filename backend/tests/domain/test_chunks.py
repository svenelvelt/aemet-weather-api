from datetime import date, datetime, timedelta

import pytest

from aemet_weather.domain.chunks import Chunk, ChunkStatus, FreshnessPolicy
from aemet_weather.domain.models import Observation
from aemet_weather.domain.ranges import TimeRange
from tests.builders import observation, utc

NOW = utc(2026, 12, 11, 12)
DATA_FROM = date(1988, 1, 1)
POLICY = FreshnessPolicy()


def month(year: int, number: int) -> TimeRange:
    start = utc(year, number, 1)
    end = utc(year + number // 12, number % 12 + 1, 1)
    return TimeRange(start, end)


def chunk(period: TimeRange, row_count: int, fetched_at: datetime) -> Chunk:
    return Chunk("89064", period.start, row_count, fetched_at)


def should_fetch(period: TimeRange, stored: Chunk | None, now: datetime = NOW) -> bool:
    return POLICY.should_fetch(period, stored, data_from=DATA_FROM, now=now)


def test_chunk_status_follows_its_row_count() -> None:
    assert chunk(month(2025, 1), 4464, NOW).status is ChunkStatus.DATA
    assert chunk(month(2025, 1), 0, NOW).status is ChunkStatus.EMPTY


def test_chunk_status_values_are_the_words_used_in_the_audit_log() -> None:
    assert [s.value for s in ChunkStatus] == ["data", "empty"]


@pytest.mark.parametrize(
    "month_start",
    [
        pytest.param(utc(2025, 1, 2), id="not the first day"),
        pytest.param(utc(2025, 1, 1, 0, 10), id="not midnight"),
    ],
)
def test_chunk_rejects_a_start_that_is_not_a_utc_month_start(month_start: datetime) -> None:
    with pytest.raises(ValueError, match="month_start"):
        Chunk("89064", month_start, 0, NOW)


def test_chunk_rejects_a_negative_row_count() -> None:
    with pytest.raises(ValueError, match="row_count"):
        Chunk("89064", utc(2025, 1, 1), -1, NOW)


def test_chunk_rejects_a_naive_fetch_time() -> None:
    with pytest.raises(ValueError, match="fetched_at"):
        Chunk("89064", utc(2025, 1, 1), 0, datetime(2025, 2, 1))  # noqa: DTZ001


@pytest.mark.parametrize(
    ("period", "expected"),
    [
        pytest.param(month(2025, 1), True, id="past month"),
        pytest.param(month(2026, 12), True, id="current month"),
        pytest.param(month(2027, 1), False, id="month in the future"),
        pytest.param(month(1987, 12), False, id="month before the station's first data"),
        pytest.param(month(1988, 1), True, id="month of the station's first data"),
    ],
)
def test_a_month_never_stored_is_fetched_unless_it_cannot_have_data(
    period: TimeRange, expected: bool
) -> None:
    assert should_fetch(period, None) is expected


def test_data_from_inside_a_month_still_fetches_that_month() -> None:
    fetch = POLICY.should_fetch(month(1988, 1), None, data_from=date(1988, 1, 20), now=NOW)

    assert fetch is True


def test_a_month_ending_on_data_from_is_not_fetched() -> None:
    fetch = POLICY.should_fetch(month(1988, 1), None, data_from=date(1988, 2, 1), now=NOW)

    assert fetch is False


def test_historic_data_is_never_fetched_again() -> None:
    stored = chunk(month(2025, 1), 4464, fetched_at=utc(2025, 4, 1))

    assert should_fetch(month(2025, 1), stored, now=utc(2036, 1, 1)) is False


@pytest.mark.parametrize("row_count", [100, 0], ids=["data", "empty"])
@pytest.mark.parametrize("period", [month(2026, 11), month(2026, 12)], ids=["last", "current"])
@pytest.mark.parametrize(
    ("age", "expected"),
    [
        pytest.param(timedelta(hours=6) - timedelta(minutes=1), False, id="fetched under 6 h ago"),
        pytest.param(timedelta(hours=6), True, id="fetched 6 h ago"),
    ],
)
def test_a_recent_month_is_fetched_again_after_6_hours(
    row_count: int, period: TimeRange, age: timedelta, expected: bool
) -> None:
    stored = chunk(period, row_count, fetched_at=NOW - age)

    assert should_fetch(period, stored) is expected


@pytest.mark.parametrize(
    ("fetched_after_end", "expected"),
    [
        pytest.param(-timedelta(days=15), True, id="fetched mid-month: fetched once more"),
        pytest.param(timedelta(days=30), True, id="fetched 30 days after: fetched once more"),
        pytest.param(timedelta(days=30, minutes=1), False, id="fetched over 30 days after: final"),
    ],
)
def test_data_is_final_once_fetched_over_30_days_after_its_month_ends(
    fetched_after_end: timedelta, expected: bool
) -> None:
    period = month(2026, 10)  # ended 40 days before NOW
    stored = chunk(period, 100, fetched_at=period.end + fetched_after_end)

    assert should_fetch(period, stored) is expected


@pytest.mark.parametrize(
    ("age", "expected"),
    [
        pytest.param(
            timedelta(days=7) - timedelta(minutes=1), False, id="checked under 7 days ago"
        ),
        pytest.param(timedelta(days=7), True, id="checked 7 days ago"),
    ],
)
def test_an_older_empty_month_waiting_for_publication_is_checked_weekly(
    age: timedelta, expected: bool
) -> None:
    stored = chunk(month(2026, 3), 0, fetched_at=NOW - age)

    assert should_fetch(month(2026, 3), stored) is expected


def test_an_empty_month_over_2_years_old_is_a_gap_never_fetched_again() -> None:
    stored = chunk(month(2016, 7), 0, fetched_at=utc(2020, 1, 1))

    assert should_fetch(month(2016, 7), stored) is False


@pytest.mark.parametrize(
    ("ended_ago", "age", "expected"),
    [
        pytest.param(timedelta(days=30), timedelta(hours=6), True, id="30 days: still 6 h"),
        pytest.param(
            timedelta(days=30, minutes=1), timedelta(hours=6), False, id="over 30 days: weekly"
        ),
        pytest.param(timedelta(days=730), timedelta(days=7), True, id="730 days: still weekly"),
        pytest.param(
            timedelta(days=730, minutes=1), timedelta(days=7), False, id="over 730 days: never"
        ),
    ],
)
def test_empty_month_tier_edges(ended_ago: timedelta, age: timedelta, expected: bool) -> None:
    period = month(2024, 10)
    now = period.end + ended_ago
    stored = chunk(period, 0, fetched_at=now - age)

    assert should_fetch(period, stored, now=now) is expected


def test_intervals_are_configurable() -> None:
    policy = FreshnessPolicy(
        recent_for=timedelta(days=1),
        refresh_recent=timedelta(minutes=5),
        refresh_old_empty=timedelta(days=1),
        empty_final_after=timedelta(days=3650),
    )
    recent = chunk(month(2026, 12), 100, fetched_at=NOW - timedelta(minutes=5))
    old_empty = chunk(month(2026, 3), 0, fetched_at=NOW - timedelta(hours=23))
    old_gap = chunk(month(2018, 1), 0, fetched_at=NOW - timedelta(days=1))

    assert policy.should_fetch(month(2026, 12), recent, data_from=DATA_FROM, now=NOW) is True
    assert policy.should_fetch(month(2026, 3), old_empty, data_from=DATA_FROM, now=NOW) is False
    assert policy.should_fetch(month(2018, 1), old_gap, data_from=DATA_FROM, now=NOW) is True


def test_a_chunk_for_another_month_is_a_bug() -> None:
    stored = chunk(month(2025, 2), 100, fetched_at=NOW)

    with pytest.raises(ValueError, match="month"):
        should_fetch(month(2025, 1), stored)


def test_now_must_be_utc() -> None:
    with pytest.raises(ValueError, match="now"):
        should_fetch(month(2025, 1), None, now=datetime(2026, 12, 11))  # noqa: DTZ001


def test_observations_of_the_chunks_station_and_month_match_it() -> None:
    readings = [observation(utc(2025, 1, 1)), observation(utc(2025, 1, 31, 23, 50))]

    chunk(month(2025, 1), 2, NOW).check_matches(readings)


@pytest.mark.parametrize(
    ("readings", "message"),
    [
        pytest.param([observation(utc(2025, 2, 1))], "outside", id="next month"),
        pytest.param([observation(utc(2024, 12, 31, 23, 50))], "outside", id="previous month"),
        pytest.param(
            [Observation("89070", utc(2025, 1, 1), None, None, None)], "station", id="other station"
        ),
        pytest.param([], "row_count", id="fewer readings than row_count"),
    ],
)
def test_observations_that_do_not_match_the_chunk_are_refused(
    readings: list[Observation], message: str
) -> None:
    expected_rows = len(readings) or 1

    with pytest.raises(ValueError, match=message):
        chunk(month(2025, 1), expected_rows, NOW).check_matches(readings)
