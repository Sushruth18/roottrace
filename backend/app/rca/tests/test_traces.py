"""app/rca/traces.py: O, T, edge gaps, version split. No network."""

from __future__ import annotations

import math
import random
from datetime import UTC, datetime, timedelta

from app.rca.traces import (
    added_self_time_shares,
    edge_gaps,
    error_origin_shares,
    version_split,
)
from app.telemetry.models import Span, Trace

T0 = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)


def span(
    tid: str,
    sid: str,
    parent: str | None,
    service: str,
    name: str,
    kind: str,
    start_ms: float,
    end_ms: float,
    *,
    error: bool = False,
    version: str | None = None,
    base: datetime = T0,
) -> Span:
    attrs = {"service.version": version} if version else {}
    return Span(
        trace_id=tid,
        span_id=sid,
        parent_span_id=parent,
        service=service,
        name=name,
        kind=kind,
        start=base + timedelta(milliseconds=start_ms),
        end=base + timedelta(milliseconds=end_ms),
        duration_ms=end_ms - start_ms,
        status="error" if error else "ok",
        attributes=attrs,
    )


def request(
    n: int,
    *,
    pay_v: str = "p1",
    pay_err: bool = False,
    pay_ms: float = 20.0,
    order_v: str = "o1",
    timeout: bool = False,
    propagate: bool = True,
    gap_ms: float = 2.0,
) -> Trace:
    """gateway -> order -> payment, one request at T0 + n seconds."""
    tid = f"{n:032x}"
    base = T0 + timedelta(seconds=n)
    failed = pay_err or timeout
    up_err = failed and propagate
    p_start = 10.0 + gap_ms
    oc_end = p_start + pay_ms + gap_ms
    spans = [
        span(tid, "g", None, "gateway", "GET /checkout", "server", 0, 100,
             error=up_err, version="g1", base=base),
        span(tid, "gc", "g", "gateway", "POST order", "client", 2, 98,
             error=up_err, version="g1", base=base),
        span(tid, "o", "gc", "order", "POST /orders", "server", 4, 96,
             error=up_err, version=order_v, base=base),
        span(tid, "oc", "o", "order", "POST payment", "client", 10, oc_end,
             error=failed, version=order_v, base=base),
    ]  # fmt: skip
    if not timeout:
        spans.append(
            span(tid, "p", "oc", "payment", "POST /pay", "server", p_start,
                 p_start + pay_ms, error=pay_err, version=pay_v, base=base)
        )  # fmt: skip
    return Trace(trace_id=tid, spans=sorted(spans, key=lambda s: (s.start, s.span_id)))


def shuffled(traces: list[Trace], seed: int) -> list[Trace]:
    rng = random.Random(seed)
    out = []
    for t in traces:
        spans = t.spans[:]
        rng.shuffle(spans)
        out.append(Trace(trace_id=t.trace_id, spans=spans))
    rng.shuffle(out)
    return out


# ------------------------------------------------------------------ O


def test_origin_is_payment_when_its_server_span_errors():
    r = error_origin_shares([request(1, pay_err=True), request(2)])
    assert r.shares == {"payment": 1.0}
    assert r.n_error_traces == 1
    assert r.n_traces_seen == 2
    assert r.low_sample


def test_client_timeout_without_server_span_blames_the_caller():
    r = error_origin_shares([request(i, timeout=True) for i in range(5)])
    assert r.shares == {"order": 1.0}
    assert r.n_error_traces == 5 and not r.low_sample


# ------------------------------------------------------------------ T


def _parent_with_children(tid: str, children: list[tuple[float, float]]) -> Trace:
    spans = [span(tid, "g", None, "gateway", "GET /x", "server", 0, 100)]
    spans += [
        span(tid, f"c{i}", "g", "order", "POST /o", "server", a, b)
        for i, (a, b) in enumerate(children)
    ]
    return Trace(trace_id=tid, spans=spans)


