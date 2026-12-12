"""The JSON shapes the API answers with."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from aemet_weather.domain.aggregation import DataPoint
from aemet_weather.domain.models import Aggregation, Field
from aemet_weather.domain.time_rules import MADRID, to_local
from aemet_weather.service import StationSeries, WeatherQuery, WeatherReport


class DataPointOut(BaseModel):
    """One row of a series. Only the requested fields are present; a missing reading is null."""

    model_config = ConfigDict(extra="forbid")

    datetime: datetime
    temperature: float | None = None
    pressure: float | None = None
    wind_speed: float | None = None


class StationResultOut(BaseModel):
    station_id: str
    station: str
    data: list[DataPointOut]


class WeatherOut(BaseModel):
    """The answer to GET /api/v1/weather. Times are Europe/Madrid, with their offset."""

    aggregation: Aggregation
    timezone: str
    start: datetime
    end: datetime
    fields: list[Field]
    results: list[StationResultOut]


def weather_out(query: WeatherQuery, report: WeatherReport) -> WeatherOut:
    results = [_station_result(series) for series in report.series]
    return WeatherOut(
        aggregation=query.aggregation,
        timezone=MADRID.key,
        start=to_local(query.period.start),
        end=to_local(query.period.end),
        fields=list(query.fields),
        results=results,
    )


def _station_result(series: StationSeries) -> StationResultOut:
    data = [_data_point(point) for point in series.points]
    return StationResultOut(station_id=series.station_id, station=series.station_name, data=data)


def _data_point(point: DataPoint) -> DataPointOut:
    # Setting only the requested fields lets the response leave the others out.
    values = {field.value: value for field, value in point.values.items()}
    return DataPointOut(datetime=point.at, **values)


# Each kind of problem has its own `type` (RFC 9457), so clients can tell them apart
# without reading `title` or `detail`, which are written for people. The types are
# identifiers; the README's table of errors explains each one.
PlainProblemType = Literal[
    "/problems/source-unavailable",
    "/problems/source-invalid-answer",
    "/problems/store-unavailable",
    "/problems/internal-error",
    "about:blank",  # nothing to add to the HTTP status, such as 404 for an unknown path
]


class ProblemDetails(BaseModel):
    """The members every error answer has (RFC 9457 problem details)."""

    type: str
    title: str
    status: int
    detail: str


class ProblemOut(ProblemDetails):
    """An error answer with nothing to add to the problem details."""

    type: PlainProblemType


class QueryProblemOut(BaseModel):
    param: str
    message: str


class InvalidQueryOut(ProblemDetails):
    """The query is invalid; `errors` names each wrong parameter."""

    type: Literal["/problems/invalid-query"]
    errors: list[QueryProblemOut]


class LoadingOut(ProblemDetails):
    """Months are still loading from AEMET; retrying the same request continues."""

    type: Literal["/problems/loading"]
    months_loaded: int
    months_total: int


class StationOut(BaseModel):
    id: str
    name: str


class HealthOut(BaseModel):
    status: str
