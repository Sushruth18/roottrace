"""Kubeconfig loader, event filter, topology, trace helpers and the TelemetrySource seam."""

from __future__ import annotations

import builtins
import gzip
import io
import json
import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.config import REPO_ROOT, Settings
from app.telemetry.bundle import (
    Bundle,
    BundleTelemetrySource,
    get_telemetry_source,
    read_bundle,
)
from app.telemetry.errors import TelemetryMissing
from app.telemetry.jaeger import error_origin, self_time, span_path
from app.telemetry.k8s import KubeConfig, KubeConfigError, filter_events, merge_events
from app.telemetry.models import Dependency, Span, Trace
from app.telemetry.source import (
    LiveTelemetrySource,
    RecordingTelemetrySource,
    TelemetrySource,
    call_key,
)
from app.telemetry.topology import get_topology, static_edges

from .conftest import JAEGER_ERROR_TRACE_ID, TOKEN_KUBECONFIG

END = datetime(2026, 12, 3, 2, 0, tzinfo=UTC)
START = END - timedelta(minutes=10)


# ------------------------------------------------------------------ kubeconfig


def test_kubeconfig_token_ok(kubeconfig: Path) -> None:
    cfg = KubeConfig.load(kubeconfig)
    assert cfg.server == "https://127.0.0.1:6443" and cfg.namespace == "shop"
    assert cfg.token == "not-a-real-token-0123456789"
    assert "not-a-real-token" not in repr(cfg)


@pytest.mark.parametrize(
    "user",
    [
        "{client-certificate-data: QUJD, client-key-data: QUJD}",
        "{client-certificate: /tmp/c.crt, client-key: /tmp/c.key}",
        "{exec: {command: aws, apiVersion: client.authentication.k8s.io/v1}}",
        "{username: admin, password: pw}",
    ],
)
def test_kubeconfig_refuses_non_token_auth(tmp_path: Path, user: str) -> None:
    path = tmp_path / "admin.kubeconfig"
    path.write_text(
        TOKEN_KUBECONFIG.replace("{token: not-a-real-token-0123456789}", user),
        encoding="utf-8",
    )
    with pytest.raises(KubeConfigError, match="only bearer-token kubeconfigs"):
        KubeConfig.load(path)


def test_kubeconfig_missing_and_bad(tmp_path: Path) -> None:
    with pytest.raises(KubeConfigError, match="make rbac-up"):
        KubeConfig.load(tmp_path / "nope")
    (tmp_path / "plain").write_text(
        TOKEN_KUBECONFIG.replace("https://", "http://"), encoding="utf-8"
    )
    with pytest.raises(KubeConfigError, match="https"):
        KubeConfig.load(tmp_path / "plain")


def test_kubeconfig_setting_resolves_from_repo_root(monkeypatch) -> None:
    monkeypatch.setenv("RT_K8S_KUBECONFIG", "secrets/x.kubeconfig")
    s = Settings(_env_file=None, session_secret="a", approval_hmac_key="b")
    assert s.k8s_kubeconfig == REPO_ROOT / "secrets" / "x.kubeconfig"
    assert s.k8s_namespace == "shop" and s.telemetry_timeout_s == 10


# ------------------------------------------------------------------ tooling events


def _event(name: str, **over) -> dict:
    ev = {
        "metadata": {"name": f"{name}.1", "namespace": "shop"},
        "involvedObject": {
            "kind": "Pod",
            "name": name,
            "namespace": "shop",
            "apiVersion": "v1",
        },
        "reason": "Killing",
        "message": "Stopping container",
        "count": 1,
        "firstTimestamp": "2026-12-03T01:55:00Z",
        "lastTimestamp": "2026-12-03T01:55:00Z",
        "source": {"component": "kubelet"},
        "type": "Normal",
    }
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(ev.get(key), dict):
            ev[key] = {**ev[key], **value}
        else:
            ev[key] = value
    return ev


