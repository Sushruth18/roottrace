"""RawTelemetry plus the scorer's result -> PackInputs, the coverage matrix and the
data gaps. Pure; redaction happens in build_pack.

Gap texts name the store and the part, never the collector's reason: a replay's
reason names the bundle, which must not reach Gemini or the UI.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from datetime import datetime
from statistics import median

from app.ai.pack_inputs import (
    CallGapCandidate,
    ChangeCandidate,
    Edge,
    IncidentInfo,
    K8sEventCandidate,
    LogExample,
    LogTemplateCandidate,
    MetricCandidate,
    MetricPoint,
    MetricStats,
    PackInputs,
    PodStatusCandidate,
    ServiceCoverage,
    SpanStep,
    TraceCandidate,
    VersionSplitCandidate,
    VersionStats,
)
from app.ai.rca_adapter import Baseline, log_groups, split_traces
from app.rca.pack_adapter import to_pack_candidates
from app.rca.types import RcaResult
from app.telemetry.changes import to_pack_change
from app.telemetry.collect import (
    ERROR_LOGS_Q,
    LOG_LIMIT,
    METRIC_QUERIES,
    RawTelemetry,
    fill,
)
from app.telemetry.jaeger import self_time, span_path
from app.telemetry.models import SERVICES, Span, Trace
from app.telemetry.topology import static_edges

# signal -> (name shown in the pack, unit, factor on the raw value)
_SIGNALS = {
    "error_ratio_5xx": ("5xx ratio (1m rate)", "ratio", 1.0),
    "latency_p95": ("p95 latency (ms)", "ms", 1000.0),
    "request_rate": ("request rate (req/s)", "req/s", 1.0),
}
_EXAMPLES = 2
# Fewer calls on either side say more about chance than about the connection.
MIN_GAP_SAMPLES = 5


def edges_of(raw: RawTelemetry) -> list[tuple[str, str]]:
    """Observed call edges plus the static ones (Jaeger never shows postgres)."""
    edges = {(e.caller, e.callee) for e in raw.topology.edges}
    edges.update((e.caller, e.callee) for e in static_edges())
    return sorted(
        (a, b) for a, b in edges if a in SERVICES and b in SERVICES and a != b
    )


# ------------------------------------------------------------------ coverage, gaps


def coverage_of(raw: RawTelemetry) -> dict[str, dict[str, str]]:
    """service x {metrics, logs, traces, events} -> available | partial | missing."""
    gaps = {g.field for g in raw.gaps}
    db_spans = any(
        "db.system.name" in s.attributes for t in raw.traces for s in t.spans
    )
    out = {}
    for service in SERVICES:
        found = sum(
            bool(raw.metrics.get(signal, {}).get(service)) for signal in METRIC_QUERIES
        )
        metrics = (
            "available"
            if found == len(METRIC_QUERIES)
            else "partial"
            if found
            else "missing"
        )
        if f"error_logs.{service}" in gaps or (
            service == "postgres" and not raw.error_logs.get(service)
        ):
            logs = "missing"
        else:
            logs = "available"
        if service in raw.jaeger_services:
            traces = "partial" if f"error_traces.{service}" in gaps else "available"
        elif service == "postgres" and db_spans:
            traces = "partial"  # seen only as its callers' client spans
        else:
            traces = "missing"
        events = "missing" if "k8s.events" in gaps else "available"
        out[service] = {
            "metrics": metrics,
            "logs": logs,
            "traces": traces,
            "events": events,
        }
    return out


def gaps_of(raw: RawTelemetry, baseline: Baseline) -> list[str]:
    gaps = [baseline.gap] if baseline.gap else []
    if raw.unavailable:
        gaps.append(f"no {' or '.join(sorted(raw.unavailable))} metrics")
    base_traces, _ = split_traces(raw.traces, baseline.scoring_start)
    if not base_traces:
        gaps.append("no baseline traces: added self-time is not computed")
    capped = sorted(s for s, v in raw.error_logs.items() if len(v) >= LOG_LIMIT)
    if capped:
        gaps.append(
            f"error log lines capped at {LOG_LIMIT} for {', '.join(capped)}: "
            "counts are lower bounds"
        )
    parts = sorted({(g.source, g.field.split(".")[0]) for g in raw.gaps})
    gaps += [f"{source}: {part} unavailable" for source, part in parts]
    return gaps


# ------------------------------------------------------------------ evidence


def _stats(values: list[float]) -> MetricStats:
    return MetricStats(mean=sum(values) / len(values), max=max(values))


def _metrics(
    raw: RawTelemetry, rca: RcaResult, baseline: Baseline
) -> list[MetricCandidate]:
    onsets = {(r.service, r.signal): r for o in rca.onsets for r in o.signals}
    out = []
    for signal, (name, unit, factor) in _SIGNALS.items():
        for service, found in sorted(raw.metrics.get(signal, {}).items()):
            if not found:
                continue
            points = [(p.at, p.value * factor) for p in found[0].points]
            start = baseline.scoring_start.replace(second=0, microsecond=0)
            before = [v for at, v in points if at < start]
            after = [v for at, v in points if at >= start]
            if not before or not after:
                continue
            onset = onsets.get((service, signal))
            z = onset.max_abs_z if onset else None
            if z is not None and onset.direction == "down":
                z = -z
            out.append(
                MetricCandidate(
                    service=service,
                    signal=name,
                    unit=unit,
                    baseline=_stats(before),
                    window=_stats(after),
                    onset=onset.onset_ts if onset else None,
                    z=z,
                    points=[MetricPoint(at=at, value=v) for at, v in points],
                    rank_score=min(10.0, abs(z or 0.0)) / 10.0,
                    query=fill(METRIC_QUERIES[signal], service=service),
                )
            )
    return out


def _calls(traces: Iterable[Trace]) -> Iterator[tuple[Span, Span]]:
    """(caller's client span, called service's server span), paired as rca.edge_gaps."""
    for trace in traces:
        by_id = {s.span_id: s for s in trace.spans}
        for span in trace.spans:
            parent = by_id.get(span.parent_span_id or "")
            if span.kind == "server" and parent is not None and parent.kind == "client":
                yield parent, span


def _lost_ms(traces: Iterable[Trace]) -> dict[str, list[float]]:
    """Per called service, each call's time lost. Negative when the caller stopped
    waiting before the service was done."""
    out: dict[str, list[float]] = defaultdict(list)
    for client, server in _calls(traces):
        out[server.service].append(client.duration_ms - server.duration_ms)
    return out


def _own_ms(traces: Iterable[Trace]) -> dict[str, list[float]]:
    """Per called service, its own work in each call: without what it waits for."""
    out: dict[str, list[float]] = defaultdict(list)
    for trace in traces:
        selfs = self_time(trace)
        for _, server in _calls([trace]):
            out[server.service].append(selfs[server.span_id])
    return out


def call_gaps(
    rca: RcaResult, before: Sequence[Trace], during: Sequence[Trace]
) -> list[CallGapCandidate]:
    """One row per called service with enough samples, the healthy ones too: they show
    which connection is not the problem. Means and counts are rca's. The traces add who
    calls, the longest gap, the medians, because one stuck call can move a mean, and
    the service's own work."""
    callers: dict[str, set[str]] = defaultdict(set)
    for client, server in _calls([*before, *during]):
        callers[server.service].add(client.service)
    lost_before, lost_during = _lost_ms(before), _lost_ms(during)
    own_before, own_during = _own_ms(before), _own_ms(during)
    out = []
    for gap in rca.edge_gaps:
        known = sorted(c for c in callers[gap.callee] if c in SERVICES)
        if gap.callee not in SERVICES or not known:
            continue
        if min(gap.n_baseline, gap.n_incident) < MIN_GAP_SAMPLES:
            continue
        out.append(
            CallGapCandidate(
                service=gap.callee,
                callers=known,
                baseline_mean_ms=round(gap.baseline_mean_ms, 3),
                baseline_median_ms=round(median(lost_before[gap.callee]), 3),
                window_mean_ms=round(gap.incident_mean_ms, 3),
                window_median_ms=round(median(lost_during[gap.callee]), 3),
                window_max_ms=round(max(lost_during[gap.callee]), 3),
                baseline_samples=gap.n_baseline,
                window_samples=gap.n_incident,
                baseline_own_median_ms=round(median(own_before[gap.callee]), 3),
                window_own_median_ms=round(median(own_during[gap.callee]), 3),
                rank_score=0.0,  # no part of rca's score: after the ranked metrics
                query=f"jaeger: client minus server span duration into {gap.callee}",
            )
        )
    return out


