"""Optional tracing with OpenTelemetry: requests, AEMET calls and database queries.

Off unless OTEL_ENABLED is true. Spans are exported over OTLP to the collector the
standard variables name (OTEL_EXPORTER_OTLP_ENDPOINT, default localhost:4318).
The tracer provider is handed to each instrumentation rather than set globally,
so it belongs to one app and is flushed when the app stops.
"""

from collections.abc import Sequence
from functools import partial
from typing import Final

import httpx
from fastapi import FastAPI
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor, RequestInfo
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, SERVICE_VERSION, Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.sampling import Decision, ParentBased, Sampler, SamplingResult
from opentelemetry.trace import Link, Span, SpanKind, TraceState
from opentelemetry.util.types import Attributes
from sqlalchemy.ext.asyncio import AsyncEngine

from aemet_weather import __version__
from aemet_weather.aemet.client import API_KEY_HEADER
from aemet_weather.settings import Settings

# Probes run every few seconds; their spans would bury the requests worth seeing.
_UNTRACED_PATHS: Final = "/health/"
# The span attribute for a request's URL: `http.url` by default, `url.full` in
# the newer conventions (OTEL_SEMCONV_STABILITY_OPT_IN=http), or both.
_URL_ATTRIBUTES: Final = ("http.url", "url.full")
_HIDDEN_PATH: Final = "/REDACTED"
_HIDDEN_VALUE: Final = "[REDACTED]"
_API_KEY_ATTRIBUTE: Final = f"http.request.header.{API_KEY_HEADER}"


def tracer_provider(settings: Settings, exporter: SpanExporter | None = None) -> TracerProvider:
    """A tracer provider that exports spans in batches; over OTLP unless told otherwise."""
    resource = Resource.create(
        {SERVICE_NAME: settings.otel_service_name, SERVICE_VERSION: __version__}
    )
    # A trace starts only at an incoming request; see _RequestsOnly.
    provider = TracerProvider(resource=resource, sampler=ParentBased(root=_RequestsOnly()))
    span_exporter = exporter or OTLPSpanExporter()
    provider.add_span_processor(BatchSpanProcessor(span_exporter))
    return provider


class _RequestsOnly(Sampler):
    """Start traces only at incoming requests.

    Work outside a request, such as the readiness check's query every few
    seconds, would otherwise fill the collector with one-span traces. Work a
    request starts keeps the request as its parent, and is traced with it.
    """

    def should_sample(
        self,
        parent_context: Context | None,
        trace_id: int,
        name: str,
        kind: SpanKind | None = None,
        attributes: Attributes = None,
        links: Sequence[Link] | None = None,
        trace_state: TraceState | None = None,
    ) -> SamplingResult:
        if kind is SpanKind.SERVER:
            return SamplingResult(Decision.RECORD_AND_SAMPLE, attributes)
        return SamplingResult(Decision.DROP)

    def get_description(self) -> str:
        return "RequestsOnly"


def trace_requests(app: FastAPI, provider: TracerProvider) -> None:
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=provider,
        excluded_urls=_UNTRACED_PATHS,
        # A span per write of the response adds nothing to a JSON answer.
        exclude_spans=["receive", "send"],
    )


def trace_source_calls(http: httpx.AsyncClient, provider: TracerProvider, *, base_url: str) -> None:
    """Trace calls to AEMET, without the key or the signed links to the records.

    The index call carries the key in a header, so its URL is safe to record.
    Any other URL is a signed link to the records, and keeps only its host.
    """
    hide_secrets = partial(_hide_secrets, f"{base_url}/api/")
    HTTPXClientInstrumentor.instrument_client(
        http, tracer_provider=provider, request_hook=hide_secrets
    )


def trace_database(engine: AsyncEngine, provider: TracerProvider) -> None:
    SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine, tracer_provider=provider)


def stop_tracing_database() -> None:
    """Remove the database instrumentation, which patches SQLAlchemy process-wide."""
    SQLAlchemyInstrumentor().uninstrument()


async def _hide_secrets(index_prefix: str, span: Span, request: RequestInfo) -> None:
    # Async on purpose: for an AsyncClient the instrumentation ignores plain hooks.
    _hide_api_key(span)
    _hide_signed_link(index_prefix, span, request)


def _hide_api_key(span: Span) -> None:
    """Blank the key if headers are being recorded (OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_*).

    Whatever that setting says, even `.*`, the key never reaches a span.
    """
    for attribute in _recorded(span, [_API_KEY_ATTRIBUTE]):
        span.set_attribute(attribute, _HIDDEN_VALUE)


def _hide_signed_link(index_prefix: str, span: Span, request: RequestInfo) -> None:
    """Keep only the host of any URL other than an index call's: it is a signed link."""
    url = _url_of(request)
    if str(url).startswith(index_prefix):
        return

    hidden = str(url.copy_with(path=_HIDDEN_PATH, query=None))
    for attribute in _recorded(span, _URL_ATTRIBUTES):
        span.set_attribute(attribute, hidden)


def _url_of(request: RequestInfo) -> httpx.URL:
    """The request's URL, also when given in httpx's raw form (scheme, host, port, target)."""
    if isinstance(request.url, httpx.URL):
        return request.url
    scheme, host, port, target = request.url
    return httpx.URL(scheme=scheme.decode(), host=host.decode(), port=port, raw_path=target)


def _recorded(span: Span, attributes: Sequence[str]) -> list[str]:
    """Which of `attributes` the span holds; none if it isn't being recorded."""
    if not isinstance(span, ReadableSpan) or span.attributes is None:
        return []
    return [name for name in attributes if name in span.attributes]