def test_tooling_events_are_dropped_and_counted() -> None:
    items = [
        _event("payment-1"),
        _event(
            "pc-1",
            involvedObject={
                "kind": "PodChaos",
                "apiVersion": "chaos-mesh.org/v1alpha1",
            },
        ),
        _event("payment-2", reportingComponent="chaos-mesh-controller-manager"),
        _event("payment-3", source={"component": "Chaos-Mesh"}),
        _event("x", involvedObject={"namespace": "chaos-testing"}),
        _event("y", metadata={"namespace": "chaos-testing"}),
        _event("order-1", reason="OOMKilling", type="Warning"),
    ]
    result = filter_events(items, since=None)
    assert result.dropped == 5
    assert sorted(e.name for e in result.events) == ["order-1", "payment-1"]
    dumped = json.dumps(result.model_dump(mode="json")).lower()
    assert "chaos" not in dumped


def test_events_since_and_merge() -> None:
    items = [
        _event(
            "old",
            lastTimestamp="2026-12-03T00:00:00Z",
            firstTimestamp="2026-12-03T00:00:00Z",
        ),
        _event("p", count=2, lastTimestamp="2026-12-03T01:56:00Z"),
        _event(
            "p",
            count=3,
            firstTimestamp="2026-12-03T01:50:00Z",
            lastTimestamp="2026-12-03T01:58:00Z",
            message="latest",
        ),
        _event(
            "q",
            series={"count": 4, "lastObservedTime": "2026-12-03T01:59:00Z"},
            count=None,
            lastTimestamp=None,
        ),
    ]
    result = filter_events(items, since=START)
    assert "old" not in {e.name for e in result.events}
    assert [e.last_at for e in result.events] == sorted(
        e.last_at for e in result.events
    )
    merged = {e.name: e for e in merge_events(result.events)}
    assert merged["p"].count == 5 and merged["p"].message == "latest"
    assert merged["p"].first_at == datetime(2026, 12, 3, 1, 50, tzinfo=UTC)
    assert merged["p"].last_at == datetime(2026, 12, 3, 1, 58, tzinfo=UTC)
    assert merged["q"].count == 4 and merged["q"].last_at.minute == 59


# ------------------------------------------------------------------ trace helpers


def _span(
    sid: str,
    parent: str | None,
    svc: str,
    start_ms: int,
    end_ms: int,
    *,
    kind="server",
    status="ok",
    code: int | None = 200,
    name=None,
) -> Span:
    t0 = datetime(2026, 12, 3, 1, 0, tzinfo=UTC)
    attrs = {"http.response.status_code": code} if code is not None else {}
    attrs["service.version"] = "1.0.0"
    return Span(
        trace_id="t" * 32,
        span_id=sid,
        parent_span_id=parent,
        service=svc,
        name=name or f"{svc}-{sid}",
        kind=kind,
        start=t0 + timedelta(milliseconds=start_ms),
        end=t0 + timedelta(milliseconds=end_ms),
        duration_ms=end_ms - start_ms,
        status=status,
        attributes=attrs,
    )


def synthetic_trace() -> Trace:
    """gateway(0-100) -> client(5-95) -> order(10-90) -> client a(20-50) -> payment(22-48, 503)
    -> client b(30-60) -> inventory(31-59)"""
    spans = [
        _span("g", None, "gateway", 0, 100, code=502, status="error"),
        _span("gc", "g", "gateway", 5, 95, kind="client", code=502),
        _span("o", "gc", "order", 10, 90, code=502, status="error"),
        _span("oa", "o", "order", 20, 50, kind="client", code=503, status="error"),
        _span("p", "oa", "payment", 22, 48, code=503, status="error"),
        _span("ob", "o", "order", 30, 60, kind="client", code=200),
        _span("i", "ob", "inventory", 31, 59, code=200),
    ]
    return Trace(
        trace_id="t" * 32, spans=sorted(spans, key=lambda s: (s.start, s.span_id))
    )


def test_self_time_subtracts_union_of_children() -> None:
    st = self_time(synthetic_trace())
    assert st["g"] == 10  # 100 - 90
    assert st["o"] == 40  # 80 - union(20-50, 30-60) = 80 - 40
    assert st["p"] == 26 and st["i"] == 28  # leaves
    assert st["oa"] == 4  # 30 - 26


