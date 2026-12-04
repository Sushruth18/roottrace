"""Platform alerts from the change watcher's pods and events watches (SK).

    name              severity  raised when
    OOMKilled         critical  a container's last (or current) termination is OOMKilled
                                and finished in the last 5 minutes
    CrashLoopBackOff  critical  a container is waiting with reason CrashLoopBackOff
    ProbeFailing      warning   at least 3 Unhealthy events within 60 s for one pod

They go through MS's intake (ingest_alert / resolve_alert, source "k8s"), so they
group into incidents like any other alert. The service is the pod's `app` label; the
pod name is a label that intake leaves out of the fingerprint, so replicas of one
service share one alert.

An alert is resolved when its condition has been gone for 2 minutes on every pod that
had it: the pod is Ready (or deleted) and nothing new was seen. Alerts that were
firing when the watcher stopped are picked up from the database at the next start.

Reads Kubernetes objects handed to it; never calls Kubernetes. Events about
experiment tooling are dropped (is_tooling_event).
"""

from __future__ import annotations

import json
import logging
import re
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.db.models import Alert
from app.db.session import SessionFactory
from app.ingest.alerts import (
    MAX_DESCRIPTION_CHARS,
    AlertIn,
    fingerprint,
    ingest_alert,
    resolve_alert,
)
from app.telemetry.k8s import is_tooling_event, parse_event
from app.telemetry.models import SERVICES

logger = logging.getLogger(__name__)

OOM_KILLED = "OOMKilled"
CRASH_LOOP = "CrashLoopBackOff"
PROBE_FAILING = "ProbeFailing"
SEVERITY = {OOM_KILLED: "critical", CRASH_LOOP: "critical", PROBE_FAILING: "warning"}

PROBE_COUNT = 3
PROBE_WINDOW = timedelta(seconds=60)
GONE_FOR = timedelta(seconds=120)
OOM_RECENT = timedelta(minutes=5)  # older terminations are history, not an alert

_CONTAINER_RE = re.compile(r"spec\.(?:initC|c)ontainers\{([^}]+)\}")


def _time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value).astimezone(UTC) if value else None


@dataclass
class _Pod:
    app: str | None
    ready_since: datetime | None = None  # None: not Ready
    gone_at: datetime | None = None

    def ok(self, now: datetime) -> bool:
        """Healthy, or deleted, for GONE_FOR."""
        since = self.gone_at or self.ready_since
        return since is not None and now - since >= GONE_FOR


@dataclass
class _Condition:
    service: str
    name: str
    pods: dict[str, datetime]  # pod -> when it last showed the condition


