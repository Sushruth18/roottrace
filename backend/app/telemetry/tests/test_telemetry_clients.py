"""Parsing and request shape of the four clients, on recorded responses."""

from __future__ import annotations

import inspect
import json
import math
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.telemetry.errors import TelemetryUnavailable
from app.telemetry.http import ReadOnlyHTTP
from app.telemetry.jaeger import JaegerClient, error_origin, parse_traces
from app.telemetry.k8s import K8sClient, KubeConfig
from app.telemetry.loki import LokiClient, parse_shoplite_line
from app.telemetry.prometheus import PrometheusClient, parse_alerts

from .conftest import JAEGER_ERROR_TRACE_ID, NS, Recorder, load

T0 = datetime(2026, 12, 3, 1, 50, tzinfo=UTC)
T1 = T0 + timedelta(minutes=10)


def _prom(rec: Recorder) -> PrometheusClient:
    return PrometheusClient("http://prom.test", 5, transport=rec.transport)


# ------------------------------------------------------------------ Prometheus


def test_prom_query_range_parses_series(recorder: Recorder) -> None:
    series = _prom(recorder).query_range("q", T0, T1, 30)
    assert [s.labels for s in series] == [
        {"service_name": "order"},
        {"service_name": "payment"},
    ]
    for s in series:
        assert s.points and all(p.at.tzinfo == UTC for p in s.points)
        assert all(math.isfinite(p.value) for p in s.points)
        assert [p.at for p in s.points] == sorted(p.at for p in s.points)
    params = recorder.params("/api/v1/query_range")[0]
    assert params == {
        "query": "q",
        "start": str(T0.timestamp()),
        "end": str(T1.timestamp()),
        "step": "30",
    }


def test_prom_instant_query(recorder: Recorder) -> None:
    series = _prom(recorder).query("q", T1)
    assert len(series) == 2 and all(len(s.points) == 1 for s in series)
    assert recorder.params("/api/v1/query")[0]["time"] == str(T1.timestamp())


def test_prom_nan_and_inf_are_dropped_and_counted() -> None:
    rec = Recorder({"/api/v1/query_range": load("prom_query_nan.json")})
    by_k = {s.labels["k"]: s for s in _prom(rec).query_range("q", T0, T1, 30)}
    assert by_k["one"].points and by_k["one"].dropped_non_finite == 0
    for k in ("nan", "inf", "neginf"):
        assert by_k[k].points == [] and by_k[k].dropped_non_finite == 2
        assert by_k[k].last is None


def test_prom_alerts_and_rules(recorder: Recorder) -> None:
    assert _prom(recorder).alerts() == []  # nothing firing when recorded
    alerts = parse_alerts(
        {
            "alerts": [
                {
                    "labels": {
                        "alertname": "HighErrorRate",
                        "service_name": "order",
                        "severity": "critical",
                    },
                    "annotations": {"summary": "5xx"},
                    "state": "firing",
                    "activeAt": "2026-12-02T14:38:12.345Z",
                    "value": "1.2e-01",
                },
                {
                    "labels": {"alertname": "LatencyP95High"},
                    "state": "pending",
                    "activeAt": "0001-01-01T00:00:00Z",
                    "value": "NaN",
                },
            ]
        }
    )
    assert alerts[0].name == "HighErrorRate" and alerts[0].value == pytest.approx(0.12)
    assert alerts[0].active_at == datetime(2026, 12, 2, 14, 38, 12, 345000, tzinfo=UTC)
    assert alerts[1].active_at is None and math.isnan(alerts[1].value)
    rules = _prom(recorder).rules()
    assert {r.name for r in rules} == {"HighErrorRate", "LatencyP95High"}
    assert all(r.health == "ok" and r.type == "alerting" for r in rules)