def test_parallel_overlapping_children_counted_once():
    base = [_parent_with_children("b" * 32, [(5, 95)])]  # gateway self 10
    inc = [_parent_with_children("a" * 32, [(10, 60), (40, 90)])]  # union 80: self 20
    r = added_self_time_shares(base, inc)
    assert r.added_ms == {"gateway": 10.0, "order": 0.0}
    assert r.shares == {"gateway": 1.0, "order": 0.0}
    assert r.new_operations_count == 0


def test_t_shares_sum_to_one():
    base = [request(i) for i in range(5)]
    inc = [request(10 + i, pay_ms=60.0) for i in range(5)]
    r = added_self_time_shares(base, inc)
    assert math.isclose(math.fsum(r.shares.values()), 1.0)
    assert r.shares["payment"] == 1.0  # order's self-time is unchanged


def test_t_is_zero_when_nothing_added_and_gap_stays_out_of_t():
    base = [request(i, gap_ms=2.0) for i in range(5)]
    inc = [request(10 + i, gap_ms=30.0) for i in range(5)]
    # order's server self-time shrinks, payment unchanged; the client gap grows
    r = added_self_time_shares(base, inc)
    assert r.total_added_ms == 0.0
    assert all(v == 0.0 for v in r.shares.values())
    gaps = {g.callee: g for g in edge_gaps(base, inc)}
    assert gaps["payment"].network_gap_ms_added == 56.0  # (20+60) - (20+4)
    assert gaps["order"].network_gap_ms_added == 0.0


def test_medians_stand_next_to_the_means_and_one_stuck_call_moves_only_the_mean():
    base = [request(i) for i in range(5)]  # payment: 20 ms of its own, gap 4 ms
    inc = [request(10 + i) for i in range(4)] + [request(20, pay_ms=60.0, gap_ms=9.0)]
    r = added_self_time_shares(base, inc)
    assert r.added_ms["payment"] == 8.0  # the mean, as before
    assert r.added_median_ms["payment"] == 0.0
    gaps = {g.callee: g for g in edge_gaps(base, inc)}
    assert math.isclose(gaps["payment"].network_gap_ms_added, 2.8)  # the mean moved
    assert gaps["payment"].baseline_median_ms == 4.0
    assert gaps["payment"].incident_median_ms == 4.0


def test_added_median_uses_the_same_floors_as_the_mean():
    base = [request(i, pay_ms=100.0) for i in range(5)]
    for pay_ms, added in ((115.0, 0.0), (125.0, 25.0)):  # the floor is 20% of 100
        inc = [request(10 + i, pay_ms=pay_ms) for i in range(5)]
        assert added_self_time_shares(base, inc).added_median_ms["payment"] == added


def test_medians_without_a_baseline():
    inc = [request(1, pay_ms=60.0)]
    assert set(added_self_time_shares([], inc).added_median_ms.values()) == {0.0}
    gaps = {g.callee: g for g in edge_gaps([], inc)}
    assert gaps["payment"].baseline_median_ms is None
    assert gaps["payment"].incident_median_ms == 4.0


def test_missing_baseline_is_flagged():
    r = added_self_time_shares([], [request(1, pay_ms=60.0)])
    assert r.baseline_traces_missing
    assert set(r.shares) == {"gateway", "order", "payment"}
    assert all(v == 0.0 for v in r.shares.values())


def test_new_operation_counts_fully_and_is_counted():
    base = [request(1)]
    extra = span("c" * 32, "x", None, "inventory", "GET /stock", "server", 0, 7)
    inc = [request(2), Trace(trace_id="c" * 32, spans=[extra])]
    r = added_self_time_shares(base, inc)
    assert r.new_operations_count == 1
    assert r.added_ms["inventory"] == 7.0
    assert r.shares["inventory"] == 1.0


# ------------------------------------------------------------------ version split