def _logs(raw: RawTelemetry, baseline: Baseline) -> list[LogTemplateCandidate]:
    out = []
    for (service, template), lines in log_groups(raw).items():
        in_window = sum(line.at >= baseline.scoring_start for line in lines)
        prior = len(lines) - in_window
        out.append(
            LogTemplateCandidate(
                service=service,
                template=template,
                level=lines[0].level,
                count_baseline=prior,
                count_window=in_window,
                is_new=prior == 0,
                first_seen=lines[0].at,
                last_seen=lines[-1].at,
                examples=[
                    LogExample(line=x.message, trace_id=x.trace_id, at=x.at)
                    for x in lines[:_EXAMPLES]
                ],
                rank_score=min(1.0, in_window / 100),
                query=fill(ERROR_LOGS_Q, service=service),
            )
        )
    return out


def _steps(trace: Trace, kind: str) -> list[SpanStep]:
    """span_path, plus the time lost between each service and its caller. A path step
    has no span ID, so the span is found again by its own figures."""
    selfs = self_time(trace)
    lost: dict[tuple, float] = {}
    for client, server in _calls([trace]):
        key = (server.service, server.name, server.duration_ms, selfs[server.span_id])
        lost.setdefault(key, round(client.duration_ms - server.duration_ms, 3))
    return [
        SpanStep(
            **s.model_dump(),
            lost_from_caller_ms=lost.get(
                (s.service, s.operation, s.duration_ms, s.self_ms)
            ),
        )
        for s in span_path(trace, kind)
    ]


