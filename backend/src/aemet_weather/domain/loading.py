"""Which months one request loads from the source, within its call budget."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from aemet_weather.domain.chunks import Chunk, FreshnessPolicy, may_have_data
from aemet_weather.domain.models import Station
from aemet_weather.domain.ranges import TimeRange, months


@dataclass(frozen=True, slots=True)
class MonthLoad:
    """One station month to fetch. `stored` is its current record, if any."""

    station_id: str
    month: TimeRange
    stored: Chunk | None

    @property
    def recheck(self) -> bool:
        """The month is stored already: on failure its stored data is served."""
        return self.stored is not None


@dataclass(frozen=True, slots=True)
class LoadPlan:
    """The months to load now, and what the budget left for later requests.

    Months never stored must be loaded before the request can answer; a
    recheck that has to wait only makes the answer stale. `months_needed`
    counts every station month the source can have, stored or not, so
    progress ("loaded 20 of 120") is measured against the same total on
    every retry of a request.
    """

    to_load: tuple[MonthLoad, ...]
    months_needed: int
    missing_deferred: int
    rechecks_deferred: int


def plan_loads(
    period: TimeRange,
    stations: Sequence[Station],
    stored: Mapping[str, Mapping[datetime, Chunk]],
    *,
    policy: FreshnessPolicy,
    now: datetime,
    budget: int,
) -> LoadPlan:
    """Choose the months due for a fetch, at most `budget` of them.

    `stored` holds each station's chunks by month start. Months never stored
    come first, so the budget is spent on what the caller is waiting for;
    rechecks get what is left. Within each group, stations keep their order
    and months go oldest first.
    """
    if budget < 1:
        raise ValueError(f"budget must be at least 1, got {budget}")

    due = _due_loads(period, stations, stored, policy=policy, now=now)
    missing = [load for load in due if not load.recheck]
    rechecks = [load for load in due if load.recheck]
    missing_now = missing[:budget]
    rechecks_now = rechecks[: budget - len(missing_now)]

    return LoadPlan(
        to_load=(*missing_now, *rechecks_now),
        months_needed=_months_needed(period, stations, now=now),
        missing_deferred=len(missing) - len(missing_now),
        rechecks_deferred=len(rechecks) - len(rechecks_now),
    )


def _due_loads(
    period: TimeRange,
    stations: Sequence[Station],
    stored: Mapping[str, Mapping[datetime, Chunk]],
    *,
    policy: FreshnessPolicy,
    now: datetime,
) -> list[MonthLoad]:
    """Every station month due for a fetch: stations in order, months oldest first."""
    due: list[MonthLoad] = []
    for station in stations:
        chunks = stored.get(station.id, {})
        for month in months(period):
            chunk = chunks.get(month.start)
            if policy.should_fetch(month, chunk, data_from=station.data_from, now=now):
                due.append(MonthLoad(station.id, month, chunk))
    return due


def _months_needed(period: TimeRange, stations: Sequence[Station], *, now: datetime) -> int:
    """Every station month the source can have, stored or not."""
    needed = 0
    for station in stations:
        for month in months(period):
            if may_have_data(month, data_from=station.data_from, now=now):
                needed += 1
    return needed
