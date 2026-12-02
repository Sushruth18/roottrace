import io
import json
import logging

import httpx
import psycopg
import pytest
import respx
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode

from shoplite import main, runtime_state, telemetry
from shoplite.admin import create_admin_app
from shoplite.config import Settings
from shoplite.db import DB_SERVICES
from shoplite.logging import JsonFormatter

ROW = ("ELE-001", "Wireless Mouse", "electronics", 2499)


@pytest.fixture(autouse=True)
def isolated_telemetry():
    yield
    telemetry.reset_for_tests()


@pytest.fixture
def observe(monkeypatch):
    """observe(service, respond=..., **settings) -> (client, pool, spans, reader)."""
    clients = []

    def _observe(service, respond=lambda sql, params: [], **settings):
        from tests.conftest import FakePool

        pool = FakePool(respond) if service in DB_SERVICES else None
        monkeypatch.setattr(main, "create_pool", lambda s: pool)
        spans, reader = InMemorySpanExporter(), InMemoryMetricReader()
        app = main.create_app(
            Settings(service_name=service, **settings), span_exporter=spans, metric_reader=reader
        )
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        return client, pool, spans, reader

    yield _observe
    for client in clients:
        client.__exit__(None, None, None)


def by_name(spans):
    return {span.name: span for span in spans.get_finished_spans()}


# ---------------------------------------------------------------- off by default


@pytest.mark.parametrize("endpoint", [None, "", "  "])
def test_no_op_without_an_endpoint(monkeypatch, endpoint):
    if endpoint is None:
        monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    else:
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", endpoint)
    monkeypatch.setattr(telemetry, "_shared", None)

    app = main.create_app(Settings(service_name="gateway"))

    assert app.state.telemetry is None
    assert not getattr(app, "_is_instrumented_by_opentelemetry", False)
    assert telemetry._shared is None
    assert not isinstance(trace.get_tracer_provider(), telemetry.TracerProvider)
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200


def test_globals_are_set_at_most_once_per_process(monkeypatch):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4317")
    monkeypatch.setattr(telemetry, "_shared", None)
    built = []

    def fake_global(resource):  # stands in for the one that would set the real globals
        built.append(resource)
        return telemetry._private(resource, InMemorySpanExporter(), None)

    monkeypatch.setattr(telemetry, "_global", fake_global)

    first = main.create_app(Settings(service_name="gateway"))
    second = main.create_app(Settings(service_name="gateway"))

    assert len(built) == 1
    assert first.state.telemetry is second.state.telemetry is not None


# ---------------------------------------------------------------- resource


def test_resource_attributes_come_from_config(monkeypatch, observe):
    monkeypatch.setenv("SERVICE_VERSION", "2.3.1")
    monkeypatch.setenv("POD_NAME", "catalog-7d9f")
    monkeypatch.setenv("POD_NAMESPACE", "shop")
    monkeypatch.setenv("OTEL_RESOURCE_ATTRIBUTES", "deployment.environment.name=demo,service.name=ignored")
    client, _, spans, _ = observe("catalog", lambda sql, params: [ROW])

    client.get("/products")

    attributes = dict(spans.get_finished_spans()[0].resource.attributes)
    assert attributes["service.name"] == "catalog"
    assert attributes["service.version"] == "2.3.1"
    assert attributes["k8s.pod.name"] == "catalog-7d9f"
    assert attributes["k8s.namespace.name"] == "shop"
    assert attributes["deployment.environment.name"] == "demo"  # OTEL_RESOURCE_ATTRIBUTES merges in


def test_namespace_is_left_out_when_unset(observe):
    client, _, spans, _ = observe("gateway", pod_name="gateway-local")
    assert client.get("/nothing").status_code == 404
    attributes = dict(spans.get_finished_spans()[0].resource.attributes)
    assert attributes["k8s.pod.name"] == "gateway-local"
    assert "k8s.namespace.name" not in attributes


