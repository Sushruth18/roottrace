"""Typed inputs for the evidence pack builder (evidence_pack.py).

The collectors (SK) and the deterministic scorer (TG) hand these over; the builder
makes no live queries. Datetimes must be timezone-aware; the builder converts them
to UTC.

Every evidence candidate carries:
- rank_score: higher is stronger. Used for ordering, ID numbering, per-type caps
  and trimming (log templates rank on new-in-window and count change first).
- query: the PromQL / LogQL / trace lookup / k8s read that produced it. It goes to
  the evidence index (and the evidence_items table), not to Gemini.
- source_url: optional link to Prometheus, Loki or Jaeger.

Nothing here may carry scenario or run identifiers: RootTrace never sees them.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.ai.schemas import Services

Coverage = Literal["available", "partial", "missing"]
ChangeKind = Literal["rollout", "configmap", "scale", "restart"]

# Recorded runs are named r-YYYYMMDD-NNN; an incident ID must never look like one.
RUN_ID_RE = re.compile(r"\br-\d{8}-\d{3}\b")


class _Input(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ------------------------------------------------------------------ incident


class AlertInfo(_Input):
    name: str
    service: Services
    severity: str
    first_fired_at: AwareDatetime


class IncidentInfo(_Input):
    incident_id: str = Field(description="RootTrace incident ID, e.g. INC-0001.")
    window_start: AwareDatetime
    window_end: AwareDatetime
    alerts: list[AlertInfo] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self) -> IncidentInfo:
        if self.window_end <= self.window_start:
            raise ValueError("window_end must be after window_start")
        if RUN_ID_RE.search(self.incident_id):
            raise ValueError("incident_id must not be a run ID")
        return self


class Edge(_Input):
    """One call edge in the service topology."""

    caller: Services
    callee: Services


class ServiceCoverage(_Input):
    metrics: Coverage
    logs: Coverage
    traces: Coverage
    events: Coverage


# ------------------------------------------------------------------ scorer rows


class ScoreComponents(_Input):
    """The scorer's component scores, by the blueprint's letters."""

    A: float = 0.0
    O: float = 0.0
    T: float = 0.0
    E: float = 0.0
    K: float = 0.0
    C: float = 0.0
    D: float = 0.0


class CandidateScore(_Input):
    """One row of the deterministic scorer's table (a heuristic prior, not evidence)."""

    service: Services
    score: float
    components: ScoreComponents | None = None  # None: no component scores (placeholder)
    onset: AwareDatetime | None = None


# ------------------------------------------------------------------ evidence


class _Evidence(_Input):
    rank_score: float
    query: str
    source_url: str | None = None


class MetricPoint(_Input):
    at: AwareDatetime
    value: float


class MetricStats(_Input):
    mean: float
    median: float | None = None
    p95: float | None = None
    max: float | None = None
    std: float | None = None


class MetricCandidate(_Evidence):
    service: Services
    signal: str = Field(description='What is measured, e.g. "5xx ratio (1m rate)".')
    unit: str | None = None
    baseline: MetricStats
    window: MetricStats
    onset: AwareDatetime | None = None
    z: float | None = None
    points: list[MetricPoint] = Field(
        default_factory=list, description="1-minute series."
    )


class CallGapCandidate(_Evidence):
    """Time lost between a called service and its callers (rca.edge_gaps): the caller's
    measured duration minus the service's own. A metric item of its own: it never
    competes with the service's signals for a place in the pack."""

    service: Services = Field(description="The called service.")
    callers: list[Services] = Field(min_length=1)
    baseline_mean_ms: float
    baseline_median_ms: float
    window_mean_ms: float
    window_median_ms: float
    window_max_ms: float
    baseline_samples: int = Field(ge=1)
    window_samples: int = Field(ge=1)
    # The service's own work in the same calls (self time, as self_ms in a trace item).
    baseline_own_median_ms: float
    window_own_median_ms: float


class LogExample(_Input):
    line: str
    trace_id: str | None = None
    at: AwareDatetime | None = None