def _traces(raw: RawTelemetry, baseline: Baseline) -> list[TraceCandidate]:
    errors = {i for ids in raw.error_trace_ids.values() for i in ids}
    slow = set(raw.slow_trace_ids) - errors
    incident = [t for t in raw.traces if t.start >= baseline.scoring_start]
    out = []
    for kind, wanted in (("error", errors), ("slow", slow)):
        found = sorted(
            (t for t in incident if t.trace_id in wanted),
            key=lambda t: (t.start, t.trace_id),
        )
        for i, trace in enumerate(found):
            steps = _steps(trace, kind)
            if not steps:
                continue
            out.append(
                TraceCandidate(
                    trace_id=trace.trace_id,
                    kind=kind,
                    at=trace.start,
                    spans=steps,
                    rank_score=1.0 - i / (len(found) + 1),  # earliest first
                    query=f"jaeger: trace {trace.trace_id}",
                )
            )
    return out


def _events(raw: RawTelemetry) -> list[K8sEventCandidate]:
    apps = {p.name: p.app for p in raw.pods if p.app in SERVICES}
    out = []
    for e in raw.events:
        first, last = e.first_at or e.last_at, e.last_at or e.first_at
        if first is None:
            continue
        service = apps.get(e.name) if e.kind == "Pod" else None
        service = service or next(
            (s for s in SERVICES if e.name == s or e.name.startswith(f"{s}-")), None
        )
        out.append(
            K8sEventCandidate(
                service=service,
                reason=e.reason,
                object=e.object,
                count=max(1, e.count),
                first_at=first,
                last_at=last,
                message=e.message[:300],
                rank_score=0.9 if e.type == "Warning" else 0.5,
                query=f"k8s: events {e.object}",
            )
        )
    return out


