"""Signatures (blueprint: K).

- Platform signatures (K = 1) come ONLY from Kubernetes events and pod statuses.
- Log signatures are returned for the pack and as a category hint; they never count
  toward K.
- Hints are Category values from app.ai.schemas, advisory only, never in the score.
  A timeout is a symptom (a cut timeout or a slow callee), so it gets no hint.

Events about experiment tooling are dropped. No service names are hard-coded: an
event is attributed through the pods list, else by matching the given services.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from types import MappingProxyType

from app.ai.schemas import Category
from app.rca import config
from app.rca.types import (
    ChangeRecord,
    LogKind,
    LogSignature,
    LogTemplate,
    PlatformKind,
    PlatformSignature,
)
from app.telemetry.models import K8sEvent, Pod

PLATFORM_HINTS: Mapping[PlatformKind, Category] = MappingProxyType(
    {
        "oom_killed": "memory_exhaustion",
        "evicted": "memory_exhaustion",
        "crash_loop_back_off": "pod_failure",
        "probe_failed": "pod_failure",
        "back_off_restart": "pod_failure",
        "failed_scheduling": "pod_failure",
        "image_pull": "deployment_regression",
    }
)
LOG_HINTS: Mapping[LogKind, Category | None] = MappingProxyType(
    {
        "timeout": None,
        "deadline_exceeded": None,
        "connection_refused": "dependency_unavailable",
        "no_such_host": "dependency_unavailable",
        "too_many_open_files": "pod_failure",
        "invalid_config": "config_error",
    }
)

# Event filter: experiment tooling never reaches the scorer.
_TOOLING_MARKERS = ("chaos-mesh", "chaos-testing")

_IMAGE_PULL = re.compile(
    r"ErrImagePull|ImagePullBackOff|Failed to pull image|Back-off pulling image",
    re.IGNORECASE,
)
_PROBE = re.compile(r"\b(readiness|liveness|startup) probe failed", re.IGNORECASE)
_RESTART_BACKOFF = re.compile(r"back-?off restarting failed container", re.IGNORECASE)

_LOG_PATTERNS: tuple[tuple[LogKind, re.Pattern[str]], ...] = (
    ("timeout", re.compile(r"\btime[d]?[\s-]?out\b|\btimeouts?\b", re.IGNORECASE)),
    ("deadline_exceeded", re.compile(r"deadline[\s_]exceeded", re.IGNORECASE)),
    ("connection_refused", re.compile(r"connection refused", re.IGNORECASE)),
    ("no_such_host", re.compile(r"no such host", re.IGNORECASE)),
    ("too_many_open_files", re.compile(r"too many open files", re.IGNORECASE)),
    (
        "invalid_config",
        re.compile(r"\b(invalid|missing)\b.{0,40}?\bconfig(uration)?\b", re.IGNORECASE),
    ),
)


def _event_kind(ev: K8sEvent) -> PlatformKind | None:
    reason, msg = ev.reason, ev.message
    if reason in ("OOMKilling", "OOMKilled") or "OOMKilled" in msg:
        return "oom_killed"
    if "CrashLoopBackOff" in reason or "CrashLoopBackOff" in msg:
        return "crash_loop_back_off"
    if reason in ("ErrImagePull", "ImagePullBackOff") or _IMAGE_PULL.search(msg):
        return "image_pull"
    if _PROBE.search(msg):
        return "probe_failed"
    if reason == "FailedScheduling":
        return "failed_scheduling"
    if reason == "Evicted":
        return "evicted"
    if _RESTART_BACKOFF.search(msg):
        return "back_off_restart"
    return None


def _is_tooling(ev: K8sEvent) -> bool:
    text = " ".join(
        x or "" for x in (ev.kind, ev.name, ev.namespace, ev.reporting_component)
    ).lower()
    return any(m in text for m in _TOOLING_MARKERS)


def _service_by_name(name: str, services: Sequence[str]) -> str | None:
    hits = [s for s in services if name == s or name.startswith(f"{s}-")]
    return max(hits, key=lambda s: (len(s), s)) if hits else None


def _pod_starting(
    ev: K8sEvent, service: str, changes: Sequence[ChangeRecord], window_start: datetime
) -> bool:
    """All occurrences in the window fall within the grace after one rollout of the
    service. A probe that goes on failing later, or failed in the window before the
    rollout, is not a starting pod. Kubernetes merges repeats into one event, so its
    first time can be hours old: before the window it says nothing."""
    last = ev.last_at or ev.first_at
    if last is None:
        return False
    first = ev.first_at or last
    if first < window_start:
        first = last
    return any(
        c.kind == "rollout"
        and c.service == service
        and c.at <= first
        and last <= c.at + config.PROBE_STARTUP_GRACE
        for c in changes
    )


def platform_signatures(
    events: Iterable[K8sEvent],
    pods: Iterable[Pod],
    services: Sequence[str],
    window_start: datetime,
    changes: Iterable[ChangeRecord] = (),
) -> tuple[PlatformSignature, ...]:
    """Platform signatures in the window, sorted. Events before window_start and pod
    terminations that finished before it are ignored; a container currently waiting
    in CrashLoopBackOff / ImagePullBackOff counts. A probe that fails only while the
    pods of a rollout start is ignored."""
    pods, changes = list(pods), list(changes)
    pod_app = {p.name: p.app for p in pods if p.app}
    out: set[PlatformSignature] = set()

    for ev in events:
        if _is_tooling(ev):
            continue
        kind = _event_kind(ev)
        at = ev.last_at or ev.first_at
        if kind is None or (at is not None and at < window_start):
            continue
        service = (pod_app.get(ev.name) if ev.kind == "Pod" else None) or (
            _service_by_name(ev.name, services)
        )
        if service is None:
            continue
        if kind == "probe_failed" and _pod_starting(ev, service, changes, window_start):
            continue
        out.add(
            PlatformSignature(
                service=service,
                kind=kind,
                at=at,
                object=ev.object,
                origin="event",
                hint=PLATFORM_HINTS[kind],
            )
        )

    for pod in pods:
        if pod.namespace in _TOOLING_MARKERS:
            continue
        service = pod.app or _service_by_name(pod.name, services)
        if service is None:
            continue
        for c in pod.containers:
            found: list[tuple[PlatformKind, datetime | None]] = []
            if c.state_reason == "CrashLoopBackOff":
                found.append(("crash_loop_back_off", None))
            if c.state_reason in ("ImagePullBackOff", "ErrImagePull"):
                found.append(("image_pull", None))
            if (
                c.last_terminated_reason == "OOMKilled"
                and c.last_finished_at is not None
                and c.last_finished_at >= window_start
            ):
                found.append(("oom_killed", c.last_finished_at))
            for kind, at in found:
                out.add(
                    PlatformSignature(
                        service=service,
                        kind=kind,
                        at=at,
                        object=f"Pod/{pod.name}",
                        origin="pod_status",
                        hint=PLATFORM_HINTS[kind],
                    )
                )

    return tuple(
        sorted(
            out,
            key=lambda p: (
                p.service,
                p.kind,
                p.at is None,
                p.at or window_start,
                p.object,
                p.origin,
            ),
        )
    )


def log_signatures(templates: Iterable[LogTemplate]) -> tuple[LogSignature, ...]:
    """Known log templates, one row per (template, kind) match. Never counts in K."""
    out = {
        LogSignature(
            service=t.service, kind=kind, template=t.template, hint=LOG_HINTS[kind]
        )
        for t in templates
        for kind, pattern in _LOG_PATTERNS
        if pattern.search(t.template)
    }
    return tuple(sorted(out, key=lambda s: (s.service, s.kind, s.template)))