class LogTemplateCandidate(_Evidence):
    service: Services
    template: str
    level: str | None = None
    count_baseline: int = Field(ge=0)
    count_window: int = Field(ge=0)
    is_new: bool
    first_seen: AwareDatetime | None = None
    last_seen: AwareDatetime | None = None
    examples: list[LogExample] = Field(default_factory=list)


class SpanStep(_Input):
    service: Services
    operation: str
    status: int | str
    duration_ms: float
    self_ms: float
    version: str | None = None
    # app.telemetry Span.is_error when the collector has it. `status` carries the HTTP
    # code when there is one, which hides a span marked ERROR with a code below 500.
    is_error: bool | None = None
    # The caller's measured time minus this service's own, for this one call. None when
    # there is no caller, or the call has no client span.
    lost_from_caller_ms: float | None = None


class TraceCandidate(_Evidence):
    trace_id: str = Field(pattern=r"^[0-9a-f]{16,32}$")
    kind: Literal["error", "slow"]
    at: AwareDatetime | None = None
    spans: list[SpanStep] = Field(
        min_length=1, description="Root span first, then down the call path."
    )


class K8sEventCandidate(_Evidence):
    service: Services | None = None
    reason: str
    object: str = Field(description='e.g. "Pod/payment-7c9f5d-x2k8p".')
    count: int = Field(default=1, ge=1)
    first_at: AwareDatetime
    last_at: AwareDatetime
    message: str = ""


class PodStatusCandidate(_Evidence):
    """A platform signature read from a pod's status, not from an event. Kubernetes
    keeps only the latest termination, so `last_at` is never when the trouble began."""

    service: Services
    reason: str = Field(description='e.g. "OOMKilled" or "CrashLoopBackOff".')
    object: str = Field(description='e.g. "Pod/payment-7c9f5d-x2k8p".')
    message: str
    restart_count: int = Field(ge=0, description="Since the pod was created.")
    exit_code: int | None = None
    last_at: AwareDatetime | None = None


class ChangedKey(_Input):
    key: str
    old: str | None = None
    new: str | None = None


class ChangeCandidate(_Evidence):
    service: Services
    kind: ChangeKind
    at: AwareDatetime
    object: str = Field(description='e.g. "Deployment/payment" or "ConfigMap/order".')
    old_image: str | None = None
    new_image: str | None = None
    changed_keys: list[ChangedKey] = Field(default_factory=list)
    revision: int | None = None
    commit: str | None = Field(default=None, description="Commit annotation.")


class VersionStats(_Input):
    version: str
    requests: int = Field(ge=0)
    error_ratio: float
    p95_ms: float | None = None


class VersionSplitCandidate(_Evidence):
    service: Services
    versions: list[VersionStats] = Field(min_length=1)
    window_start: AwareDatetime | None = None
    window_end: AwareDatetime | None = None


# ------------------------------------------------------------------ all inputs


class PackInputs(_Input):
    incident: IncidentInfo
    # Short caveats shown to the model as a top-level "notes" section (omitted if empty),
    # e.g. that numbers are a fixture approximation. Never scenario or run details.
    notes: list[str] = Field(default_factory=list)
    # Override the candidates section's label and note (default: the scorer's prior).
    candidates_label: str | None = None
    candidates_note: str | None = None
    topology: list[Edge] = Field(default_factory=list)
    coverage: dict[Services, ServiceCoverage] = Field(default_factory=dict)
    candidates: list[CandidateScore] = Field(default_factory=list)
    metrics: list[MetricCandidate] = Field(default_factory=list)
    call_gaps: list[CallGapCandidate] = Field(default_factory=list)
    logs: list[LogTemplateCandidate] = Field(default_factory=list)
    traces: list[TraceCandidate] = Field(default_factory=list)
    events: list[K8sEventCandidate] = Field(default_factory=list)
    pod_statuses: list[PodStatusCandidate] = Field(default_factory=list)
    changes: list[ChangeCandidate] = Field(default_factory=list)
    version_splits: list[VersionSplitCandidate] = Field(default_factory=list)
