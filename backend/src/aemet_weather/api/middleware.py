"""Per-request context: a request id on every log line and response, and a summary line."""

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Final

from fastapi import FastAPI, Request, Response

from aemet_weather.api.errors import internal_error
from aemet_weather.logs import request_id_for_logs

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER: Final = "X-Request-ID"
# A caller's id is reused only if it is short and plain, so it can't forge log lines.
_SAFE_REQUEST_ID: Final = re.compile(r"[A-Za-z0-9._-]{1,64}")

type CallNext = Callable[[Request], Awaitable[Response]]


def add_request_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context(request: Request, call_next: CallNext) -> Response:
        request_id = _request_id_of(request)
        with request_id_for_logs(request_id):
            response = await _respond_logged(request, call_next)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response


def _request_id_of(request: Request) -> str:
    """The caller's X-Request-ID, so their logs and ours match; otherwise a new one."""
    given = request.headers.get(REQUEST_ID_HEADER, "")
    if _SAFE_REQUEST_ID.fullmatch(given):
        return given
    return uuid.uuid4().hex


async def _respond_logged(request: Request, call_next: CallNext) -> Response:
    """The app's response, or a 500 for a bug; either way one summary line is logged."""
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        # Answered here rather than by an exception handler, which would run
        # outside this middleware and so without the request id.
        logger.exception("unexpected error answering %s %s", request.method, request.url.path)
        response = internal_error()

    elapsed_ms = (time.perf_counter() - started) * 1000
    logger.info(
        "%s %s -> %d in %.0f ms",
        request.method,
        _path_and_query(request),
        response.status_code,
        elapsed_ms,
    )
    return response


def _path_and_query(request: Request) -> str:
    query = request.url.query
    if not query:
        return request.url.path
    return f"{request.url.path}?{query}"