def test_error_origin_is_deepest_error_without_error_children() -> None:
    origin = error_origin(synthetic_trace())
    assert origin is not None and origin.span_id == "p" and origin.service == "payment"
    ok = Trace(trace_id="t" * 32, spans=[_span("g", None, "gateway", 0, 10)])
    assert error_origin(ok) is None


def test_span_path_matches_pack_inputs_spanstep() -> None:
    from app.ai.pack_inputs import SpanStep

    trace = synthetic_trace()
    path = span_path(trace, "error")
    assert [(s.service, s.status) for s in path] == [
        ("gateway", 502),
        ("order", 502),
        ("payment", 503),
    ]
    steps = [SpanStep(**s.model_dump()) for s in path]
    assert steps[-1].self_ms == 26 and steps[0].version == "1.0.0"
    slow = span_path(trace, "slow")
    assert [s.service for s in slow] == ["gateway", "order", "inventory"]


def test_error_origin_on_recorded_trace(live_source) -> None:
    trace = live_source.jaeger_get_trace(JAEGER_ERROR_TRACE_ID)
    path = span_path(trace, "error")
    assert path[-1].service == "gateway" and path[-1].status == "error"


# ------------------------------------------------------------------ topology


class _Deps:
    def __init__(self, deps):
        self.deps = deps

    def jaeger_dependencies(self, end, lookback):
        return self.deps


def test_topology_static_file_matches_blueprint() -> None:
    edges = {(e.caller, e.callee) for e in static_edges()}
    assert edges == {
        ("gateway", "auth"),
        ("gateway", "catalog"),
        ("gateway", "order"),
        ("order", "inventory"),
        ("order", "payment"),
        ("order", "postgres"),
        ("catalog", "postgres"),
        ("inventory", "postgres"),
    }
    assert not any(e.caller == "payment" for e in static_edges())


def test_topology_prefers_jaeger_then_falls_back() -> None:
    deps = [
        Dependency(parent="gateway", child="order", call_count=5),
        Dependency(parent="loadgen", child="gateway", call_count=9),
    ]
    topo = get_topology(_Deps(deps), START, END)
    assert topo.source == "jaeger" and [(e.caller, e.callee) for e in topo.edges] == [
        ("gateway", "order")
    ]
    empty = get_topology(_Deps([]), START, END)
    assert empty.source == "static" and "no dependencies" in empty.note
    missing = TelemetryMissing(source="jaeger", key="k", reason="timeout")
    gone = get_topology(_Deps(missing), START, END)
    assert gone.source == "static" and "timeout" in gone.note


# ------------------------------------------------------------------ the seam


def _exercise(src: TelemetrySource) -> list:
    """Every TelemetrySource call, the way a collector would make them."""
    q = "sum by (service_name) (rate(x[1m]))"
    return [
        src.now(),
        src.prom_query(q, END),
        src.prom_query_range(q, START, END, 15),
        src.prom_query_range(
            "  sum by (service_name)\n (rate(x[1m]))", START, END, 15.0
        ),
        src.prom_alerts(),
        src.loki_query_range('{service_name="payment"}', START, END, 100, "backward"),
        src.jaeger_services(),
        src.jaeger_find_traces("gateway", START, END, 2),
        src.jaeger_find_traces("gateway", START, END, 1, {"error": "true"}),
        src.jaeger_get_trace(JAEGER_ERROR_TRACE_ID),
        src.jaeger_get_trace("0" * 32),
        src.jaeger_dependencies(END, END - START),
        src.k8s_pods(),
        src.k8s_events(START - timedelta(hours=2)),
        src.k8s_deployments(),
        src.k8s_replicasets(),
        src.k8s_configmaps(),
        src.k8s_pod_logs("payment-1", previous=True),
        src.k8s_pod_logs("payment-1", previous=False, tail=10),
        src.topology(START, END),
    ]


def _fixed_clock(live: LiveTelemetrySource) -> LiveTelemetrySource:
    live._clock = lambda: END + timedelta(microseconds=400)
    return live


