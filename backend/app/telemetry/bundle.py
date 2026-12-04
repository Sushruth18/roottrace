"""Frozen telemetry bundles and the replay source; `get_telemetry_source()`.

A bundle is gzip JSON at <RT_BUNDLE_DIR>/<run_id>.json.gz in the blueprint's shape:

    {version, run_id, window{start,end}, alerts[], prometheus{key -> series[]},
     loki{key -> entries[]}, loki_metrics{key -> series[]},
     jaeger{services[], traces[], find{key -> trace_ids}, not_found[], dependencies[],
            dependencies_key},
     k8s{namespace, events[], events_since, events_dropped, pods[], replicasets[],
         deployments[], configmaps[], pod_logs{key -> logs}},
     changes[], missing{key -> TelemetryMissing}, meta{created_at, health, recorder_version}}

It holds telemetry only: no ground truth, no scenario names and no mapping from the
opaque run_id to anything (the Bundle model forbids extra keys). BundleTelemetrySource
answers the TelemetrySource calls from it and makes no network calls; a call that was
not recorded returns TelemetryMissing.
"""

from __future__ import annotations

import gzip
import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.telemetry.changes import Change, sort_changes
from app.telemetry.errors import SourceName, TelemetryMissing
from app.telemetry.models import (
    Alert,
    ConfigMap,
    Dependency,
    Deployment,
    EventList,
    Health,
    K8sEvent,
    LogEntry,
    Pod,
    PodLogs,
    ReplicaSet,
    Series,
    Topology,
    Trace,
    utc,
)
from app.telemetry.source import (
    LiveTelemetrySource,
    Mode,
    TelemetrySource,
    call_key,
)
from app.telemetry.topology import get_topology

if TYPE_CHECKING:
    from app.config import Settings

BUNDLE_VERSION = 1
RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BundleWindow(_Section):
    start: AwareDatetime
    end: AwareDatetime


class JaegerSection(_Section):
    services: list[str] | None = None
    traces: list[Trace] = Field(default_factory=list)
    find: dict[str, list[str]] = Field(default_factory=dict)
    not_found: list[str] = Field(default_factory=list)
    dependencies: list[Dependency] | None = None
    dependencies_key: str | None = None


class K8sSection(_Section):
    namespace: str
    events: list[K8sEvent] | None = None
    events_since: AwareDatetime | None = None
    events_dropped: int = 0
    pods: list[Pod] | None = None
    replicasets: list[ReplicaSet] | None = None
    deployments: list[Deployment] | None = None
    configmaps: list[ConfigMap] | None = None
    pod_logs: dict[str, PodLogs] = Field(default_factory=dict)


class BundleMeta(_Section):
    created_at: AwareDatetime
    health: dict[SourceName, Health]
    recorder_version: str


class Bundle(_Section):
    """A recorded investigation's telemetry. None = never asked (replay: missing)."""

    version: Literal[1] = BUNDLE_VERSION
    run_id: str = ""
    window: BundleWindow | None = None
    alerts: list[Alert] | None = None
    prometheus: dict[str, list[Series]] = Field(default_factory=dict)
    loki: dict[str, list[LogEntry]] = Field(default_factory=dict)
    loki_metrics: dict[str, list[Series]] = Field(default_factory=dict)
    jaeger: JaegerSection = Field(default_factory=JaegerSection)
    k8s: K8sSection
    # Change objects as JSON. None: never asked (replay: missing). Replay filters
    # them by the window asked, so record the widest window you will ask for.
    changes: list[dict[str, Any]] | None = None
    missing: dict[str, TelemetryMissing] = Field(default_factory=dict)
    meta: BundleMeta | None = None

    @classmethod
    def empty(cls, namespace: str) -> Bundle:
        return cls(k8s=K8sSection(namespace=namespace))


def write_bundle(
    path: Path,
    bundle: Bundle,
    *,
    health: Mapping[SourceName, Health],
    recorder_version: str,
) -> Bundle:
    """Validate and write `bundle` as gzip JSON (sorted keys, fixed gzip mtime: the
    same recording gives the same bytes)."""
    if not RUN_ID_RE.fullmatch(bundle.run_id or ""):
        raise ValueError("run_id must match [A-Za-z0-9][A-Za-z0-9._-]*")
    if bundle.window is None or bundle.window.end <= bundle.window.start:
        raise ValueError("bundle window must be set and end after start")
    data = bundle.model_dump(mode="json")
    data["meta"] = {
        "created_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "health": dict(health),
        "recorder_version": recorder_version,
    }
    final = Bundle.model_validate(data)  # full validation, as a reader will do
    raw = json.dumps(
        final.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    )
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as fh, gzip.GzipFile(fileobj=fh, mode="wb", mtime=0) as gz:
        gz.write(raw.encode("utf-8"))
    tmp.replace(path)
    return final


