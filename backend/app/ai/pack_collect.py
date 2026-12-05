"""RawTelemetry plus the scorer's result -> PackInputs, the coverage matrix and the
data gaps. Pure; redaction happens in build_pack.

Gap texts name the store and the part, never the collector's reason: a replay's
reason names the bundle, which must not reach Gemini or the UI.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.ai.pack_inputs import (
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
from app.telemetry.jaeger import span_path
from app.telemetry.models import SERVICES
from app.telemetry.topology import static_edges

# signal -> (name shown in the pack, unit, factor on the raw value)
_SIGNALS = {
    "error_ratio_5xx": ("5xx ratio (1m rate)", "ratio", 1.0),
    "latency_p95": ("p95 latency (ms)", "ms", 1000.0),
    "request_rate": ("request rate (req/s)", "req/s", 1.0),
}
_EXAMPLES = 2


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
            steps = span_path(trace, kind)
            if not steps:
                continue
            out.append(
                TraceCandidate(
                    trace_id=trace.trace_id,
                    kind=kind,
                    at=trace.start,
                    spans=[SpanStep(**s.model_dump()) for s in steps],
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
    return PackInputs(
        incident=incident,
        notes=notes + candidates.notes,
        topology=[Edge(caller=a, callee=b) for a, b in edges],
        coverage={s: ServiceCoverage(**row) for s, row in coverage_of(raw).items()},
        candidates=candidates.candidates,
        metrics=_metrics(raw, rca, baseline),
        logs=_logs(raw, baseline),
        traces=_traces(raw, baseline),
        events=_events(raw),
        changes=_changes(raw, rca),
        version_splits=_version_splits(raw),
    )
