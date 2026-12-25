"""Trace signals (blueprint: error origin, latency attribution, version split).

- error_origin_shares: O(s), via telemetry.jaeger.error_origin (one origin per trace).
- added_self_time_shares: T(s), via telemetry.jaeger.self_time.
- edge_gaps: client minus server duration per callee (network path; not in T/score).
- version_split: per-version entry error rate and self-time when two versions run.

The caller passes traces already cut to the window. Pure and order-independent:
sums use math.fsum (exactly rounded, so independent of order) and outputs are sorted.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from statistics import median

from app.rca import config
from app.rca.types import (
    EdgeGap,
    OriginShares,
    SelfTimeShares,
    VersionSplit,
    VersionStats,
)
from app.telemetry.jaeger import error_origin, self_time
from app.telemetry.models import Span, Trace

VERSION_ATTR = "service.version"


def _mean(values: list[float]) -> float | None:
    return math.fsum(values) / len(values) if values else None


def _version(span: Span) -> str | None:
    v = span.attributes.get(VERSION_ATTR)
    return str(v) if v is not None else None


def _matched_clients(trace: Trace) -> set[str]:
    """span_ids of client spans that have a server child."""
    by_id = {s.span_id: s for s in trace.spans}
    return {
        s.parent_span_id
        for s in trace.spans
        if s.kind == "server"
        and s.parent_span_id in by_id
        and by_id[s.parent_span_id].kind == "client"
    }


def _self_spans(trace: Trace) -> list[tuple[Span, float]]:
    """(span, self ms) with matched client spans left out (their self-time is the
    network gap). A client span with no children (a timeout) stays in."""
    selfs = self_time(trace)
    matched = _matched_clients(trace)
    return [(s, selfs[s.span_id]) for s in trace.spans if s.span_id not in matched]


def _entry_spans(trace: Trace) -> list[Span]:
    """Spans with no parent in the trace, or whose parent is another service."""
    by_id = {s.span_id: s for s in trace.spans}
    out = []
    for s in trace.spans:
        parent = by_id.get(s.parent_span_id or "")
        if parent is None or parent.service != s.service:
            out.append(s)
    return out


# ------------------------------------------------------------------ O


def error_origin_shares(traces: Iterable[Trace]) -> OriginShares:
    """O(s) = share of error traces whose origin service is s. Traces with no error
    span are skipped (counted in n_traces_seen only)."""
    counts: dict[str, int] = defaultdict(int)
    seen = 0
    for t in traces:
        seen += 1
        origin = error_origin(t)
        if origin is not None:
            counts[origin.service] += 1
    n = sum(counts.values())
    return OriginShares(
        shares={s: c / n for s, c in sorted(counts.items())},
        n_error_traces=n,
        n_traces_seen=seen,
        low_sample=n < config.MIN_ERROR_TRACES,
    )


# ------------------------------------------------------------------ T


def _self_by_op(traces: Iterable[Trace]) -> dict[tuple[str, str], list[float]]:
    acc: dict[tuple[str, str], list[float]] = defaultdict(list)
    for t in traces:
        for s, st in _self_spans(t):
            acc[(s.service, s.name)].append(st)
    return dict(acc)


def _added(before: float, during: float) -> float:
    """The increase, or 0 when it is under the noise floor."""
    diff = during - before
    floor = max(config.SELF_TIME_MIN_ADDED_MS, config.SELF_TIME_MIN_REL * before)
    return diff if diff >= floor else 0.0


def added_self_time_shares(
    baseline: Iterable[Trace], incident: Iterable[Trace]
) -> SelfTimeShares:
    """T(s) = share of the added mean self-time. Per (service, operation): the
    increase incident mean - baseline mean counts only when it is at least
    max(SELF_TIME_MIN_ADDED_MS, SELF_TIME_MIN_REL * baseline mean) (noise floor, a
    deliberate deviation from the plain blueprint formula); otherwise 0. An operation
    absent from the baseline has baseline mean 0. Summed per service, divided by the
    total; nothing passes the floor -> T = 0 for all and total 0. added_median_ms is
    the same sum over medians, for the verifier; it is not part of T."""
    inc = _self_by_op(incident)
    services = sorted({svc for svc, _ in inc})
    zeros = {s: 0.0 for s in services}
    base_traces = list(baseline)
    if not base_traces:
        return SelfTimeShares(
            shares=zeros,
            added_ms=zeros,
            added_median_ms=zeros,
            total_added_ms=0.0,
            new_operations_count=0,
            baseline_traces_missing=True,
        )
    base = _self_by_op(base_traces)
    added: dict[str, list[float]] = defaultdict(list)
    added_median: dict[str, list[float]] = defaultdict(list)
    new_ops = 0
    for key in sorted(inc):
        if key not in base:
            new_ops += 1
        before = base.get(key, [0.0])
        added[key[0]].append(_added(_mean(before), _mean(inc[key])))
        added_median[key[0]].append(_added(median(before), median(inc[key])))
    per = {s: math.fsum(added[s]) for s in services}
    total = math.fsum(per.values())
    return SelfTimeShares(
        shares={s: (per[s] / total if total > 0 else 0.0) for s in services},
        added_ms=per,
        added_median_ms={s: math.fsum(added_median[s]) for s in services},
        total_added_ms=total,
        new_operations_count=new_ops,
        baseline_traces_missing=False,
    )


# ------------------------------------------------------------------ edge gaps


def _gaps(traces: Iterable[Trace]) -> dict[str, list[float]]:
    out: dict[str, list[float]] = defaultdict(list)
    for t in traces:
        by_id = {s.span_id: s for s in t.spans}
        for s in t.spans:
            parent = by_id.get(s.parent_span_id or "")
            if s.kind == "server" and parent is not None and parent.kind == "client":
                out[s.service].append(parent.duration_ms - s.duration_ms)
    return out


def edge_gaps(
    baseline: Iterable[Trace], incident: Iterable[Trace]
) -> tuple[EdgeGap, ...]:
    """Per callee: mean (client duration - matching server duration), baseline and
    incident, and the added gap; the medians too, which one stuck call does not move.
    Signed: clock skew can make a gap negative."""
    b, i = _gaps(baseline), _gaps(incident)
    out = []
    for callee in sorted(set(b) | set(i)):
        bm, im = _mean(b.get(callee, [])), _mean(i.get(callee, []))
        out.append(
            EdgeGap(
                callee=callee,
                baseline_mean_ms=bm,
                incident_mean_ms=im,
                network_gap_ms_added=im - bm
                if bm is not None and im is not None
                else None,
                baseline_median_ms=median(b[callee]) if callee in b else None,
                incident_median_ms=median(i[callee]) if callee in i else None,
                n_baseline=len(b.get(callee, [])),
                n_incident=len(i.get(callee, [])),
            )
        )
    return tuple(out)


# ------------------------------------------------------------------ version split


def _stats(version: str, errors: list[bool], selfs: list[float]) -> VersionStats:
    return VersionStats(
        version=version,
        span_count=len(errors),
        error_rate=sum(errors) / len(errors) if errors else None,
        self_span_count=len(selfs),
        mean_self_ms=_mean(selfs),
    )


def version_split(
    incident: Iterable[Trace],
    baseline: Iterable[Trace],
    new_version_hints: Mapping[str, str] | None = None,
) -> tuple[VersionSplit, ...]:
    """Services with at least 2 service.version values in the incident traces.

    new = the one version absent from the baseline traces, else the hint for that
    service (e.g. ChangeRecord.new_version). old = all other versions pooled.
    worse: new error rate or mean self-time strictly higher, with at least
    MIN_VERSION_SPANS entry spans on each side; not_worse: enough spans and neither
    higher; inconclusive otherwise.
    """
    hints = new_version_hints or {}
    errors: dict[str, dict[str, list[bool]]] = defaultdict(lambda: defaultdict(list))
    selfs: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for t in incident:
        for s in _entry_spans(t):
            if (v := _version(s)) is not None:
                errors[s.service][v].append(s.is_error)
        for s, st in _self_spans(t):
            if (v := _version(s)) is not None:
                selfs[s.service][v].append(st)
    base_versions: dict[str, set[str]] = defaultdict(set)
    for t in baseline:
        for s in t.spans:
            if (v := _version(s)) is not None:
                base_versions[s.service].add(v)

    out = []
    for service in sorted(set(errors) | set(selfs)):
        versions = sorted(set(errors[service]) | set(selfs[service]))
        if len(versions) < 2:
            continue
        stats = tuple(
            _stats(v, errors[service][v], selfs[service][v]) for v in versions
        )
        absent = [v for v in versions if v not in base_versions[service]]
        hint = hints.get(service)
        if len(absent) == 1:
            new, source = absent[0], "baseline"
        elif hint in versions:
            new, source = hint, "hint"
        else:
            new, source = None, None

        old = None
        if new is None:
            verdict, reason = "inconclusive", "new version not identified"
        else:
            others = [v for v in versions if v != new]
            old = _stats(
                "+".join(others),
                [e for v in others for e in errors[service][v]],
                [x for v in others for x in selfs[service][v]],
            )
            new_stats = next(s for s in stats if s.version == new)
            if min(new_stats.span_count, old.span_count) < config.MIN_VERSION_SPANS:
                verdict = "inconclusive"
                reason = f"fewer than {config.MIN_VERSION_SPANS} entry spans per side"
            else:
                worse = []
                if new_stats.error_rate > old.error_rate:
                    worse.append("error rate")
                if (
                    new_stats.mean_self_ms is not None
                    and old.mean_self_ms is not None
                    and new_stats.mean_self_ms > old.mean_self_ms
                ):
                    worse.append("self-time")
                verdict = "worse" if worse else "not_worse"
                reason = (
                    "higher " + " and ".join(worse)
                    if worse
                    else "error rate and self-time not higher"
                )
        out.append(
            VersionSplit(
                service=service,
                versions=stats,
                new_version=new,
                new_version_source=source,
                old_pooled=old,
                verdict=verdict,
                reason=reason,
            )
        )
    return tuple(out)
