"""Turning a request's query parameters into a WeatherQuery, or into the reasons it can't be one."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from aemet_weather.domain.models import Aggregation, Field, Station, resolve_fields
from aemet_weather.domain.ranges import TimeRange
from aemet_weather.domain.time_rules import (
    InvalidDatetimeError,
    parse_instant,
    wall_clock_between,
)
from aemet_weather.service import WeatherQuery
from aemet_weather.settings import Settings


@dataclass(frozen=True, slots=True)
class QueryProblem:
    """What is wrong with one query parameter."""

    param: str
    message: str


class InvalidQueryError(Exception):
    """The query can't be answered; `problems` says why, one entry per parameter."""

    def __init__(self, problems: Sequence[QueryProblem]) -> None:
        super().__init__("; ".join(f"{p.param}: {p.message}" for p in problems))
        self.problems = tuple(problems)


def weather_query(
    *,
    start: str,
    end: str,
    station_ids: Sequence[str],
    aggregation: Aggregation,
    fields: Sequence[Field],
    settings: Settings,
) -> WeatherQuery:
    """Check every parameter and build the query; report all problems together.

    Raises InvalidQueryError listing each parameter that is wrong.
    """
    problems: list[QueryProblem] = []
    first = _instant("start", start, problems)
    last = _instant("end", end, problems)
    stations = _stations(station_ids, settings.station_catalogue(), problems)
    period = None
    if first is not None and last is not None:
        period = _period(first, last, _longest_range(aggregation, settings), problems)

    if problems or period is None:
        raise InvalidQueryError(problems)
    return WeatherQuery(period, stations, aggregation, resolve_fields(fields))


def _instant(param: str, text: str, problems: list[QueryProblem]) -> datetime | None:
    try:
        return parse_instant(text)
    except InvalidDatetimeError as error:
        problems.append(QueryProblem(param, str(error)))
        return None


def _stations(
    station_ids: Sequence[str], catalogue: Sequence[Station], problems: list[QueryProblem]
) -> tuple[Station, ...]:
    """The requested stations in request order, each once."""
    known = {station.id: station for station in catalogue}
    unknown = [station_id for station_id in station_ids if station_id not in known]
    if unknown:
        offered = ", ".join(known)
        problems.append(QueryProblem("station", f"unknown {unknown}; known: {offered}"))
        return ()

    requested = dict.fromkeys(station_ids)  # drops repeats, keeps the order
    return tuple(known[station_id] for station_id in requested)


def _longest_range(aggregation: Aggregation, settings: Settings) -> timedelta:
    if aggregation is Aggregation.NONE:
        return timedelta(days=settings.max_range_days_raw)
    return timedelta(days=settings.max_range_days_aggregated)


def _period(
    first: datetime, last: datetime, longest: timedelta, problems: list[QueryProblem]
) -> TimeRange | None:
    if first >= last:
        problems.append(QueryProblem("end", "must be after start"))
        return None
    # Counted in Madrid calendar days, like the buckets, so a whole month of
    # 31 days fits even when one of its days has 25 hours.
    if wall_clock_between(first, last) > longest:
        message = f"the range may be at most {longest.days} days for this aggregation"
        problems.append(QueryProblem("end", message))
        return None
    return TimeRange(first, last)
