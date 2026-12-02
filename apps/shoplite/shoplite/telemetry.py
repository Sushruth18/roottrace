"""OpenTelemetry: traces and metrics over OTLP gRPC. Logs stay JSON on stdout.

Everything is driven by the environment. Without OTEL_EXPORTER_OTLP_ENDPOINT, setup_telemetry
does nothing. With it, the SDK providers are installed globally, at most once per process.
Tests pass their own exporter or reader instead, which gives them private providers and
leaves the globals alone.

Only the main app is instrumented. The admin app never is.
"""

import contextlib
import logging
import os
import threading
from collections.abc import Iterator
from dataclasses import dataclass

import httpx
from fastapi import FastAPI
from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from opentelemetry.trace import SpanKind, Status, StatusCode

from shoplite.config import Settings

logger = logging.getLogger("shoplite.telemetry")

ENDPOINT_ENV = "OTEL_EXPORTER_OTLP_ENDPOINT"

# The health probes would otherwise dominate every trace and metric.
EXCLUDED_URLS = "/healthz,/readyz"

# FastAPI's own built-in telemetry would add a second server span per request.
FRAMEWORK_TELEMETRY_OFF = {
    "tracing": False,
    "metrics": False,
    "logs": False,
    "operation_spans": False,
}

DURATION_METRIC = "http.server.request.duration"  # seconds
# 0.8 is the alert threshold, so it must be a bucket boundary.
DURATION_BUCKETS = (
    0, 0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 0.8, 1, 2.5, 5, 7.5, 10,
)  # fmt: skip


@dataclass(frozen=True)
class Telemetry:
    resource: Resource
    tracer_provider: TracerProvider
    meter_provider: MeterProvider

    def instrument_client(self, client: httpx.AsyncClient) -> None:
        """Trace calls made with this client and propagate the trace context."""
        HTTPXClientInstrumentor().instrument_client(
            client, tracer_provider=self.tracer_provider, meter_provider=self.meter_provider
        )


_lock = threading.Lock()
_shared: Telemetry | None = None  # the process-wide instance, once the globals are set
_tracer: trace.Tracer | None = None  # used by db_span; follows the latest setup


def build_resource(settings: Settings) -> Resource:
    attributes = {
        "service.name": settings.service_name,
        "service.version": settings.service_version,
        "k8s.pod.name": settings.pod,
    }
    if settings.pod_namespace:
        attributes["k8s.namespace.name"] = settings.pod_namespace
    # Resource.create merges OTEL_RESOURCE_ATTRIBUTES; the values above take precedence.
    return Resource.create(attributes)


def _meter_provider(resource: Resource, readers: list[MetricReader]) -> MeterProvider:
    view = View(
        instrument_name=DURATION_METRIC,
        aggregation=ExplicitBucketHistogramAggregation(boundaries=DURATION_BUCKETS),
    )
    return MeterProvider(resource=resource, metric_readers=readers, views=[view])


def _private(
    resource: Resource, span_exporter: SpanExporter | None, metric_reader: MetricReader | None
) -> Telemetry:
    """Providers that belong to the caller only (tests): nothing global is touched."""
    tracer_provider = TracerProvider(resource=resource)
    if span_exporter is not None:
        tracer_provider.add_span_processor(SimpleSpanProcessor(span_exporter))
    meter_provider = _meter_provider(resource, [metric_reader] if metric_reader else [])
    return Telemetry(resource, tracer_provider, meter_provider)


def _global(resource: Resource) -> Telemetry:
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    # The export interval comes from OTEL_METRIC_EXPORT_INTERVAL.
    meter_provider = _meter_provider(resource, [PeriodicExportingMetricReader(OTLPMetricExporter())])
    trace.set_tracer_provider(tracer_provider)
    metrics.set_meter_provider(meter_provider)
    return Telemetry(resource, tracer_provider, meter_provider)


def setup_telemetry(
    app: FastAPI,
    settings: Settings,
    *,
    span_exporter: SpanExporter | None = None,
    metric_reader: MetricReader | None = None,
) -> Telemetry | None:
    """Instrument the main app. Returns None when telemetry is off."""
    global _shared, _tracer
    resource = build_resource(settings)
    if span_exporter is not None or metric_reader is not None:
        telemetry = _private(resource, span_exporter, metric_reader)
    elif os.environ.get(ENDPOINT_ENV, "").strip():
        with _lock:
            if _shared is None:
                _shared = _global(resource)
                logger.info("telemetry enabled", extra={"endpoint": os.environ[ENDPOINT_ENV]})
            telemetry = _shared
    else:
        return None

    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=telemetry.tracer_provider,
        meter_provider=telemetry.meter_provider,
        excluded_urls=EXCLUDED_URLS,
        exclude_spans=["receive", "send"],  # per-message spans only add noise
    )
    _tracer = telemetry.tracer_provider.get_tracer("shoplite.db")
    return telemetry


def reset_for_tests() -> None:
    """Forget the tracer that db_span uses. Tests call this so providers do not leak between them."""
    global _tracer
    _tracer = None


@contextlib.contextmanager
def db_span(operation: str, table: str | None = None) -> Iterator[None]:
    """A client span around one database call, named like "SELECT products".

    The SQL text is never recorded: inventory can run SELECT pg_sleep(...), and the text
    would also reach the trace through exception messages. Only the operation and table
    are, and failures record the exception type but not its message.

    Nothing is created outside a traced request (background tasks, probes), so those
    cannot produce traces of their own.
    """
    if _tracer is None or not trace.get_current_span().get_span_context().is_valid:
        yield
        return

    attributes = {"db.system.name": "postgresql", "db.operation.name": operation}
    if table:
        attributes["db.collection.name"] = table
    name = f"{operation} {table}" if table else operation
    with _tracer.start_as_current_span(
        name,
        kind=SpanKind.CLIENT,
        attributes=attributes,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            yield
        except Exception as exc:
            span.set_attribute("error.type", type(exc).__qualname__)
            span.set_status(Status(StatusCode.ERROR, type(exc).__qualname__))
            raise
