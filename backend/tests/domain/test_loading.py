from collections.abc import Mapping
from datetime import date, datetime, timedelta

import pytest

from aemet_weather.domain.chunks import Chunk, FreshnessPolicy
from aemet_weather.domain.loading import LoadPlan, plan_loads
from aemet_weather.domain.models import Station
from aemet_weather.domain.ranges import TimeRange
from tests.builders import utc

NOW = utc(2026, 12, 11, 12)
JCI = Station("89064", "Juan Carlos I", date(1988, 1, 1))
GDC = Station("89070", "Gabriel de Castilla", date(2005, 1, 1))
LONG_AGO = NOW - timedelta(days=365)

# Three months that ended over 30 days but under two years ago, and the
# months up to now (November is recent, December is the current month).
OLD_MONTHS = TimeRange(utc(2025, 3, 1), utc(2025, 6, 1))
UP_TO_NOW = TimeRange(utc(2026, 11, 1), utc(2026, 12, 11, 12))


def stored(station: Station, month_start: datetime, row_count: int, fetched_at: datetime) -> Chunk:
    return Chunk(station.id, month_start, row_count, fetched_at)


def plan(
    period: TimeRange,
    stations: list[Station],
    chunks: Mapping[str, Mapping[datetime, Chunk]] | None = None,
    budget: int = 10,
) -> LoadPlan:
    return plan_loads(
        period, stations, chunks or {}, policy=FreshnessPolicy(), now=NOW, budget=budget
    )


def loads(result: LoadPlan) -> list[tuple[str, datetime, bool]]:
    return [(m.station_id, m.month.start, m.recheck) for m in result.to_load]


def test_nothing_stored_loads_every_month_oldest_first_station_by_station() -> None:
    result = plan(TimeRange(utc(2025, 1, 15), utc(2025, 3, 1)), [GDC, JCI])

    assert loads(result) == [
        ("89070", utc(2025, 1, 1), False),
        ("89070", utc(2025, 2, 1), False),
        ("89064", utc(2025, 1, 1), False),
        ("89064", utc(2025, 2, 1), False),
    ]
    assert (result.months_needed, result.missing_deferred, result.rechecks_deferred) == (4, 0, 0)


def test_months_before_the_stations_first_data_are_left_out() -> None:
    result = plan(TimeRange(utc(2004, 12, 1), utc(2005, 2, 1)), [GDC])

    assert [m.month.start for m in result.to_load] == [utc(2005, 1, 1)]
    assert result.months_needed == 1


def test_months_in_the_future_are_left_out() -> None:
    result = plan(TimeRange(utc(2026, 12, 1), utc(2027, 3, 1)), [JCI])

    assert [m.month.start for m in result.to_load] == [utc(2026, 12, 1)]
    assert result.months_needed == 1


def test_months_stored_and_still_fresh_are_left_out() -> None:
    chunks = {JCI.id: {utc(2024, 12, 1): stored(JCI, utc(2024, 12, 1), 4464, LONG_AGO)}}

    result = plan(TimeRange(utc(2024, 12, 1), utc(2025, 2, 1)), [JCI], chunks)

    assert [m.month.start for m in result.to_load] == [utc(2025, 1, 1)]
    assert result.months_needed == 2


def test_rechecks_come_after_every_month_never_stored() -> None:
    old_empty = stored(JCI, utc(2025, 3, 1), 0, LONG_AGO)
    chunks = {JCI.id: {utc(2025, 3, 1): old_empty}}

    result = plan(OLD_MONTHS, [JCI, GDC], chunks)

    assert loads(result) == [
        ("89064", utc(2025, 4, 1), False),
        ("89064", utc(2025, 5, 1), False),
        ("89070", utc(2025, 3, 1), False),
        ("89070", utc(2025, 4, 1), False),
        ("89070", utc(2025, 5, 1), False),
        ("89064", utc(2025, 3, 1), True),
    ]
    assert result.to_load[-1].stored == old_empty


def test_the_budget_goes_to_months_never_stored_first() -> None:
    recent = stored(JCI, utc(2026, 11, 1), 4000, NOW - timedelta(hours=7))
    chunks = {JCI.id: {utc(2026, 11, 1): recent}}

    result = plan(UP_TO_NOW, [JCI, GDC], chunks, budget=2)

    assert loads(result) == [("89064", utc(2026, 12, 1), False), ("89070", utc(2026, 11, 1), False)]
    assert (result.months_needed, result.missing_deferred, result.rechecks_deferred) == (4, 1, 1)


def test_rechecks_use_what_is_left_of_the_budget() -> None:
    recent = stored(JCI, utc(2026, 11, 1), 4000, NOW - timedelta(hours=7))
    chunks = {JCI.id: {utc(2026, 11, 1): recent}}

    result = plan(UP_TO_NOW, [JCI], chunks, budget=2)

    assert loads(result) == [("89064", utc(2026, 12, 1), False), ("89064", utc(2026, 11, 1), True)]
    assert (result.months_needed, result.missing_deferred, result.rechecks_deferred) == (2, 0, 0)


def test_a_budget_below_one_is_refused() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        plan(OLD_MONTHS, [JCI], budget=0)


@pytest.mark.parametrize("budget", range(1, 8))
def test_every_budget_loads_what_it_can_and_counts_the_rest(budget: int) -> None:
    # Six months due: four never stored, two rechecks.
    chunks = {
        JCI.id: {
            utc(2025, 3, 1): stored(JCI, utc(2025, 3, 1), 0, LONG_AGO),
            utc(2025, 4, 1): stored(JCI, utc(2025, 4, 1), 0, LONG_AGO),
        }
    }

    result = plan(OLD_MONTHS, [JCI, GDC], chunks, budget=budget)

    rechecks = [m.recheck for m in result.to_load]
    assert len(result.to_load) == min(budget, 6)
    assert rechecks == sorted(rechecks)  # every never-stored month before any recheck
    assert rechecks.count(False) + result.missing_deferred == 4
    assert result.months_needed == 6
    assert rechecks.count(True) + result.rechecks_deferred == 2


def test_a_retry_continues_where_the_last_request_stopped_against_the_same_total() -> None:
    first = plan(OLD_MONTHS, [JCI, GDC], budget=4)
    chunks: dict[str, dict[datetime, Chunk]] = {JCI.id: {}, GDC.id: {}}
    for load in first.to_load:
        chunks[load.station_id][load.month.start] = Chunk(
            load.station_id, load.month.start, 4464, NOW
        )

    retry = plan(OLD_MONTHS, [JCI, GDC], chunks, budget=4)

    assert loads(retry) == [("89070", utc(2025, 4, 1), False), ("89070", utc(2025, 5, 1), False)]
    assert first.months_needed == retry.months_needed == 6
    assert (first.missing_deferred, retry.missing_deferred) == (2, 0)