def test_prom_bad_query_reports_prometheus_error() -> None:
    rec = Recorder(
        {
            "/api/v1/query": httpx.Response(
                400,
                json={
                    "status": "error",
                    "errorType": "bad_data",
                    "error": "parse error",
                },
            )
        }
    )
    with pytest.raises(TelemetryUnavailable, match="parse error"):
        _prom(rec).query("sum(", T1)


# ------------------------------------------------------------------ Loki


def test_loki_entries_sorted_with_labels(recorder: Recorder) -> None:
    loki = LokiClient("http://loki.test", 5, transport=recorder.transport)
    entries = loki.query_range('{service_name="payment"}', T0, T1, limit=3)
    assert len(entries) == 3
    assert [e.ts for e in entries] == sorted(e.ts for e in entries)
    assert all(e.labels["service_name"] == "payment" for e in entries)
    assert "trace_id" in entries[0].labels  # structured metadata merged in
    params = recorder.params("/loki/api/v1/query_range")[0]
    assert params["limit"] == "3" and params["direction"] == "backward"
    assert params["start"] == str(int(T0.timestamp() * 1e9))
    with pytest.raises(ValueError):
        loki.query_range("{}", T0, T1, limit=0)


def test_loki_shoplite_line_parsing(recorder: Recorder) -> None:
    loki = LokiClient("http://loki.test", 5, transport=recorder.transport)
    parsed = parse_shoplite_line(loki.query_range("{}", T0, T1, limit=3)[0].line)
    assert parsed is not None
    assert parsed.service == "payment" and parsed.level == "INFO"
    assert parsed.pod and parsed.pod.startswith("payment-")
    assert parsed.trace_id and len(parsed.trace_id) == 32
    assert parsed.ts is not None and parsed.ts.tzinfo == UTC
    assert "logger" in parsed.extras and "message" not in parsed.extras
    nested = parse_shoplite_line('{"message": "x", "ctx": {"a": 1}}')
    assert nested is not None and nested.extras == {"ctx": '{"a": 1}'}
    assert parse_shoplite_line("Traceback (most recent call last):") is None
    assert parse_shoplite_line("[1, 2]") is None


def test_loki_metric_range() -> None:
    body = {
        "status": "success",
        "data": {
            "resultType": "matrix",
            "result": [
                {"metric": {"service_name": "order"}, "values": [[1796262060, "15"]]}
            ],
        },
    }
    rec = Recorder({"/loki/api/v1/query_range": body})
    loki = LokiClient("http://loki.test", 5, transport=rec.transport)
    series = loki.metric_range("sum(count_over_time({}[1m]))", T0, T1, 60)
    assert series[0].points[0].value == 15
    with pytest.raises(ValueError, match="log query"):
        loki.query_range("sum(count_over_time({}[1m]))", T0, T1)


# ------------------------------------------------------------------ Jaeger


def _jaeger(rec: Recorder) -> JaegerClient:
    return JaegerClient("http://jaeger.test", 5, transport=rec.transport)


def test_jaeger_services_excludes_jaeger() -> None:
    rec = Recorder({"/api/v3/services": {"services": ["order", "jaeger", "auth"]}})
    assert _jaeger(rec).services() == ["auth", "order"]


def test_jaeger_find_traces_uses_v3_parameter_names(recorder: Recorder) -> None:
    traces = _jaeger(recorder).find_traces(
        "gateway", T0, T1, limit=2, attributes={"error": "true"}
    )
    params = recorder.params("/api/v3/traces")[0]
    assert params == {
        "query.service_name": "gateway",
        "query.start_time_min": "2026-12-03T01:50:00.000000Z",
        "query.start_time_max": "2026-12-03T02:00:00.000000Z",
        "query.search_depth": "2",
        "query.attributes": '{"error": "true"}',  # a JSON object, values as strings
    }
    assert [t.trace_id for t in traces] == [JAEGER_ERROR_TRACE_ID]


