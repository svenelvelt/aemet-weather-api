"""Logging for the whole process: one handler, every line tagged with its request id."""

import json
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Final, TextIO

from opentelemetry import trace

_NO_REQUEST: Final = "-"
_request_id: ContextVar[str] = ContextVar("request_id", default=_NO_REQUEST)

# `trace` is "trace=<id> " while a traced request is answered, empty otherwise.
_TEXT_FORMAT: Final = "%(asctime)s %(levelname)-8s %(name)s [%(request_id)s] %(trace)s%(message)s"
# httpx logs every request URL at INFO, including AEMET's signed datos links.
_QUIETER: Final = ("httpx", "httpcore")
# Uvicorn's loggers, so their lines get the same format and request id.
_UVICORN: Final = ("uvicorn", "uvicorn.error")
# Replaced by the request summary that the request middleware logs.
_UVICORN_ACCESS: Final = "uvicorn.access"


@contextmanager
def request_id_for_logs(request_id: str) -> Iterator[None]:
    """Tag every log line written inside the block with `request_id`."""
    token = _request_id.set(request_id)
    try:
        yield
    finally:
        _request_id.reset(token)


def configure_logging(*, level: str, json_lines: bool, stream: TextIO = sys.stderr) -> None:
    """Send every log line to `stream`, as JSON lines (for containers) or readable text.

    Call once at startup, after uvicorn has set up its own logging: this replaces it.
    """
    handler = logging.StreamHandler(stream)
    handler.addFilter(_add_context)
    handler.setFormatter(_formatter(json_lines=json_lines))

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)

    for name in _QUIETER:
        logging.getLogger(name).setLevel(logging.WARNING)
    for name in _UVICORN:
        _send_to_root(logging.getLogger(name))
    logging.getLogger(_UVICORN_ACCESS).disabled = True


def _add_context(record: logging.LogRecord) -> bool:
    """Tag the line with its request id and, when tracing, its trace and span ids."""
    trace_id, span_id = _trace_ids()
    record.request_id = _request_id.get()
    record.trace_id = trace_id
    record.span_id = span_id
    record.trace = "" if trace_id is None else f"trace={trace_id} "
    return True


def _trace_ids() -> tuple[str | None, str | None]:
    """The current trace and span ids, or none outside a traced request."""
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return None, None
    return trace.format_trace_id(context.trace_id), trace.format_span_id(context.span_id)


def _formatter(*, json_lines: bool) -> logging.Formatter:
    if json_lines:
        return JsonLinesFormatter()
    return logging.Formatter(_TEXT_FORMAT)


def _send_to_root(logger: logging.Logger) -> None:
    logger.handlers.clear()
    logger.propagate = True


class JsonLinesFormatter(logging.Formatter):
    """One JSON object per line, for log collectors to parse."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", _NO_REQUEST),
            "message": record.getMessage(),
        }
        trace_id = getattr(record, "trace_id", None)
        if trace_id is not None:
            entry["trace_id"] = trace_id
            entry["span_id"] = getattr(record, "span_id", None)
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)