def test_new_version_worse():
    base = [request(i, pay_v="p1") for i in range(5)]
    inc = [request(10 + i, pay_v="p1") for i in range(5)]
    inc += [request(20 + i, pay_v="p2", pay_err=i < 3) for i in range(5)]
    (split,) = version_split(inc, base)
    assert split.service == "payment"
    assert split.new_version == "p2" and split.new_version_source == "baseline"
    assert split.verdict == "worse"
    p2 = next(v for v in split.versions if v.version == "p2")
    assert p2.span_count == 5 and p2.error_rate == 0.6
    assert split.old_pooled.error_rate == 0.0


def test_fewer_than_five_spans_is_inconclusive():
    inc = [request(i, pay_v="p1") for i in range(5)]
    inc += [request(20 + i, pay_v="p2", pay_err=True) for i in range(3)]
    (split,) = version_split(inc, [], {"payment": "p2"})
    assert split.new_version_source == "hint"
    assert split.verdict == "inconclusive"


def test_one_version_only_is_not_listed():
    assert version_split([request(i, pay_err=True) for i in range(6)], []) == ()


def test_callers_client_errors_do_not_blame_callers_version():
    # order o2's client spans error because payment fails; order's own entry
    # (server) spans succeed, so o2 is not worse.
    base = [request(i, order_v="o1") for i in range(5)]
    inc = [request(10 + i, order_v="o1") for i in range(5)]
    inc += [
        request(20 + i, order_v="o2", pay_err=True, propagate=False) for i in range(5)
    ]
    (split,) = version_split(inc, base)
    assert split.service == "order"
    assert split.new_version == "o2"
    assert all(v.error_rate == 0.0 for v in split.versions)
    assert split.verdict == "not_worse"


def test_unknown_new_version_is_inconclusive():
    inc = [request(i, pay_v="p1") for i in range(5)]
    inc += [request(20 + i, pay_v="p2") for i in range(5)]
    (split,) = version_split(inc, [])  # both absent from baseline, no hint
    assert split.new_version is None and split.verdict == "inconclusive"


# ------------------------------------------------------------------ order


def test_shuffling_gives_identical_output():
    base = [request(i, gap_ms=2.0) for i in range(6)]
    inc = [request(10 + i, pay_v="p1", pay_ms=25.0, gap_ms=9.0) for i in range(6)]
    inc += [
        request(20 + i, pay_v="p2", pay_err=i % 2 == 0, pay_ms=47.5) for i in range(6)
    ]
    inc += [request(30 + i, timeout=True) for i in range(3)]
    ref = (
        error_origin_shares(inc),
        added_self_time_shares(base, inc),
        edge_gaps(base, inc),
        version_split(inc, base),
    )
    for seed in range(5):
        b, i = shuffled(base, seed), shuffled(inc, seed + 100)
        got = (
            error_origin_shares(i),
            added_self_time_shares(b, i),
            edge_gaps(b, i),
            version_split(i, b),
        )
        assert got == ref


# ------------------------------------------------------------------ T noise floor


def test_added_self_time_below_absolute_floor_is_ignored():
    base = [request(i) for i in range(5)]  # payment self 20 ms
    inc = [request(10 + i, pay_ms=24.0) for i in range(5)]  # +4 ms < 5 ms
    r = added_self_time_shares(base, inc)
    assert r.total_added_ms == 0.0
    assert all(v == 0.0 for v in r.shares.values())


def test_added_self_time_below_relative_floor_is_ignored():
    base = [request(i, pay_ms=100.0) for i in range(5)]
    inc = [request(10 + i, pay_ms=115.0) for i in range(5)]  # +15 < 20% of 100
    assert added_self_time_shares(base, inc).total_added_ms == 0.0
    inc = [request(10 + i, pay_ms=125.0) for i in range(5)]  # +25 >= 20
    r = added_self_time_shares(base, inc)
    assert r.added_ms["payment"] == 25.0 and r.shares["payment"] == 1.0
