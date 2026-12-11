"""How errors look over HTTP: RFC 9457 problem details (`application/problem+json`)."""

from collections.abc import Mapping, Sequence
from typing import Any, Final

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from aemet_weather.api.query import InvalidQueryError, QueryProblem
from aemet_weather.api.schemas import InvalidQueryOut, QueryProblemOut

PROBLEM_JSON: Final = "application/problem+json"
_UNPROCESSABLE: Final = 422


def add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(InvalidQueryError)
    async def invalid_query(request: Request, error: InvalidQueryError) -> JSONResponse:
        return _invalid(error.problems)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        """FastAPI's own checks (missing or unknown values), in the same shape as ours."""
        problems = [_problem_from(detail) for detail in error.errors()]
        return _invalid(problems)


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
        title="Invalid request",
        status=_UNPROCESSABLE,
        detail=f"Check these query parameters: {params}.",
        errors=[QueryProblemOut(param=p.param, message=p.message) for p in problems],
    )
    return JSONResponse(body.model_dump(), status_code=_UNPROCESSABLE, media_type=PROBLEM_JSON)
