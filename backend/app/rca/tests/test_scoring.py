"""app/rca/scoring.py and pack_adapter.py. No network."""

from __future__ import annotations

import math
import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.rca import config
from app.rca.pack_adapter import to_pack_candidates
from app.rca.scoring import Partial, RcaInputs, combine, score_candidates
from app.rca.types import ChangeRecord, ErrorEvent, LogTemplate, SignalInput
from app.telemetry.errors import TelemetryMissing
from app.telemetry.models import K8sEvent, Point, Series, Span, Trace

WS = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)  # window start (first alert 10:15)
ADJ = {"gateway": ["order"], "order": ["payment"]}
SERVICES = ("gateway", "order", "payment", "catalog")


def t(m: int, s: int = 0) -> datetime:
    return WS + timedelta(minutes=m, seconds=s)


# ------------------------------------------------------------------ weights


def test_weights_sum_to_one_and_d_is_point_two():
    positive = [config.W_A, config.W_O, config.W_T, config.W_E, config.W_K, config.W_C]
    assert all(w > 0 for w in positive)
    assert math.isclose(math.fsum(positive), 1.0)
    assert config.W_D == 0.20


# ------------------------------------------------------------------ golden (combine layer)

GOLDEN = {  # service: (A, O, T, K, onset, E, C, D, score)
    "payment": (0.78, 0.00, 0.91, 0, t(4, 25), 1.00, 0.905, 0, 0.57),
    "order": (0.84, 0.94, 0.05, 0, t(4, 40), 0.92, 0.0, 1, 0.39),
    "gateway": (0.91, 0.00, 0.02, 0, t(4, 45), 0.89, 0.0, 1, 0.16),
    "catalog": (0.04, 0.00, 0.00, 0, None, 0.00, 0.0, 0, 0.01),
}
GOLDEN_CHANGES = [
    ChangeRecord(service="payment", kind="rollout", at=t(3, 55), initial_deploy=False),
    ChangeRecord(service="catalog", kind="rollout", at=t(1, 10), initial_deploy=False),
]


def test_golden_worked_example():
    parts = [
        Partial(service=s, A=a, O=o, T=tt, K=k, onset_ts=on)
        for s, (a, o, tt, k, on, *_rest) in GOLDEN.items()
    ]
    ranked, _ = combine(parts, ADJ, GOLDEN_CHANGES)
    assert [c.service for c in ranked] == ["payment", "order", "gateway", "catalog"]
    for c in ranked:
        *_, e, cc, d, score = GOLDEN[c.service]
        assert abs(c.E - e) < 0.005, c.service
        assert abs(c.C - cc) < 0.005, c.service
        assert c.D == d, c.service
        assert abs(c.score - score) < 0.005, (c.service, c.score)


def test_distant_callee_does_not_explain_when_direct_callee_has_no_onset():
    parts = [
        Partial(service="gateway", A=0.9, O=0.0, T=0.0, K=0, onset_ts=t(4, 45)),
        Partial(service="order", A=0.0, O=0.0, T=0.0, K=0, onset_ts=None),
        Partial(service="payment", A=0.8, O=0.5, T=0.9, K=0, onset_ts=t(4, 25)),
    ]
    ranked, _ = combine(parts, ADJ, [])
    assert {c.service: c.D for c in ranked} == {"gateway": 0, "order": 0, "payment": 0}


def test_cycles_and_equal_onsets():
    parts = [
        Partial(service="a", A=0.5, O=0.0, T=0.0, K=0, onset_ts=t(4)),
        Partial(service="b", A=0.5, O=0.9, T=0.9, K=0, onset_ts=t(4)),
    ]
    ranked, _ = combine(parts, {"a": ["b", "a"], "b": ["a"]}, [])
    assert all(c.D == 0 for c in ranked)  # equal onset is not strictly earlier


def test_ranking_ties_onset_then_name():
    parts = [
        Partial(service="z", A=0.4, O=0, T=0, K=0, onset_ts=None),
        Partial(service="y", A=0.4, O=0, T=0, K=0, onset_ts=None),
    ]
    ranked, _ = combine(parts, {}, [])
    assert [c.service for c in ranked] == ["y", "z"]


# ------------------------------------------------------------------ builders

