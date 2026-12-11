"""Tracing: which spans a request makes, and that no secret reaches them."""

import io
from collections.abc import AsyncIterator, Iterator
from contextlib import AbstractContextManager

import httpx
import pytest
import respx
from opentelemetry.instrumentation.httpx import RequestInfo
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import INVALID_SPAN, Span, SpanKind
from pydantic import SecretStr

from aemet_weather import telemetry
from aemet_weather.main import create_app
from aemet_weather.settings import Settings
from aemet_weather.telemetry import trace_source_calls, tracer_provider
from tests.conftest import empty_database
from tests.mock_aemet import BASE_URL, DATOS_HOST, MockAemet

pytestmark = pytest.mark.anyio

API_KEY = "the-real-key-must-never-be-traced"
INDEX_URL = f"{BASE_URL}/api/antartida/datos/fechaini/a/fechafin/b/estacion/89064"
SIGNED_LINK = f"{DATOS_HOST}/sh/secret-signature?token=abc"


def settings(database_url: str = "postgresql+asyncpg://u:pw@localhost:9/nothing") -> Settings:
    return Settings(
        aemet_api_key=SecretStr(API_KEY),
        aemet_base_url=BASE_URL,
        database_url=SecretStr(database_url),
        _env_file=None,
    )


class Traces:
    """A tracer provider whose spans are kept in memory, for reading back."""

    def __init__(self) -> None:
        self.exporter = InMemorySpanExporter()
        self.provider = tracer_provider(settings(), self.exporter)

    def spans(self) -> tuple[ReadableSpan, ...]:
        self.provider.force_flush()
        return self.exporter.get_finished_spans()

    def of_kind(self, kind: SpanKind) -> list[ReadableSpan]:
        return [span for span in self.spans() if span.kind is kind]

    def request(self) -> AbstractContextManager[Span]:
        """A span standing in for an incoming request: traces only start at one."""
        tracer = self.provider.get_tracer("test")
        return tracer.start_as_current_span("GET /test", kind=SpanKind.SERVER)

    def all_values(self) -> str:
        return " ".join(str(value) for span in self.spans() for value in span.attributes.values())


@pytest.fixture
def traces() -> Iterator[Traces]:
    traces = Traces()
    yield traces
    traces.provider.shutdown()


@pytest.fixture
async def traced_http(traces: Traces) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as http:
        trace_source_calls(http, traces.provider, base_url=BASE_URL)
        yield http


def url_of(span: ReadableSpan) -> str:
    attributes = span.attributes or {}
    return str(attributes.get("http.url") or attributes.get("url.full"))


async def test_an_index_call_is_traced_with_its_url(
    traces: Traces, traced_http: httpx.AsyncClient
) -> None:
    with respx.mock:
        respx.get(INDEX_URL).respond(200)
        with traces.request():
            await traced_http.get(INDEX_URL, headers={"api_key": API_KEY})

    [span] = traces.of_kind(SpanKind.CLIENT)
    assert url_of(span) == INDEX_URL
    assert API_KEY not in traces.all_values()


async def test_a_signed_link_is_traced_with_its_host_only(
    traces: Traces, traced_http: httpx.AsyncClient
) -> None:
    with respx.mock:
        respx.get(SIGNED_LINK).respond(200)
        with traces.request():
            await traced_http.get(SIGNED_LINK)

    [span] = traces.of_kind(SpanKind.CLIENT)
    assert url_of(span) == f"{DATOS_HOST}/REDACTED"
    assert "secret-signature" not in traces.all_values()


async def test_the_api_key_is_hidden_even_when_every_header_is_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_CLIENT_REQUEST", ".*")
    traces = Traces()
    async with httpx.AsyncClient() as http:
        trace_source_calls(http, traces.provider, base_url=BASE_URL)
        with respx.mock:
            respx.get(INDEX_URL).respond(200)
            with traces.request():
                headers = {"api_key": API_KEY, "accept": "application/json"}
                await http.get(INDEX_URL, headers=headers)

    [span] = traces.of_kind(SpanKind.CLIENT)
    attributes = span.attributes or {}
    assert attributes["http.request.header.accept"] == ("application/json",)
    assert attributes["http.request.header.api_key"] == "[REDACTED]"
    assert API_KEY not in traces.all_values()
    traces.provider.shutdown()


