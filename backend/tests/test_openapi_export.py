import json
import sys
from pathlib import Path

import pytest

from aemet_weather.openapi_export import main, openapi_document


def test_the_document_describes_the_weather_and_stations_endpoints() -> None:
    document = json.loads(openapi_document())

    assert "/api/v1/weather" in document["paths"]
    assert "/api/v1/stations" in document["paths"]


def test_the_document_needs_no_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("AEMET_API_KEY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.chdir(tmp_path)  # no .env file here either

    document = json.loads(openapi_document())

    assert document["info"]["title"] == "AEMET Antarctic weather"


def test_the_document_ends_with_a_newline() -> None:
    # Otherwise the end-of-file pre-commit hook rewrites the committed copy, and CI's
    # check that the front end's types match the API fails on a clean checkout.
    assert openapi_document().endswith("}\n")


def test_the_command_writes_the_document_to_the_given_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "openapi.json"
    monkeypatch.setattr(sys, "argv", ["export-openapi", str(target)])

    main()

    assert target.read_text(encoding="utf-8") == openapi_document()


def test_operations_are_named_after_their_route_functions() -> None:
    document = json.loads(openapi_document())

    operation_ids = {
        path: operation["operationId"]
        for path, methods in document["paths"].items()
        for operation in methods.values()
    }
    assert operation_ids == {
        "/api/v1/weather": "get_weather",
        "/api/v1/stations": "get_stations",
        "/health/live": "check_live",
        "/health/ready": "check_ready",
    }
