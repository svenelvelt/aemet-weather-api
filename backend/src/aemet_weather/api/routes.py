"""The API's routes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from aemet_weather.api.dependencies import Resources, get_resources
from aemet_weather.api.errors import PROBLEM_JSON
from aemet_weather.api.query import weather_query
from aemet_weather.api.schemas import (
    HealthOut,
    InvalidQueryOut,
    LoadingOut,
    ProblemOut,
    StationOut,
    WeatherOut,
    weather_out,
)
from aemet_weather.domain.models import Aggregation, Field
from aemet_weather.storage.connections import check_database

router = APIRouter(prefix="/api/v1")
health_router = APIRouter(prefix="/health", tags=["health"])

_TIME_FORMAT = "YYYY-MM-DDTHH:MM:SS, optionally with Z or ±HH:MM; without one it is Madrid time."


@router.get(
    "/weather",
    response_model=WeatherOut,
    response_model_exclude_unset=True,
    responses={
        422: {"model": InvalidQueryOut, "content": {PROBLEM_JSON: {}}},
        502: {"model": ProblemOut, "content": {PROBLEM_JSON: {}}},
        503: {"model": LoadingOut, "content": {PROBLEM_JSON: {}}},
    },
)
async def get_weather(
    response: Response,
    resources: Annotated[Resources, Depends(get_resources)],
    start: Annotated[str, Query(description=f"Inclusive. {_TIME_FORMAT}")],
    end: Annotated[str, Query(description=f"Exclusive. {_TIME_FORMAT}")],
    station: Annotated[list[str], Query(min_length=1, description="Repeat for several.")],
    aggregation: Aggregation = Aggregation.NONE,
    fields: Annotated[list[Field] | None, Query(description="Default: all.")] = None,
) -> WeatherOut:
    """Observations of the requested stations, raw or averaged in Europe/Madrid time.

    The header `X-Data-Stale: true` says some stored months could not be
    refreshed from AEMET.
    """
    query = weather_query(
        start=start,
        end=end,
        station_ids=station,
        aggregation=aggregation,
        fields=fields or [],
        settings=resources.settings,
    )
    report = await resources.service.weather(query)
    if report.stale:
        response.headers["X-Data-Stale"] = "true"
    return weather_out(query, report)


@router.get("/stations", response_model=list[StationOut])
async def get_stations(
    resources: Annotated[Resources, Depends(get_resources)],
) -> list[StationOut]:
    """The stations that can be asked for. Answered from configuration, without calling AEMET."""
    catalogue = resources.settings.station_catalogue()
    return [StationOut(id=station.id, name=station.name) for station in catalogue]


@health_router.get("/live", response_model=HealthOut)
async def live() -> HealthOut:
    """The process is up. Checks nothing else, so a slow database never restarts it."""
    return HealthOut(status="ok")


@health_router.get(
    "/ready",
    response_model=HealthOut,
    responses={503: {"model": ProblemOut, "content": {PROBLEM_JSON: {}}}},
)
async def ready(resources: Annotated[Resources, Depends(get_resources)]) -> HealthOut:
    """The database answers. Never calls AEMET, so probes spend no quota."""
    await check_database(resources.engine)
    return HealthOut(status="ready")
