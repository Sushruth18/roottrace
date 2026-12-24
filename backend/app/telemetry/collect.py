"""The one collection function: every telemetry call an investigation needs for a window.

A bundle replays only IDENTICAL calls (`source.call_key`), so the capture that records a
bundle and the collectors that read it must not each write their own queries. Both call
`collect_raw`:

    live     raw = collect_raw(src, window_for_incident(first_alert_at, src.now()))
    replay   raw = collect_raw(src, src.window())     # never the wall clock

For one window the calls and their parameters are always the same (the version split also
depends on which versions the data shows, which replay gives back unchanged).

Changing any query, limit or step makes bundles captured before the change answer
"missing" for it: bump COLLECTOR_VERSION and capture again. How long a window is
(`window_for_incident`) is not such a change: a bundle carries its own window, and
`collect_raw` asks about exactly the window it is given. A window's end is kept to the
second for log lines, trace searches, the version split and changes; metric series, error
counts and the dependencies stop at its last whole minute. For a window that ends on a
whole minute, as all older bundles do, the two are the same. Nor are the baseline-trace
searches: they are asked only of windows of at least WINDOW_LOOKBACK, so shorter bundles
replay as before and COLLECTOR_VERSION (part of the digest) stays.

The PromQL and LogQL are those of deploy/observability/queries.yaml (a test compares
them), with the version split over the whole window instead of 15 minutes.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from string import Template
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from app.telemetry.bundle import BundleWindow
from app.telemetry.changes import Change
from app.telemetry.errors import SourceName, TelemetryMissing
from app.telemetry.models import (
    SERVICES,
    Alert,
    ConfigMap,
    Deployment,
    Health,
    K8sEvent,
    LogEntry,
    Pod,
    Point,
    ReplicaSet,
    Series,
    Topology,
    Trace,
    utc,
)
from app.telemetry.source import TelemetrySource, call_key
from app.telemetry.topology import topology_from

COLLECTOR_VERSION = "1"

# ------------------------------------------------------------------ fixed parameters

# The two parts of a new window before the first alert:
# the incident part, and before it the pre-onset data the scorer takes as its baseline
# (rca's BASELINE). chaos/inject.py mirrors both for its quiet-baseline check.
INCIDENT_LOOKBACK = timedelta(minutes=15)
BASELINE_LOOKBACK = timedelta(minutes=30)
# A new window starts this long before the first alert:
WINDOW_LOOKBACK = INCIDENT_LOOKBACK + BASELINE_LOOKBACK
CHANGE_LOOKBACK = timedelta(minutes=30)  # changes from window start minus this
TRACE_SETTLE = timedelta(seconds=15)  # spans arrive late: searches end this early
METRIC_STEP_S = 60
ALERT_STEP_S = 15
LOG_LIMIT = 500  # per service, oldest first: the onset is kept, counts come separately
GATEWAY_ERROR_TRACES = 20
SERVICE_ERROR_TRACES = 10
# "Slowest": Jaeger returns the most recent matches, not the longest, so ask by tier.
SLOW_TIERS_MS = (2000, 800, 250, 100)
SLOW_PER_TIER = 20
SLOW_KEEP = 10
# Baseline traces: the searches above return the most recent matches, which are nearly all
# from the incident, so the baseline period (the window's first BASELINE_LOOKBACK) is
# searched on its own. A search returns the most recent matches too, so the period is cut
# into slices, searched one by one per service. Error traces are dropped.
BASELINE_SLICES = 3
BASELINE_SLICE = BASELINE_LOOKBACK / BASELINE_SLICES  # 10 minutes
BASELINE_TRACES_PER_SERVICE = 20  # over all slices
# Search depth of each slice, oldest first, so also the most kept: (7, 7, 6).
BASELINE_SLICE_DEPTHS = tuple(
    BASELINE_TRACES_PER_SERVICE // BASELINE_SLICES
    + (i < BASELINE_TRACES_PER_SERVICE % BASELINE_SLICES)
    for i in range(BASELINE_SLICES)
)
BASELINE_MIN_TRACES = 5  # fewer in total is a gap: the scorer uses no baseline below it

# ------------------------------------------------------------------ queries

REQUEST_RATE_Q = (
    "sum by (service_name) (rate("
    'http_server_request_duration_seconds_count{service_name="$service"}[1m]))'
)
ERROR_RATIO_Q = (
    "(sum by (service_name) (rate(http_server_request_duration_seconds_count"
    '{service_name="$service", http_response_status_code=~"5.."}[1m]))\n'
    " or sum by (service_name) (rate(http_server_request_duration_seconds_count"
    '{service_name="$service"}[1m])) * 0)\n'
    "/ sum by (service_name) (rate(http_server_request_duration_seconds_count"
    '{service_name="$service"}[1m]))'
)
LATENCY_P95_Q = (
    "histogram_quantile(0.95, sum by (service_name, le) (rate("
    'http_server_request_duration_seconds_bucket{service_name="$service"}[1m])))'
)
METRIC_QUERIES = {
    "request_rate": REQUEST_RATE_Q,
    "error_ratio_5xx": ERROR_RATIO_Q,
    "latency_p95": LATENCY_P95_Q,  # seconds
}
# Signals the blueprint names that nothing exports today.
UNAVAILABLE = {
    "cpu": "no CPU metric of the services is exported to Prometheus",
    "memory": "no memory metric of the services is exported to Prometheus",
}

ALERTS_Q = "ALERTS"
ALERTS_FOR_STATE_Q = "ALERTS_FOR_STATE"

REQUESTS_BY_VERSION_Q = (
    "sum by (service_name, service_version) (increase("
    'http_server_request_duration_seconds_count{service_name="$service"}[$range]))'
)
ERROR_RATIO_BY_VERSION_Q = (
    "(sum by (service_name, service_version) (increase("
    "http_server_request_duration_seconds_count"
    '{service_name="$service", http_response_status_code=~"5.."}[$range]))\n'
    " or sum by (service_name, service_version) (increase("
    'http_server_request_duration_seconds_count{service_name="$service"}[$range])) '
    "* 0)\n"
    "/ sum by (service_name, service_version) (increase("
    'http_server_request_duration_seconds_count{service_name="$service"}[$range]))'
)

ERROR_LEVELS = 'level=~"ERROR|CRITICAL"'
ERROR_LOGS_Q = '{service_name="$service"} | ' + ERROR_LEVELS
ERROR_COUNTS_Q = (
    'sum by (service_name) (count_over_time({k8s_namespace_name="$namespace"} | '
    + ERROR_LEVELS
    + " [1m]))"
)


def fill(template: str, **values: str) -> str:
    return Template(template).substitute(values)


# ------------------------------------------------------------------ window


def _floor_minute(value: datetime) -> datetime:
    return utc(value).replace(second=0, microsecond=0)


def _rounded(start: datetime, end: datetime) -> BundleWindow:
    """The start cut to the minute, the end only to the second: cut to the minute too,
    it would lose up to a minute of the newest errors."""
    start = _floor_minute(start)
    if _floor_minute(end) <= start:
        raise ValueError("the window must end at least one minute after it starts")
    return BundleWindow(start=start, end=utc(end).replace(microsecond=0))


def window_for_incident(first_alert_at: datetime, end: datetime) -> BundleWindow:
    """Live investigations and capture: from WINDOW_LOOKBACK (45 minutes) before the
    first alert (its `starts_at`, when it went pending), cut to the minute, to `end`,
    cut to the second. In bundle mode use `src.window()` instead."""
    return _rounded(utc(first_alert_at) - WINDOW_LOOKBACK, end)


# ------------------------------------------------------------------ result


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Gap(_Model):
    """A part of RawTelemetry that could not be answered (`field` is empty there)."""

    field: str  # e.g. "metrics.latency_p95.order", "k8s.pods"
    source: SourceName
    key: str
    reason: str


class VersionSplit(_Model):
    """Over the whole window; only for services that ran more than one version."""

    requests: list[Series]  # labels service_name, service_version
    error_ratio: list[Series]


class RawTelemetry(_Model):
    """Everything `collect_raw` read, typed, JSON-serializable and in a fixed order.

    Every per-service dict has all seven services, with an empty list where there is
    nothing. An empty value may also mean "could not be read": check `gaps`.
    Alerts, pods and the other cluster objects are as they were when asked (bundle:
    at capture), not at the window's end.
    """

    collector_version: str
    window: BundleWindow
    health: dict[SourceName, Health]
    alerts: list[Alert]  # /api/v1/alerts now
    # Series and error counts stop at the window's last whole minute.
    alert_series: list[Series]  # ALERTS over the window, 15 s steps
    alert_for_state: list[Series]  # ALERTS_FOR_STATE; the value is activeAt
    # signal (request_rate, error_ratio_5xx, latency_p95 in s) -> service -> series,
    # 1 minute steps
    metrics: dict[str, dict[str, list[Series]]]
    unavailable: dict[str, str]  # signal -> why nothing was asked
    requests_by_version: dict[str, list[Series]]
    version_split: dict[str, VersionSplit]
    error_logs: dict[str, list[LogEntry]]  # ERROR and CRITICAL, oldest first
    error_counts: dict[str, list[Point]]  # such lines per minute
    jaeger_services: list[str]
    # error, slow and baseline-period traces; each once, by start
    traces: list[Trace] = Field(default_factory=list)
    error_trace_ids: dict[str, list[str]]  # searched through this service
    slow_trace_ids: list[str]  # longest root first, through gateway
    topology: Topology  # source "jaeger", or "static" with the reason in `note`
    pods: list[Pod]
    events: list[K8sEvent]  # seen since the window start
    events_dropped: int  # about experiment tooling, never shown
    deployments: list[Deployment]
    replicasets: list[ReplicaSet]
    configmaps: list[ConfigMap]
    changes: list[Change]  # window start - 30 min .. window end
    gaps: list[Gap]

    def to_json(self) -> str:
        return json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        )

    def digest(self) -> str:
        return hashlib.sha256(self.to_json().encode()).hexdigest()

    def traces_by_id(self) -> dict[str, Trace]:
        return {t.trace_id: t for t in self.traces}


# ------------------------------------------------------------------ collection

T = TypeVar("T")


class _Collector:
    def __init__(self, src: TelemetrySource, window: BundleWindow) -> None:
        self.src = src
        self.start, self.end = window.start, window.end
        # For what is counted per minute: a step or lookback of whole minutes.
        self.minute_end = _floor_minute(window.end)
        self.window = window
        self.namespace = getattr(src, "namespace", "shop")
        self.gaps: list[Gap] = []
        self.traces: dict[str, Trace] = {}

    def take(self, field: str, answer: T | TelemetryMissing, empty: Any) -> T:
        if isinstance(answer, TelemetryMissing):
            self.gaps.append(
                Gap(
                    field=field,
                    source=answer.source,
                    key=answer.key,
                    reason=answer.reason,
                )
            )
            return empty
        return answer

    def series(self, field: str, promql: str, step_s: int) -> list[Series]:
        answer = self.src.prom_query_range(promql, self.start, self.minute_end, step_s)
        return self.take(field, answer, [])

    def metrics(self) -> dict[str, dict[str, list[Series]]]:
        return {
            signal: {
                s: self.series(
                    f"metrics.{signal}.{s}", fill(query, service=s), METRIC_STEP_S
                )
                for s in SERVICES
            }
            for signal, query in METRIC_QUERIES.items()
        }

    def versions(self) -> tuple[dict[str, list[Series]], dict[str, VersionSplit]]:
        span = f"{int((self.end - self.start).total_seconds())}s"
        requests, split = {}, {}
        for service in SERVICES:
            query = fill(REQUESTS_BY_VERSION_Q, service=service, range=span)
            requests[service] = self.take(
                f"requests_by_version.{service}",
                self.src.prom_query(query, self.end),
                [],
            )
            seen = {s.labels.get("service_version") for s in requests[service]}
            if len(seen - {None}) < 2:
                continue
            query = fill(ERROR_RATIO_BY_VERSION_Q, service=service, range=span)
            ratio = self.take(
                f"version_split.{service}", self.src.prom_query(query, self.end), []
            )
            split[service] = VersionSplit(requests=requests[service], error_ratio=ratio)
        return requests, split

    def logs(self) -> tuple[dict[str, list[LogEntry]], dict[str, list[Point]]]:
        lines = {
            s: self.take(
                f"error_logs.{s}",
                self.src.loki_query_range(
                    fill(ERROR_LOGS_Q, service=s),
                    self.start,
                    self.end,
                    LOG_LIMIT,
                    "forward",
                ),
                [],
            )
            for s in SERVICES
        }
        answer = self.take(
            "error_counts",
            self.src.loki_metric_range(
                fill(ERROR_COUNTS_Q, namespace=self.namespace),
                self.start,
                self.minute_end,
                METRIC_STEP_S,
            ),
            [],
        )
        counts: dict[str, list[Point]] = {s: [] for s in SERVICES}
        for series in answer:
            service = series.labels.get("service_name")
            if service in counts:
                counts[service] = list(series.points)
        return lines, counts

    def search(
        self,
        field: str,
        service: str,
        limit: int,
        *,
        errors: bool = False,
        min_duration_ms: int | None = None,
    ) -> list[str]:
        """One trace search ending TRACE_SETTLE before the window's end; the traces
        are kept once each (the first copy, as a bundle does)."""
        answer = self.src.jaeger_find_traces(
            service,
            self.start,
            self.end - TRACE_SETTLE,
            limit,
            {"error": "true"} if errors else None,
            min_duration_ms,
        )
        found = self.take(field, answer, [])
        for trace in found:
            self.traces.setdefault(trace.trace_id, trace)
        return self.ordered(t.trace_id for t in found)

    def baseline_traces(self) -> None:
        """Keep up to BASELINE_TRACES_PER_SERVICE non-error traces per service from the
        baseline period, [window start, start + BASELINE_LOOKBACK): for a window of
        `window_for_incident`, everything before first alert - INCIDENT_LOOKBACK. Each
        of its BASELINE_SLICES gives up to its share (BASELINE_SLICE_DEPTHS). Nothing
        is asked of a window shorter than WINDOW_LOOKBACK."""
        if self.minute_end - self.start < WINDOW_LOOKBACK:
            return
        kept: set[str] = set()
        answered = True
        for service in SERVICES:
            unanswered: TelemetryMissing | None = None
            for i, depth in enumerate(BASELINE_SLICE_DEPTHS):
                since = self.start + i * BASELINE_SLICE
                until = since + BASELINE_SLICE
                # Ending early: such a trace is over before the slice is.
                answer = self.src.jaeger_find_traces(
                    service, since, until - TRACE_SETTLE, depth
                )
                if isinstance(answer, TelemetryMissing):
                    unanswered = unanswered or answer
                    continue
                usable = [
                    t
                    for t in answer
                    if since <= t.start < until
                    and not any(span.is_error for span in t.spans)
                ]
                for trace in usable[-depth:]:
                    self.traces.setdefault(trace.trace_id, trace)
                    kept.add(trace.trace_id)
            if unanswered is not None:  # one gap per service, however many slices
                self.take(f"baseline_traces.{service}", unanswered, [])
                answered = False
        # A search that was not answered has its gap already.
        if answered and len(kept) < BASELINE_MIN_TRACES:
            period_end = self.start + BASELINE_LOOKBACK
            self.gaps.append(
                Gap(
                    field="baseline_traces",
                    source="jaeger",
                    key=call_key("baseline_traces", start=self.start, end=period_end),
                    reason=(
                        f"{len(kept)} non-error traces in the baseline period, "
                        f"fewer than {BASELINE_MIN_TRACES}: Jaeger may no longer "
                        "hold it"
                    ),
                )
            )

    def ordered(self, ids) -> list[str]:
        return sorted(set(ids), key=lambda i: (self.traces[i].start, i))

    def run(self) -> RawTelemetry:
        src = self.src
        health = src.health()
        alerts = self.take("alerts", src.prom_alerts(), [])
        alert_series = self.series("alert_series", ALERTS_Q, ALERT_STEP_S)
        for_state = self.series("alert_for_state", ALERTS_FOR_STATE_Q, ALERT_STEP_S)
        metrics = self.metrics()
        requests_by_version, version_split = self.versions()
        error_logs, error_counts = self.logs()

        jaeger_services = self.take("jaeger_services", src.jaeger_services(), [])
        error_ids = {
            s: self.search(
                f"error_traces.{s}",
                s,
                GATEWAY_ERROR_TRACES if s == "gateway" else SERVICE_ERROR_TRACES,
                errors=True,
            )
            for s in SERVICES
        }
        slow: set[str] = set()
        for tier in SLOW_TIERS_MS:
            slow.update(
                self.search(
                    f"slow_traces.{tier}ms",
                    "gateway",
                    SLOW_PER_TIER,
                    min_duration_ms=tier,
                )
            )
        slow_ids = sorted(slow, key=lambda i: (-self.traces[i].root.duration_ms, i))
        slow_ids = slow_ids[:SLOW_KEEP]
        self.baseline_traces()

        dependencies = src.jaeger_dependencies(
            self.minute_end, self.minute_end - self.start
        )
        self.take("topology", dependencies, [])

        pods = self.take("k8s.pods", src.k8s_pods(), [])
        events = self.take("k8s.events", src.k8s_events(self.start), None)
        deployments = self.take("k8s.deployments", src.k8s_deployments(), [])
        replicasets = self.take("k8s.replicasets", src.k8s_replicasets(), [])
        configmaps = self.take("k8s.configmaps", src.k8s_configmaps(), [])
        changes = self.take(
            "changes", src.changes(self.start - CHANGE_LOOKBACK, self.end), []
        )

        return RawTelemetry(
            collector_version=COLLECTOR_VERSION,
            window=self.window,
            health=health,
            alerts=alerts,
            alert_series=alert_series,
            alert_for_state=for_state,
            metrics=metrics,
            unavailable=dict(UNAVAILABLE),
            requests_by_version=requests_by_version,
            version_split=version_split,
            error_logs=error_logs,
            error_counts=error_counts,
            jaeger_services=jaeger_services,
            traces=[self.traces[i] for i in self.ordered(self.traces)],
            error_trace_ids=error_ids,
            slow_trace_ids=slow_ids,
            topology=topology_from(dependencies),
            pods=sorted(pods, key=lambda p: p.name),
            events=sorted(
                events.events if events else [],
                key=lambda e: (
                    e.last_at.isoformat() if e.last_at else "",
                    e.kind,
                    e.name,
                    e.reason,
                    e.message,
                ),
            ),
            events_dropped=events.dropped if events else 0,
            deployments=sorted(deployments, key=lambda d: d.name),
            replicasets=sorted(replicasets, key=lambda r: r.name),
            configmaps=sorted(configmaps, key=lambda c: c.name),
            changes=changes,
            gaps=self.gaps,
        )


def collect_raw(src: TelemetrySource, window: BundleWindow) -> RawTelemetry:
    """Ask `src` the full, fixed set of questions about `window` (its start cut to the
    minute, its end to the second). Never raises for an unavailable store: see
    `RawTelemetry.gaps`."""
    return _Collector(src, _rounded(window.start, window.end)).run()
