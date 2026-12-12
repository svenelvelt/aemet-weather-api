"""How errors look over HTTP: RFC 9457 problem details (`application/problem+json`)."""

import logging
import math
from collections.abc import Callable, Coroutine, Mapping, Sequence
from datetime import timedelta
from http import HTTPStatus
from typing import Any, Final

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException

from aemet_weather.api.query import InvalidQueryError, QueryProblem
from aemet_weather.api.schemas import (
    InvalidQueryOut,
    LoadingOut,
    PlainProblemType,
    ProblemDetails,
    ProblemOut,
    QueryProblemOut,
)
from aemet_weather.ports import StoreUnavailableError
from aemet_weather.service import (
    InvalidUpstreamResponseError,
    LoadingInProgressError,
    UpstreamUnavailableError,
)

logger = logging.getLogger(__name__)

PROBLEM_JSON: Final = "application/problem+json"
# A database outage is usually a restart or a failover: worth trying again soon.
_STORE_RETRY_AFTER: Final = timedelta(seconds=10)


async def _on_http_error(request: Request, error: HTTPException) -> JSONResponse:
    """FastAPI's own answers, such as 404 for an unknown path, as problem details too."""
    return _plain_http_error(request, error)


async def _on_invalid_query(request: Request, error: InvalidQueryError) -> JSONResponse:
    return _invalid(error.problems)


async def _on_invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
    """FastAPI's own checks (missing or unknown values), in the same shape as ours."""
    problems = [_problem_from(detail) for detail in error.errors()]
    return _invalid(problems)


async def _on_loading(request: Request, error: LoadingInProgressError) -> JSONResponse:
    return _loading(error)


async def _on_source_unavailable(request: Request, error: UpstreamUnavailableError) -> JSONResponse:
    detail = f"AEMET did not answer or refused the call; {_retry(error.retry_after)}."
    body = _body(
        "/problems/source-unavailable",
        HTTPStatus.SERVICE_UNAVAILABLE,
        "AEMET is unavailable",
        detail,
    )
    return _respond(body, retry_after=error.retry_after)


async def _on_invalid_source_answer(
    request: Request, error: InvalidUpstreamResponseError
) -> JSONResponse:
    detail = "Some of the requested data could not be loaded; the error has been logged."
    body = _body(
        "/problems/source-invalid-answer",
        HTTPStatus.BAD_GATEWAY,
        "AEMET sent an answer that could not be used",
        detail,
    )
    return _respond(body)


async def _on_store_unavailable(request: Request, error: StoreUnavailableError) -> JSONResponse:
    logger.error("answering 503: %s", error)
    detail = f"The stored data can't be read right now; {_retry(_STORE_RETRY_AFTER)}."
    body = _body(
        "/problems/store-unavailable",
        HTTPStatus.SERVICE_UNAVAILABLE,
        "The database is unavailable",
        detail,
    )
    return _respond(body, retry_after=_STORE_RETRY_AFTER)


type ErrorHandler = Callable[[Request, Any], Coroutine[Any, Any, Response]]

# Which error gets which answer; the app factory passes this to FastAPI(exception_handlers=...).
ERROR_HANDLERS: Final[dict[int | type[Exception], ErrorHandler]] = {
    HTTPException: _on_http_error,
    InvalidQueryError: _on_invalid_query,
    RequestValidationError: _on_invalid_request,
    LoadingInProgressError: _on_loading,
    UpstreamUnavailableError: _on_source_unavailable,
    InvalidUpstreamResponseError: _on_invalid_source_answer,
    StoreUnavailableError: _on_store_unavailable,
}


def internal_error() -> JSONResponse:
    """The answer to a bug: no internals, which are logged with the request id instead."""
    detail = "Something went wrong on our side; quote the X-Request-ID header when reporting it."
    body = _body(
        "/problems/internal-error",
        HTTPStatus.INTERNAL_SERVER_ERROR,
        "Internal server error",
        detail,
    )
    return _respond(body)


def _plain_http_error(request: Request, error: HTTPException) -> JSONResponse:
    """`about:blank`: the status says it all (RFC 9457). Keeps headers such as 405's `Allow`."""
    title = HTTPStatus(error.status_code).phrase
    detail = _http_error_detail(request, error)
    body = ProblemOut(type="about:blank", title=title, status=error.status_code, detail=detail)
    response = _respond(body)
    response.headers.update(error.headers or {})
    return response


def _http_error_detail(request: Request, error: HTTPException) -> str:
    """Name the path or method for the common cases; Starlette's own text repeats the title."""
    path = request.url.path
    if error.status_code == HTTPStatus.NOT_FOUND:
        return f"Nothing is found at {path}."
    if error.status_code == HTTPStatus.METHOD_NOT_ALLOWED:
        return f"{request.method} is not allowed on {path}; see the Allow header."
    return error.detail


def _problem_from(detail: Mapping[str, Any]) -> QueryProblem:
    """A FastAPI error as ours. Its location is ("query", parameter name, …);
    for a list parameter the item's index follows the name.
    """
    location = detail["loc"]
    param = str(location[1])
    return QueryProblem(param, str(detail["msg"]))


def _invalid(problems: Sequence[QueryProblem]) -> JSONResponse:
    params = ", ".join(problem.param for problem in problems)
    body = InvalidQueryOut(
        type="/problems/invalid-query",
        title="Invalid request",
        status=HTTPStatus.UNPROCESSABLE_ENTITY,
        detail=f"Check these query parameters: {params}.",
        errors=[QueryProblemOut(param=p.param, message=p.message) for p in problems],
    )
    return _respond(body)


def _loading(error: LoadingInProgressError) -> JSONResponse:
    retry = _retry(error.retry_after)
    detail = f"Loaded {error.months_loaded} of {error.months_total} months; {retry}."
    body = LoadingOut(
        type="/problems/loading",
        title="Data is being loaded from AEMET",
        status=HTTPStatus.SERVICE_UNAVAILABLE,
        detail=detail,
        months_loaded=error.months_loaded,
        months_total=error.months_total,
    )
    return _respond(body, retry_after=error.retry_after)


def _body(
    problem_type: PlainProblemType, status: HTTPStatus, title: str, detail: str
) -> ProblemOut:
    return ProblemOut(type=problem_type, title=title, status=status, detail=detail)


def _respond(body: ProblemDetails, *, retry_after: timedelta | None = None) -> JSONResponse:
    headers = {}
    if retry_after is not None:
        headers["Retry-After"] = str(_whole_seconds(retry_after))
    return JSONResponse(
        body.model_dump(), status_code=body.status, headers=headers, media_type=PROBLEM_JSON
    )


def _retry(wait: timedelta) -> str:
    return f"retry after {_whole_seconds(wait)} s"


def _whole_seconds(wait: timedelta) -> int:
    """Retry-After takes whole seconds; round up, so a retry never comes too early."""
    return max(1, math.ceil(wait.total_seconds()))