DENOM = config.MAD_SCALE * 0.01 + config.EPS["latency_p95"]


def latency(
    service: str, z: float | None, level: float = 0.1, step_at: int = 5
) -> SignalInput:
    """Baseline level +- 0.01 (MAD 0.01); from step_at on, z robust sigmas higher."""
    pts = [
        Point(at=t(-30 + i), value=level + 0.01 * ((i * 7) % 5 - 2)) for i in range(30)
    ]
    for m in range(15):
        bump = z * DENOM if z is not None and m >= step_at else 0.0
        pts.append(Point(at=t(m), value=level + 0.01 * ((m * 3) % 5 - 2) * 0.5 + bump))
    return SignalInput(
        service=service, signal="latency_p95", series=Series(labels={}, points=pts)
    )


def burst(service: str, start: datetime, source: str) -> list[ErrorEvent]:
    return [
        ErrorEvent(service=service, at=start + timedelta(seconds=5 * i), source=source)
        for i in range(4)
    ]


def sp(tid, sid, parent, service, name, kind, start, end, base, error=False) -> Span:
    return Span(
        trace_id=tid,
        span_id=sid,
        parent_span_id=parent,
        service=service,
        name=name,
        kind=kind,
        start=base + timedelta(milliseconds=start),
        end=base + timedelta(milliseconds=end),
        duration_ms=round(end - start, 3),
        status="error" if error else "ok",
    )


def request(n: int, base: datetime, *, pay_ms: float = 20.0, o_pad: float = 62.0,
            g_pad: float = 2.0, timeout_at: float | None = None) -> Trace:  # fmt: skip
    """gateway -> order -> payment. With timeout_at, order's client gives up after
    timeout_at ms while payment's server span keeps running (it outlives the call)."""
    tid = f"{n:032x}"
    base = base + timedelta(seconds=n % 600)
    p_end = 12.0 + pay_ms
    err = timeout_at is not None
    oc_end = 10.0 + timeout_at if err else p_end + 2.0
    o_end = oc_end + (6.0 if err else o_pad)
    spans = [
        sp(tid, "g", None, "gateway", "GET /checkout", "server", 0, o_end + 2 * g_pad, base, err),
        sp(tid, "gc", "g", "gateway", "POST order", "client", 2, o_end + g_pad, base, err),
        sp(tid, "o", "gc", "order", "POST /orders", "server", 4, o_end, base, err),
        sp(tid, "oc", "o", "order", "POST payment", "client", 10, oc_end, base, err),
        sp(tid, "p", "oc", "payment", "POST /pay", "server", 12, p_end, base),
    ]  # fmt: skip
    return Trace(trace_id=tid, spans=spans)


def worked_inputs() -> RcaInputs:
    baseline = [request(i, t(-20)) for i in range(30)]
    incident = [request(100 + i, t(5), pay_ms=300.0) for i in range(10)]
    incident += [
        request(200 + i, t(5), pay_ms=800.0, timeout_at=500.0) for i in range(20)
    ]
    return RcaInputs(
        window_start=WS,
        services=SERVICES,
        signals=[
            latency("payment", 7.8),
            latency("order", 8.4),
            latency("gateway", 9.1),
            latency("catalog", None),
        ],
        error_events=[
            *burst("payment", t(4, 25), "log"),
            *burst("order", t(4, 40), "trace"),
            *burst("gateway", t(4, 45), "trace"),
        ],
        baseline_traces=baseline,
        incident_traces=incident,
        log_templates=[
            LogTemplate(
                service="order",
                template="timeout calling payment after <*> ms",
                count_window=40,
            )
        ],
        changes=[
            ChangeRecord(
                service="payment",
                kind="rollout",
                at=t(3, 55),
                old_version="1.4.0",
                new_version="1.5.0",
                revision=7,
                initial_deploy=False,
            ),
            ChangeRecord(
                service="catalog",
                kind="rollout",
                at=t(1, 10),
                revision=3,
                initial_deploy=False,
            ),
        ],
        adjacency=ADJ,
    )


# ------------------------------------------------------------------ end to end


