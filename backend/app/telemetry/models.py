"""Typed results of the telemetry clients. All datetimes are timezone-aware UTC.

These are frozen Pydantic models so a bundle can store them as JSON and give back
equal objects on replay.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

Health = Literal["available", "unreachable"]
SpanStatus = Literal["ok", "error", "unset"]
SpanKind = Literal[
    "internal", "server", "client", "producer", "consumer", "unspecified"
]
TopologySource = Literal["jaeger", "static"]

# The seven services of the blueprint topology.
SERVICES: tuple[str, ...] = (
    "gateway",
    "auth",
    "catalog",
    "order",
    "payment",
    "inventory",
    "postgres",
)


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def utc(value: datetime) -> datetime:
    """Aware datetime in UTC; naive input is refused."""
    if value.tzinfo is None:
        raise ValueError("naive datetime: pass timezone-aware UTC times")
    return value.astimezone(UTC)


class _UTCModel(_Model):
    @field_validator("*", mode="after")
    @classmethod
    def _to_utc(cls, value: object) -> object:
        return value.astimezone(UTC) if isinstance(value, datetime) else value


# ------------------------------------------------------------------ Prometheus


class Point(_UTCModel):
    at: AwareDatetime
    value: float


class Series(_Model):
    """One Prometheus series. Non-finite values (NaN, +Inf, -Inf) are dropped and
    counted in `dropped_non_finite`: histogram_quantile gives NaN when nothing was
    measured, which is "no data", not a number."""

    labels: dict[str, str]
    points: list[Point]
    dropped_non_finite: int = 0

    @property
    def last(self) -> Point | None:
        return self.points[-1] if self.points else None


class Alert(_UTCModel):
    name: str
    labels: dict[str, str]
    annotations: dict[str, str] = Field(default_factory=dict)
    state: str  # pending | firing
    active_at: AwareDatetime | None  # when it went pending; it fires at active_at + for
    value: float | None


class Rule(_UTCModel):
    group: str
    name: str
    type: str  # alerting | recording
    health: str  # ok | err | unknown
    state: str | None = None  # alerting rules: inactive | pending | firing
    duration_s: float | None = None
    last_error: str | None = None
    last_evaluation: AwareDatetime | None = None


# ------------------------------------------------------------------ Loki


class LogEntry(_UTCModel):
    ts: AwareDatetime
    labels: dict[str, str]  # stream labels + structured metadata, as Loki returns them
    line: str


class ShopLiteLine(_UTCModel):
    """A ShopLite JSON log line, parsed."""

    ts: AwareDatetime | None
    level: str | None
    service: str | None
    version: str | None
    pod: str | None
    message: str
    trace_id: str | None = None
    span_id: str | None = None
    extras: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


# ------------------------------------------------------------------ Jaeger


class SpanEvent(_UTCModel):
    at: AwareDatetime
    name: str
    exception_type: str | None = None
    exception_message: str | None = None


class Span(_UTCModel):
    trace_id: str
    span_id: str
    parent_span_id: str | None
    service: str
    name: str
    kind: SpanKind
    start: AwareDatetime
    end: AwareDatetime
    duration_ms: float
    status: SpanStatus
    status_message: str | None = None
    # Small subset: http.route, http.response.status_code, http.request.method,
    # service.version, k8s.pod.name, error.type, server.address, db.system.name.
    attributes: dict[str, str | int | float | bool] = Field(default_factory=dict)
    # Exception events only (type and message; never the stack trace).
    events: list[SpanEvent] = Field(default_factory=list)

    @property
    def http_status(self) -> int | None:
        code = self.attributes.get("http.response.status_code")
        try:
            return int(code) if code is not None else None
        except (TypeError, ValueError):
            return None

    @property
    def is_error(self) -> bool:
        """OTel status ERROR, or an HTTP 5xx."""
        code = self.http_status
        return self.status == "error" or (code is not None and code >= 500)


class Trace(_UTCModel):
    trace_id: str
    spans: list[Span]  # sorted by start, then span_id

    @property
    def start(self) -> datetime:
        return min(s.start for s in self.spans)

    @property
    def root(self) -> Span:
        ids = {s.span_id for s in self.spans}
        roots = [s for s in self.spans if s.parent_span_id not in ids]
        return min(roots, key=lambda s: (s.start, s.span_id))


class Dependency(_Model):
    parent: str
    child: str
    call_count: int


class PathStep(_Model):
    """One step of a trace's call path; field for field app.ai.pack_inputs.SpanStep."""

    service: str
    operation: str
    status: int | str
    duration_ms: float
    self_ms: float
    version: str | None = None


# ------------------------------------------------------------------ Kubernetes


class ContainerStatus(_UTCModel):
    name: str
    image: str
    ready: bool
    restart_count: int
    state: str  # running | waiting | terminated | unknown
    state_reason: str | None = None  # e.g. CrashLoopBackOff, ImagePullBackOff
    started_at: AwareDatetime | None = None
    last_terminated_reason: str | None = None  # e.g. OOMKilled, Error
    last_exit_code: int | None = None
    last_finished_at: AwareDatetime | None = None


class Pod(_UTCModel):
    name: str
    namespace: str
    app: str | None  # label app
    phase: str | None
    created: AwareDatetime | None
    started: AwareDatetime | None
    owner: str | None  # ReplicaSet name
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    containers: list[ContainerStatus] = Field(default_factory=list)

    @property
    def restarts(self) -> int:
        return sum(c.restart_count for c in self.containers)


class K8sEvent(_UTCModel):
    """One Kubernetes Event, flattened. Merge by (reason, kind, name) to deduplicate."""

    type: str | None  # Normal | Warning
    reason: str
    kind: str  # involvedObject.kind
    name: str  # involvedObject.name
    namespace: str | None
    count: int
    first_at: AwareDatetime | None
    last_at: AwareDatetime | None
    message: str
    reporting_component: str | None

    @property
    def object(self) -> str:
        return f"{self.kind}/{self.name}"


class EventList(_Model):
    events: list[K8sEvent]
    # Events about experiment tooling, removed before RootTrace sees them. Count only.
    dropped: int = 0


class ContainerImage(_Model):
    name: str
    image: str


class Deployment(_UTCModel):
    name: str
    namespace: str
    replicas: int
    ready_replicas: int
    updated_replicas: int
    available_replicas: int
    revision: int | None
    generation: int | None
    observed_generation: int | None
    containers: list[ContainerImage]
    template_annotations: dict[str, str] = Field(default_factory=dict)
    created: AwareDatetime | None = None

    @property
    def commit(self) -> str | None:
        return self.template_annotations.get("roottrace.io/commit")


class ReplicaSet(_UTCModel):
    name: str
    namespace: str
    owner: str | None  # Deployment name
    app: str | None
    revision: int | None
    containers: list[ContainerImage]
    commit: str | None  # pod template annotation roottrace.io/commit
    created: AwareDatetime | None
    replicas: int
    ready_replicas: int

    @property
    def image(self) -> str | None:
        return self.containers[0].image if self.containers else None


class ConfigMap(_UTCModel):
    name: str
    namespace: str
    data: dict[str, str]
    resource_version: str | None = None
    created: AwareDatetime | None = None


class PodLogs(_Model):
    pod: str
    container: str | None
    previous: bool
    available: bool  # False: no previous container (never restarted) or pod gone
    reason: str | None = None
    lines: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------ topology


class Edge(_Model):
    caller: str
    callee: str


class Topology(_Model):
    edges: list[Edge]
    source: TopologySource
    note: str