def test_jaeger_duration_filter_is_sent_only_when_asked() -> None:
    rec = Recorder({"/api/v3/traces": {"result": {"resourceSpans": []}}})
    _jaeger(rec).find_traces("gateway", T0, T1)
    _jaeger(rec).find_traces("gateway", T0, T1, min_duration_ms=250)
    plain, filtered = rec.params("/api/v3/traces")
    assert "query.duration_min" not in plain
    assert filtered["query.duration_min"] == "250ms"


def test_jaeger_normalizes_otlp_spans(recorder: Recorder) -> None:
    traces = _jaeger(recorder).find_traces("gateway", T0, T1, limit=2)
    assert len(traces) == 2
    for trace in traces:
        ids = {s.span_id for s in trace.spans}
        assert trace.root.parent_span_id not in ids
        assert [s.start for s in trace.spans] == sorted(s.start for s in trace.spans)
        for s in trace.spans:
            assert s.trace_id == trace.trace_id and s.service in {
                "gateway",
                "auth",
                "catalog",
                "order",
                "payment",
                "inventory",
            }
            assert s.kind in {"server", "client", "internal"}
            assert s.duration_ms == pytest.approx(
                (s.end - s.start).total_seconds() * 1e3, abs=0.01
            )
            assert set(s.attributes) <= {
                "http.route",
                "http.request.method",
                "http.response.status_code",
                "error.type",
                "server.address",
                "db.system.name",
                "service.version",
                "k8s.pod.name",
            }
            assert "url.full" not in s.attributes and "url.query" not in s.attributes
            assert s.attributes.get("service.version")
    server = [s for t in traces for s in t.spans if s.kind == "server"]
    assert all(
        isinstance(s.attributes.get("http.response.status_code"), int) for s in server
    )


def test_jaeger_error_trace_and_origin(recorder: Recorder) -> None:
    trace = _jaeger(recorder).get_trace(JAEGER_ERROR_TRACE_ID)
    assert trace is not None
    errors = [s for s in trace.spans if s.is_error]
    assert errors and all(s.status == "error" for s in errors)
    origin = error_origin(trace)
    assert origin is not None
    # gateway's client call to order timed out: no order span exists, the client
    # span is the origin and names the callee.
    assert origin.service == "gateway" and origin.kind == "client"
    assert origin.attributes["server.address"] == "order"
    assert origin.attributes["error.type"] == "ConnectTimeout"
    assert origin.events[0].exception_type == "httpx.ConnectTimeout"
    assert "Traceback" not in json.dumps(trace.model_dump(mode="json"))


def test_jaeger_missing_trace_and_bad_id(recorder: Recorder) -> None:
    assert _jaeger(recorder).get_trace("0" * 31 + "1") is None
    with pytest.raises(ValueError):
        _jaeger(recorder).get_trace("../api")
    rec = Recorder(
        {
            "/api/v3/traces": httpx.Response(
                404, json={"error": {"httpCode": 404, "message": "No traces found"}}
            )
        }
    )
    assert _jaeger(rec).find_traces("payment", T0, T1) == []


def test_jaeger_dependencies(recorder: Recorder) -> None:
    deps = _jaeger(recorder).dependencies(T1, timedelta(minutes=15))
    assert ("gateway", "order") in {(d.parent, d.child) for d in deps}
    assert all(d.call_count > 0 for d in deps)
    assert recorder.params("/api/dependencies")[0] == {
        "endTs": str(int(T1.timestamp() * 1000)),
        "lookback": str(15 * 60 * 1000),
    }


def test_parse_traces_handles_enum_names_and_missing_status() -> None:
    body = {
        "result": {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": "payment"}}
                        ]
                    },
                    "scopeSpans": [
                        {
                            "spans": [
                                {
                                    "traceId": "a" * 32,
                                    "spanId": "b" * 16,
                                    "name": "POST /charge",
                                    "kind": "SPAN_KIND_SERVER",
                                    "startTimeUnixNano": "1000000000",
                                    "endTimeUnixNano": "1500000000",
                                }
                            ]
                        }
                    ],
                }
            ]
        }
    }
    (trace,) = parse_traces(body)
    span = trace.spans[0]
    assert span.kind == "server" and span.status == "unset" and span.duration_ms == 500