def test_worked_example_end_to_end():
    r = score_candidates(worked_inputs())
    by = {c.service: c for c in r.candidates}
    assert [c.service for c in r.candidates] == [
        "payment",
        "order",
        "gateway",
        "catalog",
    ]
    assert by["payment"].onset_ts < by["order"].onset_ts < by["gateway"].onset_ts
    assert by["catalog"].onset_ts is None
    assert by["payment"].onset_ts == t(4, 25) and by["payment"].onset_source == "log"
    assert {s: c.D for s, c in by.items()} == {
        "payment": 0, "order": 1, "gateway": 1, "catalog": 0
    }  # fmt: skip
    assert all(c.K == 0 for c in r.candidates)
    assert 0.85 <= by["payment"].C <= 0.95
    assert by["catalog"].C == 0.0
    for s, c in by.items():
        assert abs(c.score - GOLDEN[s][-1]) < 0.1, (s, c.score)
    # the timeout template is reported, without a hint and without K
    assert [(x.service, x.kind, x.hint) for x in r.log_signatures] == [
        ("order", "timeout", None)
    ]


def test_cut_timeout_control_caller_ranks_first():
    """order's own client timeout was cut; payment is healthy (no onset)."""
    baseline = [request(i, t(-20)) for i in range(30)]
    incident = [request(100 + i, t(5), timeout_at=5.0) for i in range(20)]
    inputs = RcaInputs(
        window_start=WS,
        services=SERVICES,
        signals=[
            latency("payment", None),
            latency("order", 8.0),
            latency("gateway", 8.0),
            latency("catalog", None),
        ],
        error_events=[
            *burst("order", t(4, 30), "trace"),
            *burst("gateway", t(4, 35), "trace"),
        ],
        baseline_traces=baseline,
        incident_traces=incident,
        log_templates=[
            LogTemplate(
                service="order", template="timeout calling payment after <*> ms"
            )
        ],
        adjacency=ADJ,
    )
    r = score_candidates(inputs)
    by = {c.service: c for c in r.candidates}
    assert r.candidates[0].service == "order"
    assert by["order"].D == 0
    assert by["payment"].onset_ts is None
    assert by["gateway"].D == 1


LEVELS = {  # signal: (level, the other services use the same)
    "latency_p95": 0.1,
    "error_ratio_5xx": 0.01,
    "request_rate": 50.0,
    "cpu": 0.2,
    "memory": 200 * 1024 * 1024,
}


def quiet_inputs(seed: int) -> RcaInputs:
    rng = random.Random(seed)

    def jit(x: float) -> float:
        return x * (1 + rng.gauss(0, 0.10))

    signals = [
        SignalInput(
            service=s,
            signal=name,
            series=Series(
                labels={},
                points=[Point(at=t(m), value=jit(level)) for m in range(-30, 15)],
            ),
        )
        for s in SERVICES
        for name, level in LEVELS.items()
    ]

    def traces(start: int, base: datetime) -> list[Trace]:
        return [
            request(start + i, base, pay_ms=jit(20.0), o_pad=jit(62.0), g_pad=jit(2.0))
            for i in range(30)
        ]

    return RcaInputs(
        window_start=WS,
        services=SERVICES,
        signals=signals,
        baseline_traces=traces(0, t(-20)),
        incident_traces=traces(100, t(5)),
        adjacency=ADJ,
    )


def test_quiet_run_over_20_seeds():
    failures = []
    for seed in range(20):
        r = score_candidates(quiet_inputs(seed))
        for c in r.candidates:
            if c.onset_ts is not None or c.score >= 0.1:
                parts = []
                if c.onset_ts is not None:
                    parts.append(f"onset {c.onset_ts:%H:%M:%S} ({c.onset_source})")
                if c.T > 0:
                    parts.append(f"T={c.T:.2f}")
                parts.append(f"A={c.A:.2f} score={c.score}")
                failures.append(f"seed {seed} {c.service}: {', '.join(parts)}")
    assert not failures, "\n".join(failures)


def _event(reason: str, message: str, name: str, component: str) -> K8sEvent:
    return K8sEvent(
        type="Warning", reason=reason, kind="Pod", name=name, namespace="shop", count=3,
        first_at=t(4), last_at=t(6), message=message, reporting_component=component,
    )  # fmt: skip


