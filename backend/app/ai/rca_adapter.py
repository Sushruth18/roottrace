"""RawTelemetry (app.telemetry) -> the scorer's RcaInputs. Pure.

Baseline: rca wants the 30 minutes before its window start. The collector reads from
45 minutes before the first alert (30 minutes of baseline plus the 15 minute incident
lookback), so scoring starts at the incident window, first alert - 15 min, and the
real baseline is used.

Data that does not reach that far back (a bundle captured with the older, shorter
window) is a documented deviation from the blueprint: scoring starts later, at

    min(first alert - 5 min, earliest change inside the window - 1 min)

and the points before it are the baseline. One code path (choose_baseline) picks
whichever applies. These constants belong here, never in rca's weights.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.rca import config as rca_config
from app.rca.scoring import RcaInputs
from app.rca.types import ErrorEvent, LogTemplate, SignalInput
from app.telemetry.changes import to_change_record
from app.telemetry.collect import INCIDENT_LOOKBACK, RawTelemetry
from app.telemetry.jaeger import error_origin
from app.telemetry.loki import parse_shoplite_line
from app.telemetry.models import SERVICES, LogEntry, Trace

BASELINE_BEFORE_ALERT = timedelta(minutes=5)
BASELINE_BEFORE_CHANGE = timedelta(minutes=1)
TARGET_BASELINE = rca_config.BASELINE  # 30 min
# Collection keeps only error and slow traces. With fewer than this many before the
# scoring start, none are passed as baseline: self-time (T) would compare noise.
MIN_BASELINE_TRACES = 5

TOOLING_MARKER = "chaos-mesh"

_VARIABLE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
    r"|\b[0-9a-f]{12,}\b"
    r"|(?<![\w.])\d+(?:\.\d+)*(?![\w.])",
    re.IGNORECASE,
)


# ------------------------------------------------------------------ cleaning


def drop_tooling(raw: RawTelemetry) -> tuple[RawTelemetry, int]:
    """Remove anything about experiment tooling objects that slipped through the
    collector. Returns the cleaned telemetry and how many items went."""

    def clean(items: list) -> list:
        return [i for i in items if TOOLING_MARKER not in i.model_dump_json().lower()]

    events, changes = clean(raw.events), clean(raw.changes)
    configmaps = clean(raw.configmaps)
    logs = {service: clean(lines) for service, lines in raw.error_logs.items()}
    dropped = (
        len(raw.events)
        - len(events)
        + len(raw.changes)
        - len(changes)
        + len(raw.configmaps)
        - len(configmaps)
        + sum(len(raw.error_logs[s]) - len(logs[s]) for s in logs)
    )
    if not dropped:
        return raw, 0
    update = {
        "events": events,
        "changes": changes,
        "configmaps": configmaps,
        "error_logs": logs,
    }
    return raw.model_copy(update=update), dropped


# ------------------------------------------------------------------ baseline


@dataclass(frozen=True)
class Baseline:
    scoring_start: datetime  # rca's window start
    minutes: int  # metric minutes before it
    full: bool  # the data reaches 30 min before the incident window

    @property
    def gap(self) -> str | None:
        target = int(TARGET_BASELINE.total_seconds() // 60)
        if self.minutes >= target:
            return None
        return f"short baseline: {self.minutes} min (target {target})"


def _floor(at: datetime) -> datetime:
    return at.replace(second=0, microsecond=0)


def _first_metric_point(raw: RawTelemetry) -> datetime | None:
    return min(
        (
            series.points[0].at
            for by_service in raw.metrics.values()
            for found in by_service.values()
            for series in found
            if series.points
        ),
        default=None,
    )


def choose_baseline(raw: RawTelemetry, first_alert_at: datetime) -> Baseline:
    incident_start = _floor(first_alert_at - INCIDENT_LOOKBACK)
    data_start = _first_metric_point(raw)
    if data_start is not None and data_start <= incident_start - TARGET_BASELINE:
        minutes = int(TARGET_BASELINE.total_seconds() // 60)
        return Baseline(incident_start, minutes, True)

    start = first_alert_at - BASELINE_BEFORE_ALERT
    in_window = [
        c.at for c in raw.changes if raw.window.start <= c.at <= raw.window.end
    ]
    if in_window:
        start = min(start, min(in_window) - BASELINE_BEFORE_CHANGE)
    # Too few points is left as it is: rca then falls back to event onsets.
    minutes = 0
    if data_start is not None:
        end = _floor(start)
        begin = max(_floor(data_start), end - TARGET_BASELINE)
        minutes = max(0, int((end - begin).total_seconds() // 60))
    return Baseline(start, minutes, False)


# ------------------------------------------------------------------ logs


@dataclass(frozen=True)
class LogLine:
    service: str
    at: datetime
    template: str
    message: str
    level: str | None
    trace_id: str | None


def template_of(message: str) -> str:
    """The message with numbers, UUIDs and long hex runs replaced by <*>."""
    return _VARIABLE.sub("<*>", message)


def parse_line(service: str, entry: LogEntry) -> LogLine:
    parsed = parse_shoplite_line(entry.line)
    message = parsed.message if parsed and parsed.message else entry.line
    message = message[:300]
    return LogLine(
        service=service,
        at=entry.ts,
        template=template_of(message),
        message=message,
        level=(parsed.level if parsed else None) or entry.labels.get("level"),
        trace_id=(parsed.trace_id if parsed else None) or entry.labels.get("trace_id"),
    )


def log_groups(raw: RawTelemetry) -> dict[tuple[str, str], list[LogLine]]:
    """(service, template) -> its lines, oldest first."""
    groups: dict[tuple[str, str], list[LogLine]] = defaultdict(list)
    for service in sorted(raw.error_logs):
        for entry in raw.error_logs[service]:
            line = parse_line(service, entry)
            groups[(service, line.template)].append(line)
    return {k: sorted(v, key=lambda x: (x.at, x.message)) for k, v in groups.items()}


# ------------------------------------------------------------------ inputs


def split_traces(
    traces: Sequence[Trace], scoring_start: datetime
) -> tuple[list[Trace], list[Trace]]:
    """(baseline, incident). Baseline is [] below MIN_BASELINE_TRACES."""
    before = [t for t in traces if t.start < scoring_start]
    after = [t for t in traces if t.start >= scoring_start]
    return (before if len(before) >= MIN_BASELINE_TRACES else []), after


def _error_events(raw: RawTelemetry) -> list[ErrorEvent]:
    """Each service's OWN errors: its log lines, and traces it is the origin of."""
    events = [
        ErrorEvent(service=service, at=entry.ts, source="log")
        for service in sorted(raw.error_logs)
        for entry in raw.error_logs[service]
    ]
    for trace in raw.traces:
        origin = error_origin(trace)
        if origin is not None and origin.service in SERVICES:
            events.append(
                ErrorEvent(service=origin.service, at=origin.start, source="trace")
            )
    return events


def to_rca_inputs(
    raw: RawTelemetry, baseline: Baseline, edges: Sequence[tuple[str, str]]
) -> RcaInputs:
    signals = [
        SignalInput(service=service, signal=signal, series=found[0])
        for signal, by_service in sorted(raw.metrics.items())
        for service, found in sorted(by_service.items())
        if found and found[0].points
    ]
    base_traces, incident_traces = split_traces(raw.traces, baseline.scoring_start)
    adjacency: dict[str, list[str]] = defaultdict(list)
    for caller, callee in edges:
        adjacency[caller].append(callee)
    templates = [
        LogTemplate(
            service=service,
            template=template,
            count_window=sum(line.at >= baseline.scoring_start for line in lines),
        )
        for (service, template), lines in log_groups(raw).items()
    ]
    return RcaInputs(
        window_start=baseline.scoring_start,
        services=SERVICES,
        signals=signals,
        error_events=_error_events(raw),
        baseline_traces=base_traces,
        incident_traces=incident_traces,
        k8s_events=raw.events,
        pods=raw.pods,
        log_templates=templates,
        changes=[to_change_record(c) for c in raw.changes],
        adjacency=dict(adjacency),
    )
