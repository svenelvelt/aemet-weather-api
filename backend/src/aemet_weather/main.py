"""The app factory: settings in, a FastAPI app with its shared resources out."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Final

import httpx
from fastapi import FastAPI
from opentelemetry.sdk.trace import TracerProvider
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from aemet_weather import __version__
from aemet_weather.aemet.client import AemetClient
from aemet_weather.api.dependencies import Resources
from aemet_weather.api.errors import ERROR_HANDLERS
from aemet_weather.api.middleware import add_request_middleware
from aemet_weather.api.routes import health_router, operation_id, router
from aemet_weather.logs import configure_logging
from aemet_weather.ports import is_outage, is_retryable
from aemet_weather.resilience.circuit_breaker import CircuitBreaker
from aemet_weather.resilience.retry import RetryPolicy
from aemet_weather.service import WeatherService
from aemet_weather.settings import Settings
from aemet_weather.storage.postgres import PostgresStore
from aemet_weather.storage.upstream_limiter import UpstreamRateLimiter
from aemet_weather.telemetry import (
    stop_tracing_database,
    trace_database,
    trace_requests,
    trace_source_calls,
    tracer_provider,
)

# A month of AEMET records (about 2.5 MB) normally downloads in about 1 s.
_AEMET_TIMEOUT: Final = httpx.Timeout(30, connect=5)
_RATE_LIMIT_WINDOW: Final = timedelta(minutes=1)


def create_app(settings: Settings, *, tracing: TracerProvider | None = None) -> FastAPI:
    """The app, not yet started. With `tracing`, it traces requests, AEMET calls and queries."""
    app = FastAPI(
        title="AEMET Antarctic weather",
        version=__version__,
        lifespan=_lifespan,
        generate_unique_id_function=operation_id,
        exception_handlers=ERROR_HANDLERS,
    )
    app.state.settings = settings
    app.state.tracing = tracing
    if tracing is not None:
        trace_requests(app, tracing)
    app.include_router(router)
    app.include_router(health_router)
    add_request_middleware(app)
    return app


def app_from_environment() -> FastAPI:
    """The app configured from the environment.

    Run it with `uvicorn --factory aemet_weather.main:app_from_environment`.
    Uvicorn sets up its logging before calling this, so the setup here replaces it.
    """
    settings = Settings()
    configure_logging(level=settings.log_level, json_lines=settings.log_format == "json")
    tracing = tracer_provider(settings) if settings.otel_enabled else None
    return create_app(settings, tracing=tracing)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create the shared HTTP client and database engine at startup; close them at shutdown.

    The engine connects lazily, so startup doesn't need the database; the
    readiness check reports whether it answers.
    """
    settings: Settings = app.state.settings
    tracing: TracerProvider | None = app.state.tracing
    engine = create_async_engine(
        settings.database_url.get_secret_value(),
        pool_size=settings.db_pool_size,
        pool_pre_ping=True,
    )
    try:
        async with httpx.AsyncClient(timeout=_AEMET_TIMEOUT) as http:
            _start_tracing(tracing, settings, http, engine)
            service = build_service(settings, http, engine)
            app.state.resources = Resources(settings, engine, service)
            yield
    finally:
        await engine.dispose()
        _stop_tracing(tracing)


def _start_tracing(
    tracing: TracerProvider | None, settings: Settings, http: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    if tracing is None:
        return
    trace_source_calls(http, tracing, base_url=settings.aemet_base_url)
    trace_database(engine, tracing)


def _stop_tracing(tracing: TracerProvider | None) -> None:
    """Stop tracing the database and send the spans still waiting to be exported."""
    if tracing is None:
        return
    stop_tracing_database()
    tracing.shutdown()


def build_service(
    settings: Settings, http: httpx.AsyncClient, engine: AsyncEngine
) -> WeatherService:
    """Wire the weather service to AEMET and Postgres, as the settings say."""
    source = AemetClient(http, settings.aemet_api_key, settings.aemet_base_url)
    limiter = UpstreamRateLimiter(
        engine,
        limit=settings.rate_limit_per_minute,
        window=_RATE_LIMIT_WINDOW,
        max_wait=timedelta(seconds=settings.rate_limit_max_wait_seconds),
    )
    return WeatherService(
        source=source,
        store=PostgresStore(engine),
        limiter=limiter,
        retry=RetryPolicy(is_retryable),
        breaker=CircuitBreaker(is_outage),
        freshness=settings.freshness_policy(),
        limits=settings.load_limits(),
    )
