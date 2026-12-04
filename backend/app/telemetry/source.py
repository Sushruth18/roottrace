"""The TelemetrySource seam: one interface, live (HTTP APIs) or a frozen bundle.

Collectors call only these methods, so an evaluation replay runs exactly the product's
code path. Rules for callers:

- Windows are explicit: take `now()` from the source and build start/end from it;
  never `datetime.now()` (in bundle mode "now" is the bundle's window end).
- A call that cannot be answered returns `TelemetryMissing` instead of raising, in
  both modes (live: the store is unavailable; bundle: the call was not recorded), so
  coverage can mark it "missing" and the investigation goes on.
- Calls are matched in bundles by `call_key()`: method + whitespace-normalized query +
  parameters, times truncated to the second. Ask the same question, get the same answer.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, TypeVar, runtime_checkable

from app.telemetry.changes import Change, ChangeStore
from app.telemetry.errors import (
    SourceName,
    TelemetryMissing,
    TelemetryUnavailable,
)
from app.telemetry.jaeger import JaegerClient
from app.telemetry.k8s import K8sClient, KubeConfig, KubeConfigError
from app.telemetry.loki import Direction, LokiClient
from app.telemetry.models import (
    Alert,
    ConfigMap,
    Dependency,
    Deployment,
    EventList,
    Health,
    LogEntry,
    Pod,
    PodLogs,
    ReplicaSet,
    Series,
    Topology,
    Trace,
    utc,
)
from app.telemetry.prometheus import PrometheusClient
from app.telemetry.topology import get_topology

if TYPE_CHECKING:
    from app.config import Settings
    from app.telemetry.bundle import Bundle

Mode = Literal["live", "bundle"]
T = TypeVar("T")
RECORDER_VERSION = "1"


# ------------------------------------------------------------------ canonical keys


def _norm(value: Any) -> Any:
    if isinstance(value, datetime):
        return utc(value).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, timedelta):
        return int(value.total_seconds())
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, Mapping):
        return {str(k): _norm(v) for k, v in sorted(value.items())}
    return value


def call_key(method: str, **params: Any) -> str:
    """Canonical key of a call, e.g.
    'prom_query_range {"end":"...Z","promql":"sum(...)","start":"...Z","step":15}'."""
    body = {k: _norm(v) for k, v in params.items() if v is not None}
    return f"{method} {json.dumps(body, sort_keys=True, separators=(',', ':'))}"


# ------------------------------------------------------------------ the interface


@runtime_checkable
class TelemetrySource(Protocol):
    mode: Mode

    def now(self) -> datetime: ...
    def health(self) -> dict[SourceName, Health]: ...

    def prom_query(
        self, promql: str, at: datetime
    ) -> list[Series] | TelemetryMissing: ...
    def prom_query_range(
        self, promql: str, start: datetime, end: datetime, step_s: float
    ) -> list[Series] | TelemetryMissing: ...
    def prom_alerts(self) -> list[Alert] | TelemetryMissing: ...

    def loki_query_range(
        self,
        logql: str,
        start: datetime,
        end: datetime,
        limit: int = 1000,
        direction: Direction = "backward",
    ) -> list[LogEntry] | TelemetryMissing: ...
    def loki_metric_range(
        self, logql: str, start: datetime, end: datetime, step_s: float
    ) -> list[Series] | TelemetryMissing: ...

    def jaeger_services(self) -> list[str] | TelemetryMissing: ...
    def jaeger_find_traces(
        self,
        service: str,
        start: datetime,
        end: datetime,
        limit: int = 20,
        attributes: Mapping[str, str] | None = None,
        min_duration_ms: int | None = None,
    ) -> list[Trace] | TelemetryMissing: ...
    def jaeger_get_trace(self, trace_id: str) -> Trace | None | TelemetryMissing: ...
    def jaeger_dependencies(
        self, end: datetime, lookback: timedelta
    ) -> list[Dependency] | TelemetryMissing: ...

    def k8s_pods(self) -> list[Pod] | TelemetryMissing: ...
    def k8s_events(
        self, since: datetime | None = None
    ) -> EventList | TelemetryMissing: ...
    def k8s_deployments(self) -> list[Deployment] | TelemetryMissing: ...
    def k8s_replicasets(self) -> list[ReplicaSet] | TelemetryMissing: ...
    def k8s_configmaps(self) -> list[ConfigMap] | TelemetryMissing: ...
    def k8s_pod_logs(
        self,
        pod: str,
        container: str | None = None,
        previous: bool = True,
        tail: int = 200,
    ) -> PodLogs | TelemetryMissing: ...

    def changes(
        self, start: datetime, end: datetime
    ) -> list[Change] | TelemetryMissing: ...

    def topology(self, start: datetime, end: datetime) -> Topology: ...


# ------------------------------------------------------------------ live


class LiveTelemetrySource:
    """The four clients behind the seam, plus the change_events store. Kubernetes
    and changes read one namespace (settings)."""

    mode: Mode = "live"

    def __init__(
        self,
        prometheus: PrometheusClient,
        loki: LokiClient,
        jaeger: JaegerClient,
        k8s: K8sClient | None,
        *,
        namespace: str = "shop",
        k8s_error: str | None = None,
        clock: Callable[[], datetime] | None = None,
        change_store: ChangeStore | None = None,
    ) -> None:
        self.change_store = change_store
        self.prometheus = prometheus
        self.loki = loki
        self.jaeger = jaeger
        self.k8s = k8s
        self.namespace = namespace
        self._k8s_error = k8s_error or "kubernetes client not configured"
        self._clock = clock or (lambda: datetime.now(UTC))

    @classmethod
    def from_settings(cls, settings: Settings) -> LiveTelemetrySource:
        timeout = settings.telemetry_timeout_s
        k8s, k8s_error = None, None
        try:
            k8s = K8sClient(KubeConfig.load(Path(settings.k8s_kubeconfig)), timeout)
        except KubeConfigError as exc:
            k8s_error = str(exc)
        return cls(
            PrometheusClient(settings.prometheus_url, timeout),
            LokiClient(settings.loki_url, timeout),
            JaegerClient(settings.jaeger_url, timeout),
            k8s,
            namespace=settings.k8s_namespace,
            k8s_error=k8s_error,
            change_store=ChangeStore(settings),
        )

    def now(self) -> datetime:
        return utc(self._clock()).replace(microsecond=0)

    def health(self) -> dict[SourceName, Health]:
        return {
            "prometheus": self.prometheus.health(),
            "loki": self.loki.health(),
            "jaeger": self.jaeger.health(),
            "kubernetes": self.k8s.health() if self.k8s else "unreachable",
        }

    @staticmethod
    def _try(
        source: SourceName, key: str, call: Callable[[], T]
    ) -> T | TelemetryMissing:
        try:
            return call()
        except TelemetryUnavailable as exc:
            return TelemetryMissing(source=source, key=key, reason=exc.reason)

    def _k8s(self, key: str, call: Callable[[K8sClient], T]) -> T | TelemetryMissing:
        if self.k8s is None:
            return TelemetryMissing(
                source="kubernetes", key=key, reason=self._k8s_error
            )
        k8s = self.k8s
        return self._try("kubernetes", key, lambda: call(k8s))

    def prom_query(self, promql, at):
        key = call_key("prom_query", promql=promql, at=at)
        return self._try("prometheus", key, lambda: self.prometheus.query(promql, at))

    def prom_query_range(self, promql, start, end, step_s):
        key = call_key(
            "prom_query_range", promql=promql, start=start, end=end, step=step_s
        )
        return self._try(
            "prometheus",
            key,
            lambda: self.prometheus.query_range(promql, start, end, step_s),
        )

    def prom_alerts(self):
        return self._try("prometheus", call_key("prom_alerts"), self.prometheus.alerts)

    def loki_query_range(self, logql, start, end, limit=1000, direction="backward"):
        key = call_key(
            "loki_query_range",
            logql=logql,
            start=start,
            end=end,
            limit=limit,
            direction=direction,
        )
        return self._try(
            "loki",
            key,
            lambda: self.loki.query_range(logql, start, end, limit, direction),
        )

    def loki_metric_range(self, logql, start, end, step_s):
        key = call_key(
            "loki_metric_range", logql=logql, start=start, end=end, step=step_s
        )
        return self._try(
            "loki", key, lambda: self.loki.metric_range(logql, start, end, step_s)
        )

    def jaeger_services(self):
        return self._try("jaeger", call_key("jaeger_services"), self.jaeger.services)

    def jaeger_find_traces(
        self, service, start, end, limit=20, attributes=None, min_duration_ms=None
    ):
        key = call_key(
            "jaeger_find_traces",
            service=service,
            start=start,
            end=end,
            limit=limit,
            attributes=dict(attributes) if attributes else None,
            min_duration_ms=min_duration_ms,
        )
        return self._try(
            "jaeger",
            key,
            lambda: self.jaeger.find_traces(
                service, start, end, limit, attributes, min_duration_ms
            ),
        )

    def jaeger_get_trace(self, trace_id):
        key = call_key("jaeger_get_trace", trace_id=trace_id)
        return self._try("jaeger", key, lambda: self.jaeger.get_trace(trace_id))

    def jaeger_dependencies(self, end, lookback):
        key = call_key("jaeger_dependencies", end=end, lookback=lookback)
        return self._try("jaeger", key, lambda: self.jaeger.dependencies(end, lookback))

    def k8s_pods(self):
        return self._k8s(
            call_key("k8s_pods", namespace=self.namespace),
            lambda k: k.pods(self.namespace),
        )

    def k8s_events(self, since=None):
        key = call_key("k8s_events", namespace=self.namespace, since=since)
        return self._k8s(key, lambda k: k.events(self.namespace, since))

    def k8s_deployments(self):
        key = call_key("k8s_deployments", namespace=self.namespace)
        return self._k8s(key, lambda k: k.deployments(self.namespace))

    def k8s_replicasets(self):
        key = call_key("k8s_replicasets", namespace=self.namespace)
        return self._k8s(key, lambda k: k.replicasets(self.namespace))

    def k8s_configmaps(self):
        key = call_key("k8s_configmaps", namespace=self.namespace)
        return self._k8s(key, lambda k: k.configmaps(self.namespace))

    def k8s_pod_logs(self, pod, container=None, previous=True, tail=200):
        key = call_key(
            "k8s_pod_logs",
            namespace=self.namespace,
            pod=pod,
            container=container,
            previous=previous,
            tail=tail,
        )
        return self._k8s(
            key, lambda k: k.pod_logs(pod, self.namespace, container, previous, tail)
        )

    def changes(self, start, end):
        key = call_key("changes", namespace=self.namespace, start=start, end=end)
        if self.change_store is None:
            return TelemetryMissing(
                source="changes", key=key, reason="change store not configured"
            )
        store = self.change_store
        return self._try(
            "changes", key, lambda: store.changes(start, end, self.namespace)
        )

    def topology(self, start, end):
        return get_topology(self, start, end)

    def close(self) -> None:
        for client in (
            self.prometheus,
            self.loki,
            self.jaeger,
            self.k8s,
            self.change_store,
        ):
            if client is not None:
                client.close()


# ------------------------------------------------------------------ recording


class RecordingTelemetrySource:
    """Wraps a live source, answers every call from it, and remembers each call and
    its result under its canonical key. `write_bundle()` then freezes them."""

    mode: Mode = "live"

    def __init__(self, inner: TelemetrySource, namespace: str = "shop") -> None:
        from app.telemetry.bundle import Bundle

        self.inner = inner
        self.namespace = getattr(inner, "namespace", namespace)
        self.bundle = Bundle.empty(self.namespace)
        self._health: dict[SourceName, Health] | None = None

    # each method: ask inner, record, return
    def _missing(self, result: Any) -> bool:
        if isinstance(result, TelemetryMissing):
            self.bundle.missing[result.key] = result
            return True
        return False

    def now(self) -> datetime:
        return self.inner.now()

    def health(self):
        self._health = self.inner.health()
        return self._health

    def prom_query(self, promql, at):
        r = self.inner.prom_query(promql, at)
        if not self._missing(r):
            self.bundle.prometheus[call_key("prom_query", promql=promql, at=at)] = r
        return r

    def prom_query_range(self, promql, start, end, step_s):
        r = self.inner.prom_query_range(promql, start, end, step_s)
        if not self._missing(r):
            key = call_key(
                "prom_query_range", promql=promql, start=start, end=end, step=step_s
            )
            self.bundle.prometheus[key] = r
        return r

    def prom_alerts(self):
        r = self.inner.prom_alerts()
        if not self._missing(r):
            self.bundle.alerts = r
        return r

    def loki_query_range(self, logql, start, end, limit=1000, direction="backward"):
        r = self.inner.loki_query_range(logql, start, end, limit, direction)
        if not self._missing(r):
            key = call_key(
                "loki_query_range",
                logql=logql,
                start=start,
                end=end,
                limit=limit,
                direction=direction,
            )
            self.bundle.loki[key] = r
        return r

    def loki_metric_range(self, logql, start, end, step_s):
        r = self.inner.loki_metric_range(logql, start, end, step_s)
        if not self._missing(r):
            key = call_key(
                "loki_metric_range", logql=logql, start=start, end=end, step=step_s
            )
            self.bundle.loki_metrics[key] = r
        return r

    def jaeger_services(self):
        r = self.inner.jaeger_services()
        if not self._missing(r):
            self.bundle.jaeger.services = r
        return r

    def _keep_traces(self, traces: list[Trace]) -> None:
        held = {t.trace_id for t in self.bundle.jaeger.traces}
        self.bundle.jaeger.traces.extend(t for t in traces if t.trace_id not in held)

    def jaeger_find_traces(
        self, service, start, end, limit=20, attributes=None, min_duration_ms=None
    ):
        r = self.inner.jaeger_find_traces(
            service, start, end, limit, attributes, min_duration_ms
        )
        if not self._missing(r):
            key = call_key(
                "jaeger_find_traces",
                service=service,
                start=start,
                end=end,
                limit=limit,
                attributes=dict(attributes) if attributes else None,
                min_duration_ms=min_duration_ms,
            )
            self.bundle.jaeger.find[key] = [t.trace_id for t in r]
            self._keep_traces(r)
        return r

    def jaeger_get_trace(self, trace_id):
        r = self.inner.jaeger_get_trace(trace_id)
        if not self._missing(r):
            if r is None:
                self.bundle.jaeger.not_found.append(trace_id)
            else:
                self._keep_traces([r])
        return r

    def jaeger_dependencies(self, end, lookback):
        r = self.inner.jaeger_dependencies(end, lookback)
        if not self._missing(r):
            self.bundle.jaeger.dependencies = r
            self.bundle.jaeger.dependencies_key = call_key(
                "jaeger_dependencies", end=end, lookback=lookback
            )
        return r

    def k8s_pods(self):
        r = self.inner.k8s_pods()
        if not self._missing(r):
            self.bundle.k8s.pods = r
        return r

    def k8s_events(self, since=None):
        r = self.inner.k8s_events(since)
        if not self._missing(r):
            k8s = self.bundle.k8s
            # Keep the widest answer: replay filters by `since` the same way.
            if (
                k8s.events is None
                or since is None
                or (k8s.events_since is not None and utc(since) < k8s.events_since)
            ):
                k8s.events = r.events
                k8s.events_since = utc(since) if since else None
                k8s.events_dropped = r.dropped
        return r

    def k8s_deployments(self):
        r = self.inner.k8s_deployments()
        if not self._missing(r):
            self.bundle.k8s.deployments = r
        return r

    def k8s_replicasets(self):
        r = self.inner.k8s_replicasets()
        if not self._missing(r):
            self.bundle.k8s.replicasets = r
        return r

    def k8s_configmaps(self):
        r = self.inner.k8s_configmaps()
        if not self._missing(r):
            self.bundle.k8s.configmaps = r
        return r

    def k8s_pod_logs(self, pod, container=None, previous=True, tail=200):
        r = self.inner.k8s_pod_logs(pod, container, previous, tail)
        if not self._missing(r):
            key = call_key(
                "k8s_pod_logs",
                namespace=self.namespace,
                pod=pod,
                container=container,
                previous=previous,
                tail=tail,
            )
            self.bundle.k8s.pod_logs[key] = r
        return r

    def changes(self, start, end):
        r = self.inner.changes(start, end)
        if not self._missing(r):
            # Several calls add up: the union of their changes.
            held = {c["id"]: c for c in self.bundle.changes or []}
            held.update({c.id: c.model_dump(mode="json") for c in r})
            self.bundle.changes = sorted(
                held.values(), key=lambda c: (c["at"], c["id"])
            )
        return r

    def topology(self, start, end):
        # Through self, so the dependencies call is recorded.
        return get_topology(self, start, end)

    def write_bundle(
        self,
        path: Path,
        run_id: str,
        window_start: datetime,
        window_end: datetime,
        changes: list[dict[str, Any]] | None = None,
        recorder_version: str = RECORDER_VERSION,
    ) -> Bundle:
        """Freeze everything recorded so far into a gzip JSON bundle at `path`.

        `changes` (change_events as JSON objects) replaces what changes() calls
        recorded; with neither, changes are missing from the bundle.
        """
        from app.telemetry.bundle import BundleWindow, write_bundle

        health = self._health or self.inner.health()
        update: dict[str, Any] = {
            "run_id": run_id,
            "window": BundleWindow(start=utc(window_start), end=utc(window_end)),
        }
        if changes is not None:
            update["changes"] = list(changes)
        bundle = self.bundle.model_copy(update=update)
        return write_bundle(
            path, bundle, health=health, recorder_version=recorder_version
        )
