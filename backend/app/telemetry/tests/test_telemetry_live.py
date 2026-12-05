"""Integration tests against the kind cluster (marker `live`); skipped when unreachable.

cd backend && uv run pytest -m live -rs app/telemetry/tests
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.config import get_settings
from app.telemetry.errors import TelemetryUnavailable
from app.telemetry.jaeger import JaegerClient, span_path
from app.telemetry.k8s import K8sClient, KubeConfig, KubeConfigError
from app.telemetry.loki import LokiClient, parse_shoplite_line
from app.telemetry.prometheus import PrometheusClient

pytestmark = pytest.mark.live
S = get_settings()
TIMEOUT = S.telemetry_timeout_s


def _need(client) -> None:
    if client.health() != "available":
        pytest.skip(f"{type(client).__name__}: store unreachable")


@pytest.fixture(scope="module")
def reader() -> K8sClient:
    try:
        client = K8sClient(KubeConfig.load(S.k8s_kubeconfig), TIMEOUT)
    except KubeConfigError as exc:
        pytest.skip(str(exc))
    _need(client)
    return client


def test_prometheus_live() -> None:
    prom = PrometheusClient(S.prometheus_url, TIMEOUT)
    _need(prom)
    now = prom.query("time()", datetime.now(UTC))
    assert now and now[0].points
    end = now[0].points[0].at
    series = prom.query_range(
        "sum by (service_name) (rate(http_server_request_duration_seconds_count[1m]))",
        end - timedelta(minutes=5),
        end,
        30,
    )
    assert {s.labels.get("service_name") for s in series} >= {"gateway", "payment"}
    assert {r.name for r in prom.rules()} >= {"HighErrorRate", "LatencyP95High"}
    assert isinstance(prom.alerts(), list)


def test_loki_live() -> None:
    loki = LokiClient(S.loki_url, TIMEOUT)
    _need(loki)

    end = datetime.now(UTC)
    entries = loki.query_range(
        '{service_name="gateway"}', end - timedelta(minutes=5), end, 5
    )
    assert entries, (
        "no gateway log lines in the last 5 minutes (is the load generator on?)"
    )
    parsed = parse_shoplite_line(entries[-1].line)
    assert parsed is not None and parsed.service == "gateway"


def test_jaeger_live() -> None:
    jaeger = JaegerClient(S.jaeger_url, TIMEOUT)
    _need(jaeger)

    services = jaeger.services()
    assert "gateway" in services and "jaeger" not in services
    end = datetime.now(UTC)
    traces = jaeger.find_traces("gateway", end - timedelta(minutes=5), end, limit=3)
    assert 1 <= len(traces) <= 3
    full = jaeger.get_trace(traces[0].trace_id)
    assert full is not None and full.trace_id == traces[0].trace_id
    assert span_path(full, "slow")[0].service == "gateway"
    deps = jaeger.dependencies(end, timedelta(minutes=5))
    assert ("gateway", "order") in {(d.parent, d.child) for d in deps}


def test_reader_lists_pods_events_and_rollouts(reader: K8sClient) -> None:
    pods = reader.pods()
    assert {p.app for p in pods} >= {"gateway", "payment", "postgres"}
    # After an S4 run, Chaos Mesh's PodNetworkChaos events stay in shop for an hour:
    # they may be dropped (counted), never returned.
    events = reader.events()
    shown = json.dumps(events.model_dump(mode="json")["events"]).lower()
    assert "chaos" not in shown
    rss = reader.replicasets()
    assert any(r.owner == "payment" and r.commit for r in rss)
    assert {d.name for d in reader.deployments()} >= {"payment", "order"}
    assert "order-config" in {c.name for c in reader.configmaps()}
    pod = next(p for p in pods if p.app == "payment")
    assert reader.pod_logs(pod.name, previous=False, tail=1).available


def test_reader_cannot_read_secrets(reader: K8sClient) -> None:
    with pytest.raises(TelemetryUnavailable, match="HTTP 403"):
        reader.http.get_json(f"/api/v1/namespaces/{S.k8s_namespace}/secrets")


def test_reader_cannot_delete_even_dry_run(reader: K8sClient) -> None:
    """Server-side dry run: the API server checks RBAC and changes nothing.
    Sent with plain httpx: the product client has no DELETE at all."""
    pod = next(p for p in reader.pods() if p.app == "payment")
    cfg = KubeConfig.load(S.k8s_kubeconfig)
    with httpx.Client(
        base_url=cfg.server, verify=cfg.ssl_context(), timeout=TIMEOUT
    ) as c:
        r = c.delete(
            f"/api/v1/namespaces/{S.k8s_namespace}/pods/{pod.name}",
            params={"dryRun": "All"},
            headers={"Authorization": f"Bearer {cfg.token}"},
        )
    assert r.status_code == 403, r.status_code
    assert pod.name in {p.name for p in reader.pods()}