@pytest.mark.parametrize("opt_in", ["http", "http/dup"])
async def test_signed_links_are_hidden_in_the_newer_conventions_too(
    monkeypatch: pytest.MonkeyPatch, opt_in: str
) -> None:
    monkeypatch.setenv("OTEL_SEMCONV_STABILITY_OPT_IN", opt_in)
    monkeypatch.setattr(
        "opentelemetry.instrumentation._semconv._OpenTelemetrySemanticConventionStability._initialized",
        False,
    )
    traces = Traces()
    async with httpx.AsyncClient() as http:
        trace_source_calls(http, traces.provider, base_url=BASE_URL)
        with respx.mock:
            respx.get(SIGNED_LINK).respond(200)
            with traces.request():
                await http.get(SIGNED_LINK)

    [span] = traces.of_kind(SpanKind.CLIENT)
    assert "url.full" in (span.attributes or {})
    assert "secret-signature" not in traces.all_values()
    traces.provider.shutdown()


async def test_a_span_that_is_not_recorded_is_left_alone() -> None:
    # As when sampling drops a request: there is nothing to hide, and no error.
    request = RequestInfo(b"GET", httpx.URL(SIGNED_LINK), None, None, None)

    await telemetry._hide_secrets(f"{BASE_URL}/api/", INVALID_SPAN, request)


def test_a_url_in_httpx_raw_form_is_read_too() -> None:
    raw = (b"https", b"datos.aemet.example", 443, b"/sh/secret-signature")
    request = RequestInfo(b"GET", raw, None, None, None)

    url = telemetry._url_of(request)

    assert str(url) == "https://datos.aemet.example/sh/secret-signature"


async def test_a_call_outside_any_request_starts_no_trace(
    traces: Traces, traced_http: httpx.AsyncClient
) -> None:
    # Such as the readiness check's query, every few seconds.
    with respx.mock:
        respx.get(INDEX_URL).respond(200)
        await traced_http.get(INDEX_URL)

    assert traces.spans() == ()


def test_the_sampling_rule_names_itself_when_described(traces: Traces) -> None:
    assert "root:RequestsOnly" in traces.provider.sampler.get_description()


async def test_a_response_is_one_span_not_one_per_write(traces: Traces) -> None:
    app = create_app(settings(), tracing=traces.provider)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await client.get("/api/v1/stations")

    assert [span.name for span in traces.spans()] == ["GET /api/v1/stations"]


async def test_a_traced_requests_log_lines_carry_its_trace_id(log_output: io.StringIO) -> None:
    traces = Traces()
    app = create_app(settings(), tracing=traces.provider)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await client.get("/api/v1/stations")

    [request] = traces.of_kind(SpanKind.SERVER)
    trace_id = f"{request.context.trace_id:032x}"
    summary = next(line for line in log_output.getvalue().splitlines() if " -> 200 " in line)
    assert f"trace={trace_id} GET /api/v1/stations" in summary


async def test_stopping_the_app_sends_its_spans_and_stops_tracing_the_database() -> None:
    exporter = InMemorySpanExporter()
    app = create_app(settings(), tracing=tracer_provider(settings(), exporter))

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await client.get("/api/v1/stations")

    # Read without flushing: stopping the app must have sent the spans already.
    assert [
        span.name for span in exporter.get_finished_spans() if span.kind is SpanKind.SERVER
    ] == ["GET /api/v1/stations"]
    assert not SQLAlchemyInstrumentor().is_instrumented_by_opentelemetry


@pytest.fixture
async def clean_database(database_url: str) -> str:
    """The test database's URL, with every table emptied first."""
    async with empty_database(database_url):
        return database_url


def attribute_values(spans: list[ReadableSpan]) -> str:
    return " ".join(str(value) for span in spans for value in (span.attributes or {}).values())


@pytest.mark.integration
async def test_a_request_is_traced_through_aemet_and_the_database_without_secrets(
    clean_database: str,
) -> None:
    traces = Traces()
    app = create_app(settings(clean_database), tracing=traces.provider)
    query = {"station": "89064", "start": "2025-10-01T00:00:00Z", "end": "2025-10-02T00:00:00Z"}

    with respx.mock(assert_all_called=False) as router:
        MockAemet(router)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await client.get("/health/live")
                response = await client.get("/api/v1/weather", params=query)

    assert response.status_code == 200
    assert [span.name for span in traces.of_kind(SpanKind.SERVER)] == ["GET /api/v1/weather"]
    clients = traces.of_kind(SpanKind.CLIENT)
    aemet_urls = [url_of(span) for span in clients if "http.url" in (span.attributes or {})]
    assert aemet_urls[0].startswith(f"{BASE_URL}/api/antartida/")
    assert aemet_urls[1] == f"{DATOS_HOST}/REDACTED"
    queries = [span for span in clients if "db.system" in (span.attributes or {})]
    assert any("INSERT INTO observations" in attribute_values([span]) for span in queries)
    assert API_KEY not in traces.all_values()
    assert "/89064/2025-10-01" not in traces.all_values()  # the mock's signed path
