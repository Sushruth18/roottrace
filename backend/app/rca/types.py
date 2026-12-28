"""Input and output types of the scoring engine. Frozen; all datetimes aware UTC."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator

from app.telemetry.errors import TelemetryMissing
from app.telemetry.models import Series

Signal = Literal["latency_p95", "error_ratio_5xx", "request_rate", "cpu", "memory"]
SIGNALS: tuple[Signal, ...] = (
    "latency_p95",
    "error_ratio_5xx",
    "request_rate",
    "cpu",
    "memory",
)

OnsetStatus = Literal[
    "ok",  # onset found
    "no_anomaly",  # valid baseline, no 2 consecutive points with |z| > threshold
    "insufficient_baseline",  # fewer than MIN_BASELINE_POINTS in the baseline
    "series_starts_in_window",  # no point before the window start (new pods)
    "missing",  # TelemetryMissing arrived, or no point inside the window
]
OnsetSource = Literal["metric", "log", "trace"]
Direction = Literal["up", "down"]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    @field_validator("*", mode="after")
    @classmethod
    def _to_utc(cls, value: object) -> object:
        return value.astimezone(UTC) if isinstance(value, datetime) else value


class ChangeRecord(_Model):
    """One change to a service, built by the collector (rca never reads Kubernetes)."""

    service: str
    kind: str
    at: AwareDatetime
    old_version: str | None = None
    new_version: str | None = None
    revision: int | None = None
    commit: str | None = None
    # True: first ReplicaSet with no older one. None: unknown.
    initial_deploy: bool | None = None


class ErrorEvent(_Model):
    """One error of a service, from its OWN log lines or its OWN spans.

    The collector must never attribute a callee's errors to the caller.
    """

    service: str
    at: AwareDatetime
    source: Literal["log", "trace"]


class SignalInput(_Model):
    """One golden signal of one service, aggregated over its pods by the collector."""

    service: str
    signal: Signal
    series: Series | TelemetryMissing


class OnsetResult(_Model):
    service: str
    signal: Signal
    status: OnsetStatus
    onset_ts: AwareDatetime | None = None  # first of the consecutive points
    onset_source: Literal["metric"] | None = None
    max_abs_z: float | None = None  # over the window points; None when no z exists
    direction: Direction | None = None
    note: str | None = None


class ServiceOnset(_Model):
    service: str
    onset_ts: AwareDatetime | None
    onset_source: OnsetSource | None
    metric_onset_ts: AwareDatetime | None  # earliest ok grid-minute onset, if any
    # The error signal's own onset, refined by the same events; for the verifier only,
    # never scored or put in the pack.
    error_onset_ts: AwareDatetime | None = None
    strength_a: float  # min(A_CAP, max |z|) / A_CAP over signals with a valid baseline
    missing_data: bool
    signals: tuple[OnsetResult, ...]


# ------------------------------------------------------------------ traces


class OriginShares(_Model):
    """O(s): share of error traces whose error origin (telemetry.jaeger.error_origin)
    belongs to s. A client span that timed out with no callee server span is its
    own origin, so the CALLER gets the share; the D flag deals with that later."""

    shares: dict[str, float]
    n_error_traces: int  # traces with an error origin
    n_traces_seen: int  # all traces passed in ("N of M traces had errors")
    low_sample: bool  # n_error_traces < MIN_ERROR_TRACES


class SelfTimeShares(_Model):
    """T(s): share of the added mean self-time per (service, operation), incident
    minus baseline, floored at 0. Client spans with a matching server child are left
    out (their self-time is the network gap, reported by edge_gaps instead).
    added_median_ms is not part of T: the same sum with medians in place of means,
    which a few stuck calls do not move."""

    shares: dict[str, float]  # sums to 1, or all 0
    added_ms: dict[str, float]
    added_median_ms: dict[str, float]
    total_added_ms: float
    new_operations_count: int  # incident operations absent from the baseline (mean 0)
    baseline_traces_missing: bool


class EdgeGap(_Model):
    """Client span duration minus its server child's duration, per callee.
    Not part of T and not in the score."""

    callee: str
    baseline_mean_ms: float | None
    incident_mean_ms: float | None
    network_gap_ms_added: float | None  # None when either side has no pairs
    baseline_median_ms: float | None
    incident_median_ms: float | None
    n_baseline: int
    n_incident: int


class VersionStats(_Model):
    """One version of one service in the incident traces.

    - span_count / error_rate: over the service's ENTRY spans only (no parent, or a
      parent of another service). A caller's client span errors when its callee
      fails; counting it would blame the caller's version for the callee's fault.
    - mean_self_ms: over the service's spans with the same exclusions as T (client
      spans with a matching server child left out), using telemetry.jaeger.self_time.
    """

    version: str
    span_count: int
    error_rate: float | None
    self_span_count: int
    mean_self_ms: float | None


class VersionSplit(_Model):
    service: str
    versions: tuple[VersionStats, ...]  # sorted by version
    new_version: str | None
    new_version_source: Literal["baseline", "hint"] | None
    old_pooled: VersionStats | None  # all other versions together
    verdict: Literal["worse", "not_worse", "inconclusive"]
    reason: str


# ------------------------------------------------------------------ signatures

PlatformKind = Literal[
    "oom_killed",
    "crash_loop_back_off",
    "image_pull",
    "probe_failed",
    "failed_scheduling",
    "evicted",
    "back_off_restart",
]
LogKind = Literal[
    "timeout",
    "deadline_exceeded",
    "connection_refused",
    "no_such_host",
    "too_many_open_files",
    "invalid_config",
]


class PlatformSignature(_Model):
    """A platform signature from a Kubernetes event or a pod status. Sets K = 1."""

    service: str
    kind: PlatformKind
    at: AwareDatetime | None
    object: str  # e.g. "Pod/payment-7c9f5d-x2k8p"
    origin: Literal["event", "pod_status"]
    hint: str | None  # a Category value; advisory, never in the score


class LogTemplate(_Model):
    """A log template of one service in the window (built by the collector)."""

    service: str
    template: str
    count_window: int = 0


class LogSignature(_Model):
    """A known log template. For the pack and the category hint; never counts in K."""

    service: str
    kind: LogKind
    template: str
    hint: str | None  # a Category value or None; advisory, never in the score


# ------------------------------------------------------------------ changes


class ConsideredChange(_Model):
    service: str
    kind: str
    at: AwareDatetime
    delta_t_min: float | None  # onset - change, minutes; None without an onset
    proximity: float | None  # exp(-dt / decay) for 0 <= dt <= max; 0 beyond; None
    # when the service has no onset or the change came after it
    service_has_onset: bool
    precedes_onset: bool
    after_onset: bool
    initial_deploy: bool | None
    initial_deploy_unknown: bool  # initial_deploy is None: counted, but flagged
    counted: bool  # contributes to C


class ChangeProximity(_Model):
    c: dict[str, float]
    considered: tuple[ConsideredChange, ...]


# ------------------------------------------------------------------ scores

CandidateFlag = Literal[
    "low_sample", "baseline_traces_missing", "insufficient_baseline", "missing_data"
]


class CandidateScore(_Model):
    service: str
    A: float
    O: float
    T: float
    E: float
    K: float
    C: float
    D: float
    score: float  # 3 decimals
    onset_ts: AwareDatetime | None
    onset_source: OnsetSource | None
    flags: tuple[CandidateFlag, ...]


class RcaResult(_Model):
    candidates: tuple[CandidateScore, ...]  # ranked
    onsets: tuple[ServiceOnset, ...]
    origin: OriginShares
    self_time: SelfTimeShares
    edge_gaps: tuple[EdgeGap, ...]
    version_splits: tuple[VersionSplit, ...]
    considered_changes: tuple[ConsideredChange, ...]
    platform_signatures: tuple[PlatformSignature, ...]
    log_signatures: tuple[LogSignature, ...]
