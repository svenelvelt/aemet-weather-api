"""The process's logging: format, request id, and which loggers are quieted."""

import io
import json
import logging

import pytest
from opentelemetry.sdk.trace import TracerProvider

from aemet_weather.logs import configure_logging, request_id_for_logs

logger = logging.getLogger("aemet_weather.test")


def test_text_lines_carry_level_logger_request_id_and_message(log_output: io.StringIO) -> None:
    with request_id_for_logs("abc123"):
        logger.info("stored %d readings", 144)

    line = log_output.getvalue()
    assert "INFO" in line
    assert "aemet_weather.test [abc123] stored 144 readings" in line


def test_lines_outside_a_request_have_no_request_id(log_output: io.StringIO) -> None:
    logger.info("starting")

    assert "[-] starting" in log_output.getvalue()


@pytest.mark.usefixtures("restored_logging")
def test_json_lines_are_one_object_per_line_with_the_request_id() -> None:
    output = io.StringIO()
    configure_logging(level="INFO", json_lines=True, stream=output)

    with request_id_for_logs("abc123"):
        logger.warning("quota low: %d left", 2)

    entry = json.loads(output.getvalue())
    assert entry["level"] == "WARNING"
    assert entry["logger"] == "aemet_weather.test"
    assert entry["request_id"] == "abc123"
    assert entry["message"] == "quota low: 2 left"
    assert entry["time"].endswith("+00:00")


def fail() -> None:
    raise ValueError("boom")


@pytest.mark.usefixtures("restored_logging")
def test_json_lines_include_the_traceback_of_an_error() -> None:
    output = io.StringIO()
    configure_logging(level="INFO", json_lines=True, stream=output)

    try:
        fail()
    except ValueError:
        logger.exception("failed")

    entry = json.loads(output.getvalue())
    assert "ValueError: boom" in entry["exception"]


def test_the_level_drops_quieter_lines(restored_logging: None) -> None:
    output = io.StringIO()
    configure_logging(level="WARNING", json_lines=False, stream=output)

    logger.info("routine")
    logger.warning("worth seeing")

    assert "routine" not in output.getvalue()
    assert "worth seeing" in output.getvalue()


def test_httpx_request_lines_are_not_logged(log_output: io.StringIO) -> None:
    # httpx logs each request URL at INFO, and AEMET's datos links are signed.
    logging.getLogger("httpx").info("HTTP Request: GET https://datos.example/signed")
    logging.getLogger("httpcore.http11").debug("send_request_headers.started")
    logging.getLogger("httpx").warning("worth seeing")

    assert "signed" not in log_output.getvalue()
    assert "send_request_headers" not in log_output.getvalue()
    assert "worth seeing" in log_output.getvalue()


@pytest.mark.usefixtures("restored_logging")
def test_uvicorn_lines_get_the_same_format_and_its_access_log_is_off() -> None:
    # As uvicorn sets itself up before calling the app factory: own handler, not propagated.
    uvicorns_own = io.StringIO()
    uvicorn = logging.getLogger("uvicorn.error")
    uvicorn.addHandler(logging.StreamHandler(uvicorns_own))
    uvicorn.propagate = False
    output = io.StringIO()
    configure_logging(level="INFO", json_lines=False, stream=output)

    with request_id_for_logs("abc123"):
        uvicorn.info("Application startup complete.")
        logging.getLogger("uvicorn.access").info("GET /api/v1/weather 200")

    assert "uvicorn.error [abc123] Application startup complete." in output.getvalue()
    assert uvicorns_own.getvalue() == ""
    assert "GET /api/v1/weather 200" not in output.getvalue()


def test_the_request_id_is_cleared_after_the_block(log_output: io.StringIO) -> None:
    with request_id_for_logs("abc123"):
        pass
    logger.info("later")

    assert "[-] later" in log_output.getvalue()


def test_lines_inside_a_trace_carry_its_ids(restored_logging: None) -> None:
    output = io.StringIO()
    configure_logging(level="INFO", json_lines=True, stream=output)
    tracer = TracerProvider().get_tracer("test")

    with tracer.start_as_current_span("request") as span:
        logger.info("inside")
    logger.info("outside")

    inside, outside = (json.loads(line) for line in output.getvalue().splitlines())
    context = span.get_span_context()
    assert inside["trace_id"] == f"{context.trace_id:032x}"
    assert inside["span_id"] == f"{context.span_id:016x}"
    assert "trace_id" not in outside


def test_text_lines_inside_a_trace_show_its_id(log_output: io.StringIO) -> None:
    tracer = TracerProvider().get_tracer("test")

    with tracer.start_as_current_span("request") as span:
        logger.info("inside")

    trace_id = f"{span.get_span_context().trace_id:032x}"
    assert f"[-] trace={trace_id} inside" in log_output.getvalue()