def pod_statuses(
    raw: RawTelemetry, rca: RcaResult, scoring_start: datetime
) -> list[PodStatusCandidate]:
    """One row per platform signature rca read from a pod's status, so rca's time check
    decides what counts. A termination from before the scoring start is left out of a
    container that is waiting now."""
    pods = {f"Pod/{p.name}": p for p in raw.pods}
    out = []
    for sig in rca.platform_signatures:
        if sig.origin != "pod_status" or sig.service not in SERVICES:
            continue
        for c in pods[sig.object].containers:
            killed = sig.kind == "oom_killed"
            if killed:
                if (c.last_terminated_reason, c.last_finished_at) != (
                    "OOMKilled",
                    sig.at,
                ):
                    continue
            elif sig.kind == "crash_loop_back_off":
                if c.state_reason != "CrashLoopBackOff":
                    continue
            elif c.state_reason not in ("ImagePullBackOff", "ErrImagePull"):
                continue
            recent = c.last_finished_at is not None and (
                c.last_finished_at >= scoring_start
            )
            code = c.last_exit_code if recent else None
            # Not the word "restart": the verifier's pod_failure rule looks for it.
            said = [] if killed else [f"is waiting: {c.state_reason}"]
            if recent:
                stopped = f"last stopped: {c.last_terminated_reason or 'unknown'}"
                said.append(stopped + ("" if code is None else f", exit code {code}"))
            out.append(
                PodStatusCandidate(
                    service=sig.service,
                    reason="OOMKilled" if killed else c.state_reason,
                    object=sig.object,
                    message=f"Container {c.name} {'; '.join(said)}",
                    restart_count=c.restart_count,
                    exit_code=code,
                    last_at=c.last_finished_at if recent else None,
                    rank_score=0.9,  # as a Warning event
                    query=f"k8s: status of {sig.object}",
                )
            )
    return out


def _changes(raw: RawTelemetry, rca: RcaResult) -> list[ChangeCandidate]:
    proximity = {
        (c.service, c.kind, c.at): c.proximity or 0.0 for c in rca.considered_changes
    }
    return [
        to_pack_change(c, proximity.get((c.service, c.kind, c.at), 0.0))
        for c in raw.changes
    ]


def _version_splits(raw: RawTelemetry) -> list[VersionSplitCandidate]:
    def by_version(series_list) -> dict[str, float]:
        return {
            s.labels["service_version"]: s.points[-1].value
            for s in series_list
            if s.points and s.labels.get("service_version")
        }

    out = []
    for service, split in sorted(raw.version_split.items()):
        requests = by_version(split.requests)
        ratios = by_version(split.error_ratio)
        versions = [
            VersionStats(version=v, requests=round(requests[v]), error_ratio=ratios[v])
            for v in sorted(requests)
            if v in ratios and round(requests[v]) > 0
        ]
        if not versions:
            continue
        out.append(
            VersionSplitCandidate(
                service=service,
                versions=versions,
                window_start=raw.window.start,
                window_end=raw.window.end,
                rank_score=max(v.error_ratio for v in versions),
                query=f"prometheus: requests and 5xx ratio of {service} by version",
            )
        )
    return out


def build_pack_inputs(
    raw: RawTelemetry,
    rca: RcaResult,
    baseline: Baseline,
    incident: IncidentInfo,
    edges: Sequence[tuple[str, str]],
) -> PackInputs:
    candidates = to_pack_candidates(rca)
    notes = [baseline.gap] if baseline.gap else []
    before, during = split_traces(raw.traces, baseline.scoring_start)
    return PackInputs(
        incident=incident,
        notes=notes + candidates.notes,
        topology=[Edge(caller=a, callee=b) for a, b in edges],
        coverage={s: ServiceCoverage(**row) for s, row in coverage_of(raw).items()},
        candidates=candidates.candidates,
        metrics=_metrics(raw, rca, baseline),
        call_gaps=call_gaps(rca, before, during),
        logs=_logs(raw, baseline),
        traces=_traces(raw, baseline),
        events=_events(raw),
        pod_statuses=pod_statuses(raw, rca, baseline.scoring_start),
        changes=_changes(raw, rca),
        version_splits=_version_splits(raw),
    )
