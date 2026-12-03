"""Dev tool: capture small raw API responses from the live stores as test fixtures.

    cd backend && uv run python -m app.telemetry.tests.fixtures.capture

GET only (through ReadOnlyHTTP), Kubernetes as roottrace-reader. Responses are cut
down (few items, stack traces replaced) and written next to this file. No token,
kubeconfig or URL with credentials is written. Run gitleaks over the folder after.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.telemetry.http import ReadOnlyHTTP
from app.telemetry.k8s import KubeConfig

HERE = Path(__file__).resolve().parent


def _save(name: str, body: Any) -> None:
    path = HERE / name
    path.write_text(json.dumps(body, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{name}: {path.stat().st_size} bytes")


def _trim_stack(body: Any) -> Any:
    if isinstance(body, dict):
        if body.get("key") == "exception.stacktrace":
            return {
                "key": "exception.stacktrace",
                "value": {"stringValue": "<trimmed>"},
            }
        return {k: _trim_stack(v) for k, v in body.items()}
    if isinstance(body, list):
        return [_trim_stack(v) for v in body]
    return body


def _rfc(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def main() -> None:
    s = get_settings()
    now = datetime.now(UTC).replace(microsecond=0)
    start = now - timedelta(minutes=15)

    prom = ReadOnlyHTTP("prometheus", s.prometheus_url, 30)
    q = (
        "sum by (service_name) (rate(http_server_request_duration_seconds_count"
        '{service_name=~"payment|order"}[1m]))'
    )
    _save(
        "prom_query_range.json",
        prom.get_json(
            "/api/v1/query_range",
            {
                "query": q,
                "start": (now - timedelta(minutes=2)).timestamp(),
                "end": now.timestamp(),
                "step": 30,
            },
        )[1],
    )
    _save(
        "prom_query.json",
        prom.get_json("/api/v1/query", {"query": q, "time": now.timestamp()})[1],
    )
    # NaN: p95 of a service with no requests.
    _save(
        "prom_query_nan.json",
        prom.get_json(
            "/api/v1/query",
            {
                "query": "histogram_quantile(0.95, sum by (le) (rate("
                'http_server_request_duration_seconds_bucket{service_name="payment",'
                'http_route="/nonexistent"}[1m]) or vector(0) * on() group_left() '
                'label_replace(vector(0), "le", "+Inf", "", "")))',
                "time": now.timestamp(),
            },
        )[1],
    )
    _save("prom_rules.json", prom.get_json("/api/v1/rules")[1])
    _save("prom_alerts.json", prom.get_json("/api/v1/alerts")[1])

    loki = ReadOnlyHTTP("loki", s.loki_url, 30)
    _save(
        "loki_streams.json",
        loki.get_json(
            "/loki/api/v1/query_range",
            {
                "query": '{service_name="payment"}',
                "start": int((now - timedelta(minutes=2)).timestamp() * 1e9),
                "end": int(now.timestamp() * 1e9),
                "limit": 3,
                "direction": "backward",
            },
        )[1],
    )

    jaeger = ReadOnlyHTTP("jaeger", s.jaeger_url, 30)
    _save("jaeger_services.json", jaeger.get_json("/api/v3/services")[1])
    base = {
        "query.service_name": "gateway",
        "query.start_time_min": _rfc(start),
        "query.start_time_max": _rfc(now),
    }
    _save(
        "jaeger_find.json",
        _trim_stack(
            jaeger.get_json("/api/v3/traces", {**base, "query.search_depth": 2})[1]
        ),
    )
    status, errs = jaeger.get_json(
        "/api/v3/traces",
        {**base, "query.search_depth": 1, "query.attributes": '{"error":"true"}'},
        ok_statuses=(200, 404),
    )
    if status == 200:
        _save("jaeger_error_trace.json", _trim_stack(errs))
    _save(
        "jaeger_dependencies.json",
        jaeger.get_json(
            "/api/dependencies",
            {"endTs": int(now.timestamp() * 1000), "lookback": 15 * 60 * 1000},
        )[1],
    )

    cfg = KubeConfig.load(s.k8s_kubeconfig)
    kube = ReadOnlyHTTP(
        "kubernetes",
        cfg.server,
        30,
        headers={"Authorization": f"Bearer {cfg.token}"},
        verify=cfg.ssl_context(),
    )
    ns = s.k8s_namespace

    def items(path: str, keep: int) -> dict[str, Any]:
        body = kube.get_json(path)[1]
        for item in body.get("items", []):
            item.get("metadata", {}).pop("managedFields", None)
        body["items"] = body.get("items", [])[:keep]
        return body

    _save("k8s_pods.json", items(f"/api/v1/namespaces/{ns}/pods", 2))
    _save("k8s_events.json", items(f"/api/v1/namespaces/{ns}/events", 3))
    _save(
        "k8s_deployments.json", items(f"/apis/apps/v1/namespaces/{ns}/deployments", 2)
    )
    _save(
        "k8s_replicasets.json", items(f"/apis/apps/v1/namespaces/{ns}/replicasets", 2)
    )
    cms = items(f"/api/v1/namespaces/{ns}/configmaps", 50)
    cms["items"] = [
        c
        for c in cms["items"]
        if c["metadata"]["name"] in ("order-config", "kube-root-ca.crt")
    ]
    for c in cms["items"]:
        if c["metadata"]["name"] == "kube-root-ca.crt":
            c["data"] = {"ca.crt": "<trimmed>"}
    _save("k8s_configmaps.json", cms)


if __name__ == "__main__":
    main()