# ---------------------------------------------------------------- spans


def test_a_request_makes_one_server_span_and_nothing_doubled(observe):
    client, _, spans, _ = observe("catalog", lambda sql, params: [ROW])

    assert client.get("/products").status_code == 200

    finished = spans.get_finished_spans()
    servers = [span for span in finished if span.kind == SpanKind.SERVER]
    assert [span.name for span in servers] == ["GET /products"]
    server = servers[0]
    assert server.attributes["http.response.status_code"] == 200
    assert server.attributes["http.route"] == "/products"
    assert server.attributes["http.request.method"] == "GET"
    # Nothing from FastAPI's own telemetry or the per-message ASGI spans.
    assert {span.instrumentation_scope.name for span in finished} <= {
        "opentelemetry.instrumentation.fastapi",
        "shoplite.db",
    }
    assert len(finished) == 2  # the server span and the database span below it


@pytest.mark.parametrize("path", ["/healthz", "/readyz"])
def test_health_checks_make_no_spans_or_metrics(observe, path):
    client, _, spans, reader = observe("gateway")

    assert client.get(path).status_code == 200

    assert spans.get_finished_spans() == ()
    data = reader.get_metrics_data()
    assert data is None or not data.resource_metrics


def test_errors_mark_the_server_span(observe):
    client, _, spans, _ = observe("payment", pod_name="payment-1")
    assert client.post("/charge", json={"order_id": 1}).status_code == 422
    (server,) = [span for span in spans.get_finished_spans() if span.kind == SpanKind.SERVER]
    assert server.attributes["http.response.status_code"] == 422


def test_the_admin_app_is_never_instrumented(observe):
    client, _, spans, _ = observe("payment")
    admin = create_admin_app(Settings(service_name="payment"))
    main_app = client.app

    assert getattr(main_app, "_is_instrumented_by_opentelemetry", False)
    assert not getattr(admin, "_is_instrumented_by_opentelemetry", False)
    assert type(admin).__module__.startswith("fastapi")  # not a patched subclass

    with TestClient(admin) as admin_client:
        assert admin_client.get("/state").status_code == 200
        assert admin_client.post("/state", json={"error_rate": 0.1}).status_code == 200
    assert spans.get_finished_spans() == ()


def test_outgoing_calls_carry_the_trace_context(observe):
    client, _, spans, _ = observe("gateway")
    with respx.mock:
        route = respx.get("http://catalog:8000/products").respond(200, json={"products": []})
        assert client.get("/api/products").status_code == 200

    sent = route.calls.last.request.headers["traceparent"]
    finished = spans.get_finished_spans()
    (server,) = [span for span in finished if span.kind == SpanKind.SERVER]
    (client_span,) = [span for span in finished if span.kind == SpanKind.CLIENT]
    assert client_span.parent.span_id == server.context.span_id
    version, trace_id, span_id, _flags = sent.split("-")
    assert trace_id == format(server.context.trace_id, "032x")
    assert span_id == format(client_span.context.span_id, "016x")


def test_incoming_trace_context_is_continued(observe):
    client, _, spans, _ = observe("gateway")
    parent = f"00-{0xABCDEF:032x}-{0x123456:016x}-01"

    client.get("/nothing", headers={"traceparent": parent})

    (server,) = spans.get_finished_spans()
    assert server.context.trace_id == 0xABCDEF
    assert server.parent.span_id == 0x123456


# ---------------------------------------------------------------- logs