# ------------------------------------------------------------------ Kubernetes


def _k8s(rec: Recorder, kubeconfig) -> K8sClient:
    return K8sClient(KubeConfig.load(kubeconfig), 5, transport=rec.transport)


def test_k8s_reads_with_bearer_token(recorder: Recorder, kubeconfig) -> None:
    k = _k8s(recorder, kubeconfig)
    pods = k.pods()
    assert (
        recorder.requests[0].headers["authorization"]
        == "Bearer not-a-real-token-0123456789"
    )
    assert recorder.requests[0].url.params["limit"] == "500"
    assert pods and pods[0].namespace == NS and pods[0].owner
    c = pods[0].containers[0]
    assert c.state == "running" and c.ready and c.started_at is not None
    assert c.last_terminated_reason == "Unknown"  # every pod after the node restart
    assert pods[0].restarts >= 1


def test_k8s_oomkilled_last_state() -> None:
    from app.telemetry.k8s import parse_pod

    pod = parse_pod(
        {
            "metadata": {
                "name": "order-1",
                "namespace": "shop",
                "labels": {"app": "order"},
            },
            "status": {
                "phase": "Running",
                "containerStatuses": [
                    {
                        "name": "order",
                        "image": "shoplite:order-2.0.0",
                        "ready": False,
                        "restartCount": 3,
                        "state": {"waiting": {"reason": "CrashLoopBackOff"}},
                        "lastState": {
                            "terminated": {
                                "reason": "OOMKilled",
                                "exitCode": 137,
                                "finishedAt": "2026-12-03T01:00:00Z",
                            }
                        },
                    }
                ],
            },
        }
    )
    c = pod.containers[0]
    assert (c.state, c.state_reason) == ("waiting", "CrashLoopBackOff")
    assert (c.last_terminated_reason, c.last_exit_code) == ("OOMKilled", 137)
    assert pod.app == "order" and pod.restarts == 3


def test_k8s_deployments_replicasets_configmaps(recorder: Recorder, kubeconfig) -> None:
    k = _k8s(recorder, kubeconfig)
    deps = k.deployments()
    assert (
        deps
        and deps[0].revision
        and deps[0].containers[0].image.startswith("shoplite:")
    )
    assert deps[0].commit and "release" in deps[0].commit
    rss = k.replicasets()
    assert rss and all(r.owner and r.revision and r.commit and r.created for r in rss)
    assert rss[0].image and rss[0].image.startswith("shoplite:")
    cms = k.configmaps()
    assert [c.name for c in cms] == ["order-config"]  # kube-root-ca.crt left out
    assert "PAYMENT_TIMEOUT_MS" in cms[0].data or cms[0].data


def test_k8s_pod_logs_previous_missing(recorder: Recorder, kubeconfig) -> None:
    k = _k8s(recorder, kubeconfig)
    prev = k.pod_logs("payment-1", previous=True, tail=50)
    assert not prev.available and "previous terminated container" in (prev.reason or "")
    cur = k.pod_logs("payment-1", previous=False, tail=50, container="payment")
    assert cur.available and cur.lines == [
        '{"level": "INFO", "message": "ok"}',
        "plain line",
    ]
    params = [r.url.params for r in recorder.requests if r.url.path.endswith("/log")]
    assert params[1]["tailLines"] == "50" and params[1]["container"] == "payment"


def test_k8s_events_parsed(recorder: Recorder, kubeconfig) -> None:
    events = _k8s(recorder, kubeconfig).events()
    assert events.dropped == 0 and events.events
    for e in events.events:
        assert e.reason and e.kind and e.name and e.count >= 1
        assert e.first_at and e.last_at and e.first_at <= e.last_at


