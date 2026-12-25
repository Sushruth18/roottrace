"""Candidate scoring (blueprint: candidate score).

score(s) = 0.25A + 0.25O + 0.15T + 0.15E + 0.10K + 0.10C - 0.20D, weights from
config.py only. Ranking: score descending, then onset ascending (None last), then
service name.

- E: 1 for the earliest onset, falling linearly to 0 at EARLINESS_SPAN later; 0
  without an onset.
- D: 1 when some DIRECT callee of s has a strictly earlier onset and a higher O or
  T. Callees without an onset never explain anything; s without an onset has D = 0.
  Not transitive (known limitation, see README).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from app.rca import config
from app.rca.anomaly import service_onset
from app.rca.changes import proximity
from app.rca.signatures import log_signatures, platform_signatures
from app.rca.traces import (
    added_self_time_shares,
    edge_gaps,
    error_origin_shares,
    version_split,
)
from app.rca.types import (
    CandidateFlag,
    CandidateScore,
    ChangeProximity,
    ChangeRecord,
    ErrorEvent,
    LogTemplate,
    OnsetSource,
    RcaResult,
    SignalInput,
)
from app.telemetry.models import K8sEvent, Pod, Trace


@dataclass(frozen=True)
class RcaInputs:
    """Everything the scorer needs, built by the collector. rca does no I/O."""

    window_start: datetime
    services: Sequence[str]  # candidates to score (from the topology)
    signals: Sequence[SignalInput] = ()
    error_events: Sequence[ErrorEvent] = ()  # each service's OWN errors
    baseline_traces: Sequence[Trace] = ()
    incident_traces: Sequence[Trace] = ()  # cut to the window
    k8s_events: Sequence[K8sEvent] = ()
    pods: Sequence[Pod] = ()
    log_templates: Sequence[LogTemplate] = ()
    changes: Sequence[ChangeRecord] = ()
    adjacency: Mapping[str, Sequence[str]] = field(
        default_factory=dict
    )  # caller -> callees


@dataclass(frozen=True)
class Partial:
    """Per-service components computed before E, C, D (the combine() layer input)."""

    service: str
    A: float
    O: float
    T: float
    K: float
    onset_ts: datetime | None
    onset_source: OnsetSource | None = None
    flags: frozenset[CandidateFlag] = frozenset()


def earliness(onset: datetime | None, earliest: datetime | None) -> float:
    if onset is None or earliest is None:
        return 0.0
    late = (onset - earliest).total_seconds()
    return max(0.0, 1.0 - late / config.EARLINESS_SPAN.total_seconds())


def downstream_flag(
    service: str,
    adjacency: Mapping[str, Sequence[str]],
    onsets: Mapping[str, datetime | None],
    o: Mapping[str, float],
    t: Mapping[str, float],
) -> bool:
    """D(s): a DIRECT callee with a strictly earlier onset and a higher O or T."""
    mine = onsets.get(service)
    if mine is None:
        return False
    seen = {service}  # guard: self-edges and duplicate edges are skipped
    for callee in sorted(set(adjacency.get(service, ()))):
        if callee in seen:
            continue
        seen.add(callee)
        theirs = onsets.get(callee)
        if theirs is None or not theirs < mine:
            continue
        if o.get(callee, 0.0) > o.get(service, 0.0) or t.get(callee, 0.0) > t.get(
            service, 0.0
        ):
            return True
    return False


def weighted(
    a: float, o: float, t: float, e: float, k: float, c: float, d: float
) -> float:
    return (
        config.W_A * a
        + config.W_O * o
        + config.W_T * t
        + config.W_E * e
        + config.W_K * k
        + config.W_C * c
        - config.W_D * d
    )


def _rank_key(c: CandidateScore) -> tuple:
    return (-c.score, c.onset_ts is None, c.onset_ts or datetime.max, c.service)


def combine(
    partials: Iterable[Partial],
    adjacency: Mapping[str, Sequence[str]],
    changes: Iterable[ChangeRecord],
) -> tuple[tuple[CandidateScore, ...], ChangeProximity]:
    """E, C and D from onsets, changes and topology; then the score and the ranking."""
    parts = sorted(partials, key=lambda p: p.service)
    onsets = {p.service: p.onset_ts for p in parts}
    o = {p.service: p.O for p in parts}
    t = {p.service: p.T for p in parts}
    earliest = min((x for x in onsets.values() if x is not None), default=None)
    prox = proximity(changes, onsets)
    rows = []
    for p in parts:
        e = earliness(p.onset_ts, earliest)
        c = prox.c.get(p.service, 0.0)
        d = 1.0 if downstream_flag(p.service, adjacency, onsets, o, t) else 0.0
        rows.append(
            CandidateScore(
                service=p.service,
                A=p.A,
                O=p.O,
                T=p.T,
                E=e,
                K=p.K,
                C=c,
                D=d,
                score=round(weighted(p.A, p.O, p.T, e, p.K, c, d), 3),
                onset_ts=p.onset_ts,
                onset_source=p.onset_source,
                flags=tuple(sorted(p.flags)),
            )
        )
    return tuple(sorted(rows, key=_rank_key)), prox


def _version_hints(changes: Iterable[ChangeRecord]) -> dict[str, str]:
    """Latest new_version per service from the change records."""
    hints: dict[str, str] = {}
    for ch in sorted(changes, key=lambda c: (c.at, c.service, c.new_version or "")):
        if ch.new_version:
            hints[ch.service] = ch.new_version
    return hints


def score_candidates(inputs: RcaInputs) -> RcaResult:
    services = sorted(set(inputs.services))
    ws = inputs.window_start
    onsets = {
        s: service_onset(s, inputs.signals, inputs.error_events, ws) for s in services
    }
    origin = error_origin_shares(inputs.incident_traces)
    selft = added_self_time_shares(inputs.baseline_traces, inputs.incident_traces)
    plat = platform_signatures(
        inputs.k8s_events, inputs.pods, services, ws, inputs.changes
    )
    with_k = {p.service for p in plat}

    partials = []
    for s in services:
        so = onsets[s]
        flags: set[CandidateFlag] = set()
        if origin.low_sample:
            flags.add("low_sample")
        if selft.baseline_traces_missing:
            flags.add("baseline_traces_missing")
        if any(
            r.status in ("insufficient_baseline", "series_starts_in_window")
            for r in so.signals
        ):
            flags.add("insufficient_baseline")
        if so.missing_data:
            flags.add("missing_data")
        partials.append(
            Partial(
                service=s,
                A=so.strength_a,
                O=origin.shares.get(s, 0.0),
                T=selft.shares.get(s, 0.0),
                K=1.0 if s in with_k else 0.0,
                onset_ts=so.onset_ts,
                onset_source=so.onset_source,
                flags=frozenset(flags),
            )
        )

    adjacency = {k: tuple(sorted(set(v))) for k, v in inputs.adjacency.items()}
    ranked, prox = combine(partials, adjacency, inputs.changes)
    return RcaResult(
        candidates=ranked,
        onsets=tuple(onsets[s] for s in services),
        origin=origin,
        self_time=selft,
        edge_gaps=edge_gaps(inputs.baseline_traces, inputs.incident_traces),
        version_splits=version_split(
            inputs.incident_traces,
            inputs.baseline_traces,
            _version_hints(inputs.changes),
        ),
        considered_changes=prox.considered,
        platform_signatures=plat,
        log_signatures=log_signatures(inputs.log_templates),
    )