def test_record_bundle_replay_round_trip(live_source, tmp_path: Path) -> None:
    live = _fixed_clock(live_source)
    assert isinstance(live, TelemetrySource)
    rec = RecordingTelemetrySource(live)
    rec.health()
    recorded = _exercise(rec)
    assert recorded[0] == END  # now() truncated to the second
    assert not any(isinstance(r, TelemetryMissing) for r in recorded)
    path = tmp_path / "r-1.json.gz"
    rec.write_bundle(path, "r-1", START, END)

    replay = BundleTelemetrySource.from_file(path)
    assert isinstance(replay, TelemetrySource) and replay.mode == "bundle"
    assert replay.now() == END
    assert _exercise(replay) == recorded
    assert replay.health() == {
        s: "available" for s in ("prometheus", "loki", "jaeger", "kubernetes")
    }
    assert replay.topology(START, END).source == "jaeger"


def test_unrecorded_call_is_missing_not_an_exception(
    live_source, tmp_path: Path
) -> None:
    rec = RecordingTelemetrySource(_fixed_clock(live_source))
    rec.prom_query("up", END)
    rec.write_bundle(tmp_path / "b.json.gz", "b", START, END)
    replay = BundleTelemetrySource.from_file(tmp_path / "b.json.gz")
    assert replay.prom_query("up", END) == rec.inner.prom_query("up", END)
    for result in (
        replay.prom_query("up", END - timedelta(seconds=1)),
        replay.prom_query_range("up", START, END, 15),
        replay.loki_query_range("{}", START, END),
        replay.jaeger_find_traces("payment", START, END),
        replay.jaeger_get_trace("a" * 32),
        replay.jaeger_dependencies(END, timedelta(minutes=5)),
        replay.k8s_pods(),
        replay.k8s_events(),
        replay.k8s_pod_logs("x"),
        replay.prom_alerts(),
        replay.jaeger_services(),
    ):
        assert isinstance(result, TelemetryMissing) and not result
        assert "not recorded in bundle b" in result.reason
    assert replay.topology(START, END).source == "static"


def test_live_outage_is_recorded_as_missing(kubeconfig: Path, tmp_path: Path) -> None:
    from app.telemetry.jaeger import JaegerClient
    from app.telemetry.loki import LokiClient
    from app.telemetry.prometheus import PrometheusClient

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    t = httpx.MockTransport(down)
    live = LiveTelemetrySource(
        PrometheusClient("http://p", 5, transport=t),
        LokiClient("http://l", 5, transport=t),
        JaegerClient("http://j", 5, transport=t),
        None,
        k8s_error="kubeconfig not found",
    )
    assert live.health() == {
        s: "unreachable" for s in ("prometheus", "loki", "jaeger", "kubernetes")
    }
    rec = RecordingTelemetrySource(live)
    miss = rec.prom_query_range("up", START, END, 15)
    assert isinstance(miss, TelemetryMissing) and "ConnectError" in miss.reason
    assert rec.k8s_pods().reason == "kubeconfig not found"
    rec.health()
    rec.write_bundle(tmp_path / "o.json.gz", "o", START, END)
    replay = BundleTelemetrySource.from_file(tmp_path / "o.json.gz")
    assert replay.prom_query_range("up", START, END, 15) == miss
    assert replay.health()["prometheus"] == "unreachable"


def test_call_key_normalizes() -> None:
    a = call_key(
        "prom_query_range",
        promql="sum(x)\n  by (a)",
        start=START,
        end=END.replace(microsecond=999),
        step=15.0,
    )
    b = call_key(
        "prom_query_range", promql="sum(x) by (a)", start=START, end=END, step=15
    )
    assert a == b and "2026-12-03T02:00:00Z" in a