def read_bundle(path: Path) -> Bundle:
    with gzip.open(Path(path), "rb") as gz:
        bundle = Bundle.model_validate(json.loads(gz.read().decode("utf-8")))
    if bundle.window is None or not bundle.run_id:
        raise ValueError(f"{path} is not a complete bundle (no run_id or window)")
    return bundle


# ------------------------------------------------------------------ replay


class BundleTelemetrySource:
    """Answers TelemetrySource calls from a bundle. Never touches the network."""

    mode: Mode = "bundle"

    def __init__(self, bundle: Bundle) -> None:
        self.bundle = bundle
        self.run_id = bundle.run_id
        self.namespace = bundle.k8s.namespace

    @classmethod
    def from_file(cls, path: Path) -> BundleTelemetrySource:
        return cls(read_bundle(path))

    def _miss(self, source: SourceName, key: str) -> TelemetryMissing:
        recorded = self.bundle.missing.get(key)
        if recorded is not None:
            return recorded  # the store was unavailable when the bundle was recorded
        return TelemetryMissing(
            source=source, key=key, reason=f"not recorded in bundle {self.run_id}"
        )

    def window(self) -> BundleWindow:
        """The window the bundle was captured for: pass it to collect_raw()."""
        assert self.bundle.window is not None
        return self.bundle.window

    def now(self) -> datetime:
        return utc(self.window().end)

    def health(self) -> dict[SourceName, Health]:
        if self.bundle.meta is None:
            return {
                "prometheus": "unreachable",
                "loki": "unreachable",
                "jaeger": "unreachable",
                "kubernetes": "unreachable",
            }
        return dict(self.bundle.meta.health)

    def prom_query(self, promql: str, at: datetime) -> list[Series] | TelemetryMissing:
        key = call_key("prom_query", promql=promql, at=at)
        hit = self.bundle.prometheus.get(key)
        return list(hit) if hit is not None else self._miss("prometheus", key)

    def prom_query_range(
        self, promql: str, start: datetime, end: datetime, step_s: float
    ) -> list[Series] | TelemetryMissing:
        key = call_key(
            "prom_query_range", promql=promql, start=start, end=end, step=step_s
        )
        hit = self.bundle.prometheus.get(key)
        return list(hit) if hit is not None else self._miss("prometheus", key)

    def prom_alerts(self) -> list[Alert] | TelemetryMissing:
        if self.bundle.alerts is None:
            return self._miss("prometheus", call_key("prom_alerts"))
        return list(self.bundle.alerts)

    def loki_query_range(
        self,
        logql: str,
        start: datetime,
        end: datetime,
        limit: int = 1000,
        direction: str = "backward",
    ) -> list[LogEntry] | TelemetryMissing:
        key = call_key(
            "loki_query_range",
            logql=logql,
            start=start,
            end=end,
            limit=limit,
            direction=direction,
        )
        hit = self.bundle.loki.get(key)
        return list(hit) if hit is not None else self._miss("loki", key)

    def loki_metric_range(
        self, logql: str, start: datetime, end: datetime, step_s: float
    ) -> list[Series] | TelemetryMissing:
        key = call_key(
            "loki_metric_range", logql=logql, start=start, end=end, step=step_s
        )
        hit = self.bundle.loki_metrics.get(key)
        return list(hit) if hit is not None else self._miss("loki", key)

    def jaeger_services(self) -> list[str] | TelemetryMissing:
        if self.bundle.jaeger.services is None:
            return self._miss("jaeger", call_key("jaeger_services"))
        return list(self.bundle.jaeger.services)

    def _traces(self) -> dict[str, Trace]:
        return {t.trace_id: t for t in self.bundle.jaeger.traces}

    def jaeger_find_traces(
        self,
        service: str,
        start: datetime,
        end: datetime,
        limit: int = 20,
        attributes: Mapping[str, str] | None = None,
        min_duration_ms: int | None = None,
    ) -> list[Trace] | TelemetryMissing:
        key = call_key(
            "jaeger_find_traces",
            service=service,
            start=start,
            end=end,
            limit=limit,
            attributes=dict(attributes) if attributes else None,
            min_duration_ms=min_duration_ms,
        )
        ids = self.bundle.jaeger.find.get(key)
        if ids is None:
            return self._miss("jaeger", key)
        traces = self._traces()
        return [traces[i] for i in ids if i in traces]

    def jaeger_get_trace(self, trace_id: str) -> Trace | None | TelemetryMissing:
        trace = self._traces().get(trace_id)
        if trace is not None:
            return trace
        if trace_id in self.bundle.jaeger.not_found:
            return None
        return self._miss("jaeger", call_key("jaeger_get_trace", trace_id=trace_id))

    def jaeger_dependencies(
        self, end: datetime, lookback: timedelta
    ) -> list[Dependency] | TelemetryMissing:
        key = call_key("jaeger_dependencies", end=end, lookback=lookback)
        j = self.bundle.jaeger
        if j.dependencies is None or j.dependencies_key != key:
            return self._miss("jaeger", key)
        return list(j.dependencies)

    def _k8s_list(self, name: str) -> Any:
        value = getattr(self.bundle.k8s, name)
        key = call_key(f"k8s_{name}", namespace=self.namespace)
        return list(value) if value is not None else self._miss("kubernetes", key)

    def k8s_pods(self) -> list[Pod] | TelemetryMissing:
        return self._k8s_list("pods")

    def k8s_events(self, since: datetime | None = None) -> EventList | TelemetryMissing:
        k8s = self.bundle.k8s
        key = call_key("k8s_events", namespace=self.namespace, since=since)
        if k8s.events is None:
            return self._miss("kubernetes", key)
        if since is None and k8s.events_since is not None:
            return self._miss("kubernetes", key)  # recorded from a later point only
        if (
            since is not None
            and k8s.events_since is not None
            and utc(since) < k8s.events_since
        ):
            return self._miss("kubernetes", key)
        events = [
            e
            for e in k8s.events
            if since is None or e.last_at is None or e.last_at >= utc(since)
        ]
        return EventList(events=events, dropped=k8s.events_dropped)

    def k8s_deployments(self) -> list[Deployment] | TelemetryMissing:
        return self._k8s_list("deployments")

    def k8s_replicasets(self) -> list[ReplicaSet] | TelemetryMissing:
        return self._k8s_list("replicasets")

    def k8s_configmaps(self) -> list[ConfigMap] | TelemetryMissing:
        return self._k8s_list("configmaps")

    def k8s_pod_logs(
        self,
        pod: str,
        container: str | None = None,
        previous: bool = True,
        tail: int = 200,
    ) -> PodLogs | TelemetryMissing:
        key = call_key(
            "k8s_pod_logs",
            namespace=self.namespace,
            pod=pod,
            container=container,
            previous=previous,
            tail=tail,
        )
        hit = self.bundle.k8s.pod_logs.get(key)
        return hit if hit is not None else self._miss("kubernetes", key)

    def changes(
        self, start: datetime, end: datetime
    ) -> list[Change] | TelemetryMissing:
        b = self.bundle
        key = call_key("changes", namespace=self.namespace, start=start, end=end)
        start, end = utc(start), utc(end)
        if b.changes is None:
            return self._miss("changes", key)
        try:
            changes = [Change.model_validate(c) for c in b.changes]
        except ValueError:
            return TelemetryMissing(
                source="changes",
                key=key,
                reason=f"unreadable changes in bundle {self.run_id}",
            )
        return sort_changes([c for c in changes if start <= c.at <= end])

    def topology(self, start: datetime, end: datetime) -> Topology:
        return get_topology(self, start, end)

    def close(self) -> None:
        pass


# ------------------------------------------------------------------ factory


def get_telemetry_source(settings: Settings | None = None) -> TelemetrySource:
    """RT_TELEMETRY_SOURCE: "live" -> LiveTelemetrySource; "bundle:<run_id>" ->
    BundleTelemetrySource over <RT_BUNDLE_DIR>/<run_id>.json.gz (that file only)."""
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
    spec = settings.telemetry_source
    if spec == "live":
        return LiveTelemetrySource.from_settings(settings)
    run_id = spec.removeprefix("bundle:")
    if spec == run_id or not RUN_ID_RE.fullmatch(run_id):
        raise ValueError("RT_TELEMETRY_SOURCE must be 'live' or 'bundle:<run_id>'")
    return BundleTelemetrySource.from_file(
        Path(settings.bundle_dir) / f"{run_id}.json.gz"
    )
