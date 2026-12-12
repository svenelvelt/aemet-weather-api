"""Write the API's OpenAPI document; the front end generates its types from it.

Run it from `backend/` with `uv run export-openapi ../frontend/openapi.json`.
"""

import argparse
import json
from pathlib import Path

from pydantic import SecretStr

from aemet_weather.main import create_app
from aemet_weather.settings import Settings


def openapi_document() -> str:
    """The OpenAPI document as JSON text, ending with a newline.

    The app is never started, so its settings are placeholders: no API key,
    database or `.env` file is needed.
    """
    settings = Settings(
        aemet_api_key=SecretStr("unused"),
        database_url=SecretStr("postgresql+asyncpg://unused"),
        _env_file=None,
    )
    app = create_app(settings)
    schema = app.openapi()
    text = json.dumps(schema, indent=2, ensure_ascii=False)
    return text + "\n"


def main() -> None:
    """Write the document to the file named on the command line."""
    parser = argparse.ArgumentParser(description="Write the API's OpenAPI document.")
    parser.add_argument("target", type=Path, help="the JSON file to write")
    arguments = parser.parse_args()

    document = openapi_document()
    arguments.target.write_text(document, encoding="utf-8")