def test_bundle_mode_makes_no_network_calls(
    live_source, tmp_path: Path, monkeypatch
) -> None:
    rec = RecordingTelemetrySource(_fixed_clock(live_source))
    rec.health()
    expected = _exercise(rec)
    rec.write_bundle(tmp_path / "n.json.gz", "n", START, END)

    def no_network(*args, **kwargs):
        raise AssertionError("network call in bundle mode")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    monkeypatch.setattr(httpx.Client, "send", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    settings = Settings(
        _env_file=None,
        session_secret="a",
        approval_hmac_key="b",
        telemetry_source="bundle:n",
        bundle_dir=tmp_path,
    )
    src = get_telemetry_source(settings)
    assert isinstance(src, BundleTelemetrySource)
    assert _exercise(src) == expected
    src.health()


def test_bundle_source_never_opens_ground_truth(
    live_source, tmp_path: Path, monkeypatch
) -> None:
    rec = RecordingTelemetrySource(_fixed_clock(live_source))
    rec.prom_query("up", END)
    rec.write_bundle(tmp_path / "g.json.gz", "g", START, END)
    # A ground-truth-like file sitting next to the bundle.
    (tmp_path / "g.ground_truth.json").write_text('{"service": "x"}', encoding="utf-8")
    (tmp_path / "ground_truth").mkdir()
    (tmp_path / "ground_truth" / "g.json").write_text("{}", encoding="utf-8")

    opened: list[str] = []
    real_open = builtins.open

    def spy(file, *args, **kwargs):
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(io, "open", spy)
    settings = Settings(
        _env_file=None,
        session_secret="a",
        approval_hmac_key="b",
        telemetry_source="bundle:g",
        bundle_dir=tmp_path,
    )
    src = get_telemetry_source(settings)
    _exercise(src)
    src.topology(START, END)
    assert opened == [str(tmp_path / "g.json.gz")]
    assert not any("ground_truth" in p for p in opened)


def test_bundle_holds_telemetry_only(live_source, tmp_path: Path) -> None:
    rec = RecordingTelemetrySource(_fixed_clock(live_source))
    _exercise(rec)
    rec.health()
    rec.write_bundle(tmp_path / "s.json.gz", "s", START, END)
    with gzip.open(tmp_path / "s.json.gz", "rt", encoding="utf-8") as fh:
        raw = json.load(fh)
    assert set(raw) == {
        "version",
        "run_id",
        "window",
        "alerts",
        "prometheus",
        "loki",
        "loki_metrics",
        "jaeger",
        "k8s",
        "changes",
        "missing",
        "meta",
    }
    assert raw["version"] == 1 and raw["run_id"] == "s"
    text = json.dumps(raw).lower()
    for word in ("ground_truth", "ground truth", "scenario", "chaos", "inject"):
        assert word not in text
    with pytest.raises(ValueError):  # unknown top-level keys are refused
        Bundle.model_validate({**raw, "scenario": "x"})
    assert read_bundle(tmp_path / "s.json.gz").run_id == "s"


def test_write_bundle_validates_run_id_and_window(live_source, tmp_path: Path) -> None:
    rec = RecordingTelemetrySource(_fixed_clock(live_source))
    with pytest.raises(ValueError, match="run_id"):
        rec.write_bundle(tmp_path / "x.json.gz", "../evil", START, END)
    with pytest.raises(ValueError, match="window"):
        rec.write_bundle(tmp_path / "x.json.gz", "ok", END, START)


def test_get_telemetry_source_live(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        session_secret="a",
        approval_hmac_key="b",
        k8s_kubeconfig=tmp_path / "absent.kubeconfig",
    )
    src = get_telemetry_source(settings)
    assert isinstance(src, LiveTelemetrySource) and src.mode == "live"
    missing = src.k8s_pods()
    assert isinstance(missing, TelemetryMissing) and "make rbac-up" in missing.reason
    src.close()


def test_probe_report_identical_live_and_replay(live_source, tmp_path: Path) -> None:
    from app.telemetry.probe import report

    rec = RecordingTelemetrySource(_fixed_clock(live_source))
    lines, start, end = report(rec, 10)
    rec.write_bundle(tmp_path / "p.json.gz", "p", start, end)
    replay_lines, *_ = report(
        BundleTelemetrySource.from_file(tmp_path / "p.json.gz"), 10
    )
    assert replay_lines == lines
    assert not any("MISSING" in line for line in lines)
    assert any(
        "error origin: gateway client 'POST' (calls order" in line for line in lines
    )