class PlatformAlerter:
    """Single-threaded: the watcher's main loop calls observe_* and tick()."""

    def __init__(
        self,
        sessions: SessionFactory,
        settings: Settings,
        namespace: str,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.sessions = sessions
        self.settings = settings
        self.namespace = namespace
        self.clock = clock or (lambda: datetime.now(UTC))
        self.pods: dict[str, _Pod] = {}
        self.pods_synced = False  # nothing is resolved before the first pod listing
        self.active: dict[str, _Condition] = {}  # fingerprint -> condition
        self._to_ingest: dict[str, AlertIn] = {}  # not yet stored (database down)
        self._event_counts: dict[str, int] = {}
        self._unhealthy: dict[str, deque[tuple[datetime, str]]] = {}
        self._seen_oom: set[tuple[str, str, datetime]] = set()

    def load_firing(self) -> int:
        """Take over the k8s alerts that are still firing, so they get resolved."""
        now = self.clock()
        with self.sessions() as session:
            rows = session.scalars(
                select(Alert).where(Alert.source == "k8s", Alert.status == "firing")
            ).all()
        for row in rows:
            labels = row.labels or {}
            if labels.get("namespace") != self.namespace or row.service is None:
                continue
            self.active.setdefault(
                row.fingerprint,
                _Condition(row.service, row.name, {labels.get("pod", ""): now}),
            )
        return len(self.active)

    # ------------------------------------------------------------ pods

    def observe_pod(
        self, item: dict[str, Any], at: datetime, *, deleted: bool = False
    ) -> None:
        meta, status = item.get("metadata") or {}, item.get("status") or {}
        name = meta.get("name", "")
        app = (meta.get("labels") or {}).get("app")
        pod = self.pods.setdefault(name, _Pod(app))
        pod.app = app
        if deleted:
            pod.gone_at = pod.gone_at or at
            return
        pod.gone_at = None
        ready = any(
            c.get("type") == "Ready" and c.get("status") == "True"
            for c in status.get("conditions") or []
        )
        pod.ready_since = (pod.ready_since or at) if ready else None
        if app not in SERVICES:
            return
        for cs in status.get("containerStatuses") or []:
            container = cs.get("name", "")
            state = cs.get("state") or {}
            if (state.get("waiting") or {}).get("reason") == CRASH_LOOP:
                self._raise(
                    CRASH_LOOP,
                    app,
                    name,
                    container,
                    starts_at=at,
                    bad_at=at,
                    description=(
                        f"container {container} in pod {name} is in CrashLoopBackOff "
                        f"after {cs.get('restartCount', 0)} restarts"
                    ),
                )
            for terminated in (
                state.get("terminated"),
                (cs.get("lastState") or {}).get("terminated"),
            ):
                if not terminated or terminated.get("reason") != OOM_KILLED:
                    continue
                finished = _time(terminated.get("finishedAt"))
                if finished is None or at - finished > OOM_RECENT:
                    continue
                if (name, container, finished) in self._seen_oom:
                    continue
                self._seen_oom.add((name, container, finished))
                self._raise(
                    OOM_KILLED,
                    app,
                    name,
                    container,
                    starts_at=finished,
                    bad_at=finished,
                    description=(
                        f"container {container} in pod {name} was OOMKilled "
                        f"(exit code {terminated.get('exitCode')})"
                    ),
                )

    def sync_pods(self, items: Iterable[dict[str, Any]], at: datetime) -> None:
        """A full pod listing: pods we knew that are not in it are gone."""
        seen = set()
        for item in items:
            seen.add((item.get("metadata") or {}).get("name", ""))
            self.observe_pod(item, at)
        for name, pod in self.pods.items():
            if name not in seen:
                pod.gone_at = pod.gone_at or at
        for condition in self.active.values():
            for name in condition.pods:
                if name not in self.pods:  # deleted while we were not watching
                    self.pods[name] = _Pod(condition.service, gone_at=at)
        self.pods_synced = True

    # ------------------------------------------------------------ events

    def observe_event(self, item: dict[str, Any], at: datetime) -> None:
        if is_tooling_event(item):
            return
        event = parse_event(item)
        if event.reason != "Unhealthy" or event.kind != "Pod" or event.last_at is None:
            return
        uid = (item.get("metadata") or {}).get("uid") or (
            f"{event.name}/{event.message}"
        )
        before = self._event_counts.get(uid)
        self._event_counts[uid] = event.count
        if before is None:
            # Seen for the first time: its count is only usable if all of it is recent.
            recent = event.first_at and event.last_at - event.first_at <= PROBE_WINDOW
            new = event.count if recent else 1
        else:
            new = event.count - before
        if new <= 0 or at - event.last_at > PROBE_WINDOW:
            return  # nothing new, or old news (events are listed for an hour or more)
        match = _CONTAINER_RE.search(
            (item.get("involvedObject") or {}).get("fieldPath", "")
        )
        container = match.group(1) if match else ""
        seen = self._unhealthy.setdefault(event.name, deque(maxlen=50))
        seen.extend([(event.last_at, container)] * min(new, 50))
        for condition in self.active.values():
            if condition.name == PROBE_FAILING and event.name in condition.pods:
                condition.pods[event.name] = max(
                    condition.pods[event.name], event.last_at
                )
        self._check_probes(event.name, at)

    def _check_probes(self, pod_name: str, now: datetime) -> None:
        seen = self._unhealthy.get(pod_name)
        pod = self.pods.get(pod_name)
        if not seen or pod is None or pod.app not in SERVICES:
            return  # the pod may not be listed yet: tick() tries again
        if pod.gone_at is not None:
            return  # late events about a pod that has been deleted
        latest = max(at for at, _ in seen)
        window = [(at, c) for at, c in seen if latest - at <= PROBE_WINDOW]
        if len(window) < PROBE_COUNT or now - latest > PROBE_WINDOW:
            return
        first, container = min(window)
        self._raise(
            PROBE_FAILING,
            pod.app,
            pod_name,
            container,
            starts_at=first,
            bad_at=latest,
            description=(
                f"{len(window)} failed probes within "
                f"{int(PROBE_WINDOW.total_seconds())} s on pod {pod_name}"
            ),
        )

    # ------------------------------------------------------------ alerts

    def _raise(
        self,
        name: str,
        service: str,
        pod: str,
        container: str,
        *,
        starts_at: datetime,
        bad_at: datetime,
        description: str,
    ) -> None:
        alert = AlertIn(
            name=name,
            service=service,
            severity=SEVERITY[name],
            description=description[:MAX_DESCRIPTION_CHARS],
            labels={
                "alertname": name,
                "service_name": service,
                "severity": SEVERITY[name],
                "namespace": self.namespace,
                "kind": "Pod",
                "reason": name,
                "container": container,
                "pod": pod,
            },
            source="k8s",
            starts_at=starts_at,
        )
        print_ = fingerprint(alert)
        condition = self.active.get(print_)
        if condition is None:
            self.active[print_] = _Condition(service, name, {pod: bad_at})
            self._to_ingest[print_] = alert
            self._flush()
        else:
            condition.pods[pod] = max(condition.pods.get(pod, bad_at), bad_at)

    def _flush(self) -> None:
        for print_, alert in list(self._to_ingest.items()):
            try:
                with self.sessions.begin() as session:
                    result = ingest_alert(session, alert, settings=self.settings)
                    incident_id = result.incident.id if result.incident else None
            except SQLAlchemyError as exc:
                logger.warning(
                    "platform alert not stored yet (%s); will retry", type(exc).__name__
                )
                return
            del self._to_ingest[print_]
            logger.info(
                "platform_alert.raised %s",
                json.dumps(
                    {
                        "name": alert.name,
                        "service": alert.service,
                        "severity": alert.severity,
                        "pod": alert.labels.get("pod"),
                        "incident_id": incident_id,
                        "duplicate": result.duplicate,
                    },
                    sort_keys=True,
                ),
            )

    def tick(self) -> None:
        """Retry stores, check probe counts again, resolve what has gone."""
        now = self.clock()
        self._flush()
        for pod_name in list(self._unhealthy):
            seen = self._unhealthy[pod_name]
            if all(now - at > PROBE_WINDOW for at, _ in seen):
                del self._unhealthy[pod_name]
            else:
                self._check_probes(pod_name, now)
        if not self.pods_synced:
            return
        for print_, condition in list(self.active.items()):
            if print_ in self._to_ingest:
                continue
            gone = all(
                now - last >= GONE_FOR
                and (pod := self.pods.get(name)) is not None
                and pod.ok(now)
                for name, last in condition.pods.items()
            )
            if not gone:
                continue
            try:
                with self.sessions.begin() as session:
                    resolve_alert(session, print_, now)
            except SQLAlchemyError as exc:
                logger.warning(
                    "platform alert not resolved yet (%s); will retry",
                    type(exc).__name__,
                )
                return
            del self.active[print_]
            logger.info(
                "platform_alert.resolved %s",
                json.dumps(
                    {"name": condition.name, "service": condition.service},
                    sort_keys=True,
                ),
            )
