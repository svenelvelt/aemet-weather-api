"""The API's routes."""

from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, Query, Response
from fastapi.routing import APIRoute

from aemet_weather.api.dependencies import Resources, get_resources
from aemet_weather.api.errors import PROBLEM_JSON
from aemet_weather.api.query import weather_query
from aemet_weather.api.schemas import (
    HealthOut,
    InvalidQueryOut,
    LoadingOut,
    ProblemDetails,
    ProblemOut,
    StationOut,
    WeatherOut,
    weather_out,
)
from aemet_weather.domain.models import Aggregation, Field
from aemet_weather.storage.connections import check_database

router = APIRouter(prefix="/api/v1")
health_router = APIRouter(prefix="/health", tags=["health"])

_TIME_FORMAT: Final = (
    "YYYY-MM-DDTHH:MM:SS, optionally with Z or ±HH:MM; without one it is Madrid time."
)


def operation_id(route: APIRoute) -> str:
    """Name each operation in the OpenAPI document after its route function, e.g. `get_weather`.

    FastAPI's default adds the path and method (`get_weather_api_v1_weather_get`),
    which makes the frontend's generated type names long and hard to read.
    """
    return route.name


def _problem(model: type[ProblemDetails]) -> dict[str, Any]:
    """Document an error answer: `model`, sent as problem details (`application/problem+json`).

    Given only `model`, FastAPI files its schema under `application/json` alone, so
    tools reading the document find no schema for the media type errors really use.
    """
    return {"model": model, "content": {PROBLEM_JSON: {"schema": _reference(model)}}}


def _reference(model: type[ProblemDetails]) -> dict[str, str]:
    return {"$ref": f"#/components/schemas/{model.__name__}"}


# A 503 reports progress while months are loaded from AEMET; when AEMET or the
# database is down it is a plain problem, with no progress to report.
_LOADING_OR_UNAVAILABLE: Final = {
    "model": LoadingOut | ProblemOut,
    "content": {
        PROBLEM_JSON: {"schema": {"anyOf": [_reference(LoadingOut), _reference(ProblemOut)]}}
    },
}


@router.get(
    "/weather",
    response_model=WeatherOut,
    response_model_exclude_unset=True,
    responses={
        422: _problem(InvalidQueryOut),
        502: _problem(ProblemOut),
        503: _LOADING_OR_UNAVAILABLE,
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
    rechecked with AEMET.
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
async def check_live() -> HealthOut:
    """The process is up. Checks nothing else, so a slow database never restarts it."""
    return HealthOut(status="ok")


@health_router.get(
    "/ready",
    response_model=HealthOut,
    responses={503: _problem(ProblemOut)},
)
async def check_ready(resources: Annotated[Resources, Depends(get_resources)]) -> HealthOut:
    """The database answers. Never calls AEMET, so probes spend no quota."""
    await check_database(resources.engine)
    return HealthOut(status="ready")