def test_log_lines_carry_the_request_span_ids(monkeypatch, caplog, observe):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("payment", "1.4.0", "payment-1"))
    root = logging.getLogger()
    root.addHandler(handler)
    caplog.set_level(logging.INFO)
    try:
        client, _, spans, _ = observe("payment")
        body = {"order_id": 1, "amount_cents": 4999, "currency": "USD"}
        assert client.post("/charge", json=body).status_code == 200
    finally:
        root.removeHandler(handler)

    (server,) = [span for span in spans.get_finished_spans() if span.kind == SpanKind.SERVER]
    lines = {entry["message"]: entry for entry in map(json.loads, stream.getvalue().splitlines())}
    for message in ("charge approved", "request completed"):
        assert lines[message]["trace_id"] == format(server.context.trace_id, "032x")
        assert lines[message]["span_id"] == format(server.context.span_id, "016x")
        assert len(lines[message]["trace_id"]) == 32 and len(lines[message]["span_id"]) == 16


# ---------------------------------------------------------------- database spans


def attribute_keys(spans):
    return {key for span in spans for key in span.attributes}


def test_database_spans_never_carry_sql(observe):
    runtime_state.update(query_delay_s=0.01)
    client, pool, spans, _ = observe(
        "inventory", lambda sql, params: [(2499,)] if sql.startswith("UPDATE") else []
    )

    body = {"sku": "ELE-001", "quantity": 1}
    assert client.post("/reserve", json=body).status_code == 200
    assert client.post("/reserve", json=body | {"sku": "NOPE"}).status_code in (200, 404)

    finished = spans.get_finished_spans()
    database = [span for span in finished if span.kind == SpanKind.CLIENT]
    assert {span.name for span in database} >= {"SELECT", "UPDATE inventory"}
    assert any("pg_sleep" in sql for sql, _ in pool.statements)  # the statement did run
    for span in database:
        assert span.attributes["db.system.name"] == "postgresql"
        assert span.attributes["db.operation.name"] == span.name.split()[0]
    assert next(s for s in database if s.name == "UPDATE inventory").attributes[
        "db.collection.name"
    ] == "inventory"
    for key in attribute_keys(finished):
        assert "statement" not in key and "query.text" not in key
    assert "pg_sleep" not in repr([(s.attributes, s.events, s.status) for s in finished])


def test_database_failures_record_the_type_but_not_the_message(observe):
    def respond(sql, params):
        raise psycopg.OperationalError('LINE 1: SELECT secret_column FROM "products"')

    client, _, spans, _ = observe("catalog", respond)

    assert client.get("/products").status_code == 503

    (database,) = [span for span in spans.get_finished_spans() if span.kind == SpanKind.CLIENT]
    assert database.status.status_code == StatusCode.ERROR
    assert database.attributes["error.type"] == "OperationalError"
    assert database.events == ()
    assert "secret_column" not in repr((database.attributes, database.status))


def test_no_database_span_outside_a_traced_request(observe):
    _, _, spans, _ = observe("catalog")  # sets the tracer up
    with telemetry.db_span("SELECT", "products"):
        pass
    assert spans.get_finished_spans() == ()


# ---------------------------------------------------------------- metrics


def duration_metric(reader):
    for resource_metrics in reader.get_metrics_data().resource_metrics:
        for scope in resource_metrics.scope_metrics:
            for metric in scope.metrics:
                if metric.name == "http.server.request.duration":
                    return metric
    raise AssertionError("http.server.request.duration was not recorded")


def test_duration_metric_is_in_seconds_and_has_the_alert_threshold_as_a_bucket(observe):
    client, _, _, reader = observe("catalog", lambda sql, params: [ROW])
    client.get("/products")

    metric = duration_metric(reader)

    assert metric.unit == "s"
    point = metric.data.data_points[0]
    assert 0.8 in point.explicit_bounds
    assert point.explicit_bounds == tuple(telemetry.DURATION_BUCKETS)
    assert point.attributes["http.route"] == "/products"
    assert point.attributes["http.response.status_code"] == 200
    assert point.sum < 5  # seconds, not milliseconds


def test_the_view_boundaries_are_the_agreed_ones():
    assert telemetry.DURATION_BUCKETS == (
        0, 0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 0.8, 1, 2.5, 5, 7.5, 10,
    )  # fmt: skip