def test_k8s_pagination() -> None:
    pages = iter(
        [
            {
                "items": [{"metadata": {"name": "a", "namespace": "shop"}}],
                "metadata": {"continue": "c1"},
            },
            {
                "items": [{"metadata": {"name": "b", "namespace": "shop"}}],
                "metadata": {},
            },
        ]
    )
    rec = Recorder(
        {
            f"/api/v1/namespaces/{NS}/configmaps": lambda r: httpx.Response(
                200, json=next(pages)
            )
        }
    )
    k = K8sClient(
        KubeConfig(server="https://k.test", namespace=NS, token="t"),
        5,
        transport=rec.transport,
    )
    assert [c.name for c in k.configmaps()] == ["a", "b"]
    assert rec.requests[1].url.params["continue"] == "c1"


# ------------------------------------------------------------------ GET only, errors


def test_every_client_call_is_a_get(recorder: Recorder, kubeconfig) -> None:
    p = _prom(recorder)
    p.query("q", T1), p.query_range("q", T0, T1, 15), p.alerts(), p.rules(), p.health()
    lk = LokiClient("http://loki.test", 5, transport=recorder.transport)
    lk.query_range("{}", T0, T1), lk.health()
    j = _jaeger(recorder)
    j.services(), j.find_traces("gateway", T0, T1), j.get_trace(JAEGER_ERROR_TRACE_ID)
    j.dependencies(T1, timedelta(minutes=5)), j.health()
    k = _k8s(recorder, kubeconfig)
    k.pods(), k.events(), k.deployments(), k.replicasets(), k.configmaps()
    k.pod_logs("p"), k.health()
    assert len(recorder.requests) == 19  # 5 Prometheus, 2 Loki, 5 Jaeger, 7 Kubernetes
    assert recorder.methods == {"GET"}


def test_read_only_http_has_no_write_method() -> None:
    public = {n for n, _ in inspect.getmembers(ReadOnlyHTTP) if not n.startswith("_")}
    assert public == {"get", "get_json", "close"}
    for cls in (K8sClient, PrometheusClient, LokiClient, JaegerClient):
        names = {n for n, _ in inspect.getmembers(cls) if not n.startswith("_")}
        assert not names & {
            "post",
            "put",
            "patch",
            "delete",
            "create",
            "update",
            "apply",
            "request",
            "send",
            "stream",
            "exec",
        }


def test_errors_never_leak_credentials_or_query() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    http = ReadOnlyHTTP(
        "prometheus",
        "http://admin:hunter2@prom.test",
        5,
        transport=httpx.MockTransport(boom),
    )
    with pytest.raises(TelemetryUnavailable) as info:
        http.get("/api/v1/query", {"query": "secret_metric"})
    text = str(info.value)
    assert info.value.source == "prometheus" and "ConnectError" in text
    assert "hunter2" not in text and "admin" not in text and "secret_metric" not in text


def test_timeout_and_http_error_become_unavailable() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    jaeger = JaegerClient("http://j.test", 5, transport=httpx.MockTransport(slow))
    with pytest.raises(TelemetryUnavailable, match="timeout on GET /api/v3/services"):
        jaeger.services()
    assert jaeger.health() == "unreachable"
    rec = Recorder(
        {
            f"/api/v1/namespaces/{NS}/pods": httpx.Response(
                403,
                json={
                    "kind": "Status",
                    "message": 'pods is forbidden: User "x" cannot list',
                },
            )
        }
    )
    k = K8sClient(
        KubeConfig(server="https://k.test", namespace=NS, token="tok-SECRET"),
        5,
        transport=rec.transport,
    )
    with pytest.raises(TelemetryUnavailable, match="HTTP 403") as info:
        k.pods()
    assert "tok-SECRET" not in str(info.value)


def test_naive_datetimes_are_refused(recorder: Recorder) -> None:
    with pytest.raises(ValueError, match="naive"):
        _prom(recorder).query("q", datetime(2026, 12, 3))
