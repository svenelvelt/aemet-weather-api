"""Optional tracing with OpenTelemetry: requests, AEMET calls and database queries.

Off unless OTEL_ENABLED is true. Spans are exported over OTLP to the collector the
standard variables name (OTEL_EXPORTER_OTLP_ENDPOINT, default localhost:4318).
The tracer provider is handed to each instrumentation rather than set globally,
so it belongs to one app and is flushed when the app stops.
"""

from functools import partial
from typing import Final

import httpx
from fastapi import FastAPI
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor, RequestInfo
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, SERVICE_VERSION, Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from opentelemetry.trace import Span
from sqlalchemy.ext.asyncio import AsyncEngine

from aemet_weather import __version__
from aemet_weather.settings import Settings

# Probes run every few seconds; their spans would bury the requests worth seeing.
_UNTRACED_PATHS: Final = "/health/"
# The span attribute for a request's URL: `http.url` by default, `url.full` in
# the newer conventions (OTEL_SEMCONV_STABILITY_OPT_IN=http), or both.
_URL_ATTRIBUTES: Final = ("http.url", "url.full")
_HIDDEN_PATH: Final = "/REDACTED"


def tracer_provider(settings: Settings, exporter: SpanExporter | None = None) -> TracerProvider:
    """A tracer provider that exports spans in batches; over OTLP unless told otherwise."""
    resource = Resource.create(
        {SERVICE_NAME: settings.otel_service_name, SERVICE_VERSION: __version__}
    )
    provider = TracerProvider(resource=resource)
    span_exporter = exporter or OTLPSpanExporter()
    provider.add_span_processor(BatchSpanProcessor(span_exporter))
    return provider


def trace_requests(app: FastAPI, provider: TracerProvider) -> None:
    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider, excluded_urls=_UNTRACED_PATHS)


def trace_source_calls(http: httpx.AsyncClient, provider: TracerProvider, *, base_url: str) -> None:
    """Trace calls to AEMET, showing only the index calls' URLs in full.

    The index call carries the key in a header, so its URL is safe to record.
    Any other URL is a signed link to the records, and keeps only its host.
    """
    hide_links = partial(_hide_signed_links, f"{base_url}/api/")
    HTTPXClientInstrumentor.instrument_client(
        http, tracer_provider=provider, request_hook=hide_links
    )


def trace_database(engine: AsyncEngine, provider: TracerProvider) -> None:
    SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine, tracer_provider=provider)


def stop_tracing_database() -> None:
    """Remove the database instrumentation, which patches SQLAlchemy process-wide."""
    SQLAlchemyInstrumentor().uninstrument()


async def _hide_signed_links(index_prefix: str, span: Span, request: RequestInfo) -> None:
    # Async on purpose: for an AsyncClient the instrumentation ignores plain hooks.
    url = _url_of(request)
    if str(url).startswith(index_prefix):
        return

    hidden = str(url.copy_with(path=_HIDDEN_PATH, query=None))
    for attribute in _recorded_url_attributes(span):
        span.set_attribute(attribute, hidden)


def _url_of(request: RequestInfo) -> httpx.URL:
    """The request's URL, also when given in httpx's raw form (scheme, host, port, target)."""
    if isinstance(request.url, httpx.URL):
        return request.url
    scheme, host, port, target = request.url
    return httpx.URL(scheme=scheme.decode(), host=host.decode(), port=port, raw_path=target)


def _recorded_url_attributes(span: Span) -> list[str]:
    if not isinstance(span, ReadableSpan) or span.attributes is None:
        return []
    return [name for name in _URL_ATTRIBUTES if name in span.attributes]