def test_k_from_platform_signatures_only():
    base = worked_inputs()
    r = score_candidates(base)
    assert {c.service: c.K for c in r.candidates}["order"] == 0  # timeout log template
    with_events = replace(
        base,
        k8s_events=[
            _event(
                "BackOff",
                "Back-off restarting failed container app (CrashLoopBackOff)",
                "catalog-5d8f-abcde",
                "kubelet",
            ),
            _event(
                "BackOff",
                "Back-off restarting failed container app",
                "payment-7c9f-x2k8p",
                "chaos-mesh",
            ),
        ],
    )
    k = {c.service: c.K for c in score_candidates(with_events).candidates}
    assert k == {"catalog": 1.0, "payment": 0.0, "order": 0.0, "gateway": 0.0}


def _shuffled(inputs: RcaInputs, seed: int) -> RcaInputs:
    rng = random.Random(seed)

    def sh(xs):
        xs = list(xs)
        rng.shuffle(xs)
        return xs

    def sh_trace(tr: Trace) -> Trace:
        return Trace(trace_id=tr.trace_id, spans=sh(tr.spans))

    def sh_signal(s: SignalInput) -> SignalInput:
        if isinstance(s.series, TelemetryMissing):
            return s
        return SignalInput(
            service=s.service,
            signal=s.signal,
            series=Series(labels=s.series.labels, points=sh(s.series.points)),
        )

    return RcaInputs(
        window_start=inputs.window_start,
        services=sh(inputs.services),
        signals=sh(sh_signal(s) for s in inputs.signals),
        error_events=sh(inputs.error_events),
        baseline_traces=sh(sh_trace(x) for x in inputs.baseline_traces),
        incident_traces=sh(sh_trace(x) for x in inputs.incident_traces),
        k8s_events=sh(inputs.k8s_events),
        pods=sh(inputs.pods),
        log_templates=sh(inputs.log_templates),
        changes=sh(inputs.changes),
        adjacency={k: sh(v) for k, v in sh(inputs.adjacency.items())},
    )


def test_shuffling_every_input_gives_identical_output():
    base = replace(
        worked_inputs(),
        k8s_events=[_event("Evicted", "low on memory", "catalog-1", "kubelet")],
        log_templates=[
            LogTemplate(
                service="order", template="timeout calling payment after <*> ms"
            ),
            LogTemplate(service="payment", template="dial tcp <*>: connection refused"),
        ],
    )
    ref = score_candidates(base)
    for seed in range(5):
        assert score_candidates(_shuffled(base, seed)) == ref


def test_missing_telemetry_for_one_service():
    base = worked_inputs()
    missing = SignalInput(
        service="catalog",
        signal="latency_p95",
        series=TelemetryMissing(
            source="prometheus", key="catalog p95", reason="unreachable"
        ),
    )
    inputs = replace(
        base, signals=[s for s in base.signals if s.service != "catalog"] + [missing]
    )
    r = score_candidates(inputs)
    by = {c.service: c for c in r.candidates}
    assert "missing_data" in by["catalog"].flags
    assert by["catalog"].A == 0.0
    ref = {c.service: c.score for c in score_candidates(base).candidates}
    for s in ("payment", "order", "gateway"):
        assert by[s].score == ref[s]
        assert "missing_data" not in by[s].flags


# ------------------------------------------------------------------ pack adapter


def test_pack_adapter():
    inputs = replace(worked_inputs(), services=(*SERVICES, "edge-proxy"))
    pc = to_pack_candidates(score_candidates(inputs))
    assert [c.service for c in pc.candidates] == [
        "payment",
        "order",
        "gateway",
        "catalog",
    ]
    assert pc.skipped_services == ("edge-proxy",)
    assert pc.flags == ("skipped_service:edge-proxy",)
    top = pc.candidates[0]
    assert top.components.C == round(top.components.C, 3)
    assert top.onset == t(4, 25)
    assert "payment: onset from log" in pc.notes
    assert "order: onset from trace" in pc.notes


@pytest.mark.parametrize("flag", ["low_sample", "baseline_traces_missing"])
def test_pack_adapter_global_flags_once(flag):
    inputs = replace(worked_inputs(), baseline_traces=[], incident_traces=[])
    notes = to_pack_candidates(score_candidates(inputs)).notes
    text = {
        "low_sample": "low sample",
        "baseline_traces_missing": "no baseline traces",
    }[flag]
    assert sum(text in n for n in notes) == 1
