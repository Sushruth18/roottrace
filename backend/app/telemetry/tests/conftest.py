"""Telemetry test helpers: recorded responses served through httpx.MockTransport.

Fixtures in fixtures/ were captured from the live kind cluster on 2026-12-03 by
fixtures/capture.py (GET only, cut down, stack traces replaced).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "live: needs the kind cluster and host ports; skipped when unreachable",
    )


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class Recorder:
    """A MockTransport that answers from a route table and records every request."""

    def __init__(
        self, routes: dict[str, Callable[[httpx.Request], httpx.Response] | Any]
    ):
        self.routes = routes
        self.requests: list[httpx.Request] = []
        self.transport = httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        for prefix in sorted(self.routes, key=len, reverse=True):
            if (
                path == prefix
                or path.startswith(prefix.rstrip("*"))
                and prefix.endswith("*")
            ):
                route = self.routes[prefix]
                if callable(route):
                    return route(request)
                if isinstance(route, httpx.Response):
                    return route
                return httpx.Response(200, json=route)
        return httpx.Response(404, json={"message": f"no route {path}"})

    @property
    def methods(self) -> set[str]:
        return {r.method for r in self.requests}

    def params(self, path: str) -> list[dict[str, str]]:
        return [dict(r.url.params) for r in self.requests if r.url.path == path]


NS = "shop"
JAEGER_ERROR_TRACE_ID = load("jaeger_error_trace.json")["result"]["resourceSpans"][0][
    "scopeSpans"
][0]["spans"][0]["traceId"]


def store_routes() -> dict[str, Any]:
    """Routes for all four stores, from the recorded fixtures."""

    def traces(request: httpx.Request) -> httpx.Response:
        if "query.attributes" in request.url.params:
            return httpx.Response(200, json=load("jaeger_error_trace.json"))
        return httpx.Response(200, json=load("jaeger_find.json"))

    def one_trace(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(JAEGER_ERROR_TRACE_ID):
            return httpx.Response(200, json=load("jaeger_error_trace.json"))
        return httpx.Response(
            404, json={"error": {"httpCode": 404, "message": "No traces found"}}
        )

    def pod_log(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("previous") == "true":
            return httpx.Response(
                400,
                json={
                    "kind": "Status",
                    "message": "previous terminated container not found",
                },
            )
        return httpx.Response(
            200, text='{"level": "INFO", "message": "ok"}\nplain line\n'
        )

    def loki(request: httpx.Request) -> httpx.Response:
        if "count_over_time" in request.url.params.get("query", ""):
            ts = int(request.url.params["end"]) // 1_000_000_000
            return httpx.Response(200, json={"status": "success", "data": {
                "resultType": "matrix",
                "result": [{"metric": {"service_name": "gateway"}, "values": [[ts, "3"]]}],
            }})  # fmt: skip
        return httpx.Response(200, json=load("loki_streams.json"))

    return {
        "/api/v1/query_range": load("prom_query_range.json"),
        "/api/v1/query": load("prom_query.json"),
        "/api/v1/alerts": load("prom_alerts.json"),
        "/api/v1/rules": load("prom_rules.json"),
        "/-/ready": httpx.Response(200, text="Prometheus Server is Ready.\n"),
        "/loki/api/v1/query_range": loki,
        "/ready": httpx.Response(200, text="ready\n"),
        "/api/v3/services": load("jaeger_services.json"),
        "/api/v3/traces": traces,
        "/api/v3/traces/*": one_trace,
        "/api/dependencies": load("jaeger_dependencies.json"),
        "/readyz": httpx.Response(200, text="ok"),
        f"/api/v1/namespaces/{NS}/pods": load("k8s_pods.json"),
        f"/api/v1/namespaces/{NS}/pods/*": pod_log,
        f"/api/v1/namespaces/{NS}/events": load("k8s_events.json"),
        f"/apis/apps/v1/namespaces/{NS}/deployments": load("k8s_deployments.json"),
        f"/apis/apps/v1/namespaces/{NS}/replicasets": load("k8s_replicasets.json"),
        f"/api/v1/namespaces/{NS}/configmaps": load("k8s_configmaps.json"),
    }


TOKEN_KUBECONFIG = """
apiVersion: v1
kind: Config
clusters:
  - name: kind-test
    cluster: {server: "https://127.0.0.1:6443"}
users:
  - name: reader
    user: {token: not-a-real-token-0123456789}
contexts:
  - name: reader
    context: {cluster: kind-test, user: reader, namespace: shop}
current-context: reader
"""


@pytest.fixture
def kubeconfig(tmp_path: Path) -> Path:
    path = tmp_path / "reader.kubeconfig"
    path.write_text(TOKEN_KUBECONFIG, encoding="utf-8")
    return path


@pytest.fixture
def recorder() -> Recorder:
    return Recorder(store_routes())


@pytest.fixture
def live_source(recorder: Recorder, kubeconfig: Path):
    """A LiveTelemetrySource whose four clients all talk to the MockTransport."""
    from app.telemetry.jaeger import JaegerClient
    from app.telemetry.k8s import K8sClient, KubeConfig
    from app.telemetry.loki import LokiClient
    from app.telemetry.prometheus import PrometheusClient
    from app.telemetry.source import LiveTelemetrySource

    t = recorder.transport
    return LiveTelemetrySource(
        PrometheusClient("http://prom.test", 5, transport=t),
        LokiClient("http://loki.test", 5, transport=t),
        JaegerClient("http://jaeger.test", 5, transport=t),
        K8sClient(KubeConfig.load(kubeconfig), 5, transport=t),
        namespace=NS,
    )
