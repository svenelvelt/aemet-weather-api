# AEMET Antarctic Weather API

A Python web service that serves historical 10-minute weather observations from AEMET's Spanish Antarctic stations (Juan Carlos I and Gabriel de Castilla), raw or aggregated hourly, daily or monthly in Europe/Madrid time, with correct handling of daylight saving time.

> Work in progress.

## Development

Requirements: [uv](https://docs.astral.sh/uv/) (installs Python 3.13 automatically).

```bash
cd backend
uv sync
uv run pytest          # tests
uv run ruff check      # lint
uv run mypy            # type check (strict)
```

Optional git hooks (lint, type check, secret scan):

```bash
uvx pre-commit install
```
