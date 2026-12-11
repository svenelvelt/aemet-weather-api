"""Grouping observations into Europe/Madrid buckets and averaging each bucket."""

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from operator import attrgetter
from typing import Final, assert_never

import pandas as pd

from aemet_weather.domain.models import Aggregation, Field, Observation
from aemet_weather.domain.ranges import TimeRange
from aemet_weather.domain.time_rules import MADRID, to_local

_ONE_HOUR: Final = timedelta(hours=1)
_DECIMALS: Final = 2


@dataclass(frozen=True, slots=True)
class DataPoint:
    """One row of a station's series: a Europe/Madrid time and the requested values.

    For aggregated series `at` is the bucket's start; for `none` it is the
    observation time.
    """

    at: datetime
    values: Mapping[Field, float | None]


def aggregate(
    observations: Iterable[Observation],
    period: TimeRange,
    aggregation: Aggregation,
    fields: Sequence[Field],
) -> list[DataPoint]:
    """Build one station's series over `period`.

    Aggregated series contain every bucket that overlaps the period, including
    empty ones, so gaps stay visible. Edge buckets may be partial and are still
    labelled with their start. Means ignore missing values and are rounded to
    two decimals; raw values are passed through as they are.
    """
    selected = sorted(period.select(observations), key=attrgetter("observed_at"))
    match aggregation:
        case Aggregation.NONE:
            return [
                DataPoint(to_local(o.observed_at), {field: o.value(field) for field in fields})
                for o in selected
            ]
        case Aggregation.HOURLY:
            starts = _hour_starts(period)
        case Aggregation.DAILY:
            starts = _midnights(_local_date(period.start), _next_day, period.end)
        case Aggregation.MONTHLY:
            starts = _midnights(_local_date(period.start).replace(day=1), _next_month, period.end)
        case _:
            assert_never(aggregation)
    return _bucket_means(selected, starts, fields)


def _hour_starts(period: TimeRange) -> list[datetime]:
    # Madrid's offsets are whole hours, so every local hour is a UTC hour. Stepping
    # in UTC also gives both 02:00 hours on the day clocks go back and none on the
    # day they go forward. (Adding an hour to a Madrid time would step wall time.)
    first = period.start.replace(minute=0, second=0, microsecond=0)
    count = math.ceil((period.end - first) / _ONE_HOUR)
    return [to_local(first + i * _ONE_HOUR) for i in range(count)]


def _midnights(first: date, step: Callable[[date], date], end: datetime) -> list[datetime]:
    """Local midnights from `first`, advanced by `step`, while before `end`.

    Midnight exists exactly once on every Madrid day (clocks change at 02:00 and
    03:00), so attaching the zone to a local midnight is never ambiguous.
    """
    starts: list[datetime] = []
    day = first
    while _midnight(day) < end:
        starts.append(_midnight(day))
        day = step(day)
    return starts


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=MADRID)


def _local_date(instant: datetime) -> date:
    return to_local(instant).date()


def _next_day(day: date) -> date:
    return day + timedelta(days=1)


def _next_month(day: date) -> date:
    return date(day.year + day.month // 12, day.month % 12 + 1, 1)


def _bucket_means(
    observations: Sequence[Observation], starts: Sequence[datetime], fields: Sequence[Field]
) -> list[DataPoint]:
    """Average each field per bucket. `observations` must lie within the buckets."""
    columns = {}
    for field in fields:
        columns[field] = [o.value(field) for o in observations]
    values = pd.DataFrame(columns, dtype="float64")

    bucket_starts = pd.DatetimeIndex([start.astimezone(UTC) for start in starts], tz=UTC)
    observed_at = pd.DatetimeIndex([o.observed_at for o in observations], tz=UTC)
    # Each observation belongs to the last bucket starting at or before it.
    bucket = bucket_starts.searchsorted(observed_at, side="right") - 1
    # Buckets without observations get a row of NaN, so gaps stay visible.
    means = values.groupby(bucket).mean().reindex(range(len(starts)))

    points = []
    for start, row in zip(starts, means.to_numpy(), strict=True):
        points.append(_point(start, fields, row.tolist()))
    return points


def _point(start: datetime, fields: Sequence[Field], means: Sequence[float]) -> DataPoint:
    values = {}
    for field, mean in zip(fields, means, strict=True):
        values[field] = _rounded(mean)
    return DataPoint(start, values)


def _rounded(mean: float) -> float | None:
    if math.isnan(mean):
        return None
    rounded = round(float(mean), _DECIMALS)
    if rounded == 0:
        return 0.0  # a small negative mean rounds to -0.0, which would print as "-0.0"
    return rounded
