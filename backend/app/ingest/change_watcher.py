"""The change watcher (SK): `python -m app.ingest.change_watcher`, or `make rt-watcher`.

Watches Deployments, ReplicaSets, ConfigMaps, pods and events in RT_WATCH_NAMESPACE
as roottrace-reader and records, as they happen:

    change_events   rollout | restart | scale (Deployments), configmap
    alerts          OOMKilled, CrashLoopBackOff, ProbeFailing (platform_alerts.py)

Changes must be recorded live: Kubernetes events expire after about an hour, and a
rollback reuses a ReplicaSet that keeps its old creation time, so when something
happened cannot be worked out later. It is its own long-running process, not a queue
job (a job running longer than 300 s is run again as stale).

On start it lists the objects (the baseline). Where the latest change_events row of an
object shows another state than the live one, one "catch-up" change is recorded
(new.catch_up = true). Its `at` is when the cluster says it happened: the new
ReplicaSet's creation, or the ConfigMap's newest managedFields time; if neither can be
trusted it is now, and new.time_source says which. A Deployment without any row is
compared with its previous ReplicaSet, if that rollout came after the watcher's first
row in the namespace.

Threads: one per watched resource, which only reads and puts events on a queue; the
main thread owns all state and writes the database. It never writes to Kubernetes
(K8sClient is GET-only) and never reads eval/. Details: docs/change-watcher.md.
"""

from __future__ import annotations

import hashlib
import json
import logging
import queue
import signal
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.models import ChangeEvent
from app.db.session import SessionFactory, make_engine, make_session_factory
from app.ingest.platform_alerts import PlatformAlerter
from app.telemetry.errors import TelemetryUnavailable
from app.telemetry.k8s import (
    COMMIT_ANNOTATION,
    REVISION_ANNOTATION,
    K8sClient,
    KubeConfigError,
    WatchEvent,
)
from app.telemetry.models import SERVICES

logger = logging.getLogger("app.ingest.change_watcher")

RESTARTED_AT = "kubectl.kubernetes.io/restartedAt"
# Set on a ReplicaSet the controller reused (a rollback): its creation time is old.
REVISION_HISTORY = "deployment.kubernetes.io/revision-history"
# new.time_source of a catch-up change: where its `at` came from.
TIME_REPLICASET = "replicaset_created"
TIME_MANAGED_FIELDS = "managed_fields"
TIME_NOTICED = "watcher_catch_up"  # when the watcher noticed: the change is earlier
CONFIG_SUFFIX = "-config"
# What a Deployment row stores for both sides, and what catch-up compares.
STATE_KEYS = (
    "images",
    "annotations",
    "template_hash",
    "restarted_at",
    "replicas",
    "env",  # missing from rows written before it was recorded
)
RESOURCES = ("deployments", "replicasets", "configmaps", "pods", "events")
STATUS_EVERY_S = 60.0
REVISION_WAIT_S = 600.0  # give up waiting for a ReplicaSet's revision
_BACKOFF_MAX_S = 30.0
_LOCK_KEY = 0x52545F4348414E47  # "RT_CHANG": check-then-insert as one step


def _log(event: str, **fields: Any) -> None:
    logger.info("%s %s", event, json.dumps(fields, sort_keys=True, default=str))


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _time(value: Any) -> datetime | None:
    """A Kubernetes timestamp ("2026-12-05T19:19:12Z") as an aware datetime."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)  # 3.11+ reads "Z"
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def managed_fields_time(item: dict[str, Any]) -> datetime | None:
    """The newest metadata.managedFields[].time: the last write to the object (data
    or metadata; ConfigMaps have no status)."""
    times = [
        t
        for entry in (item.get("metadata") or {}).get("managedFields") or []
        if (t := _time(entry.get("time"))) is not None
    ]
    return max(times, default=None)


# ------------------------------------------------------------------ reading objects


def template_key(template: dict[str, Any], *, ignore_restart: bool = False) -> str:
    """A hash of a pod template, equal for a Deployment and its ReplicaSet (which
    adds the pod-template-hash label)."""
    meta = dict(template.get("metadata") or {})
    labels = dict(meta.get("labels") or {})
    annotations = dict(meta.get("annotations") or {})
    labels.pop("pod-template-hash", None)
    if ignore_restart:
        annotations.pop(RESTARTED_AT, None)
    normalized = {
        "labels": labels,
        "annotations": annotations,
        "spec": template.get("spec") or {},
    }
    encoded = json.dumps(normalized, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()[:16]


def plain_env(container: dict[str, Any]) -> dict[str, str | None]:
    """Env name -> plain value. A valueFrom entry keeps only its name (None)."""
    return {
        e["name"]: None if "valueFrom" in e else str(e.get("value", ""))
        for e in container.get("env") or []
    }


def deployment_state(item: dict[str, Any]) -> dict[str, Any]:
    spec = item.get("spec") or {}
    template = spec.get("template") or {}
    annotations = dict((template.get("metadata") or {}).get("annotations") or {})
    restarted_at = annotations.pop(RESTARTED_AT, None)
    replicas = spec.get("replicas")
    return {
        "images": {
            c.get("name", ""): c.get("image", "")
            for c in (template.get("spec") or {}).get("containers") or []
        },
        "annotations": annotations,
        # restartedAt is left out: a restart is not a rollout.
        "template_hash": template_key(template, ignore_restart=True),
        "restarted_at": restarted_at,
        "replicas": 1 if replicas is None else int(replicas),
        "env": {
            c.get("name", ""): plain_env(c)
            for c in (template.get("spec") or {}).get("containers") or []
        },
    }


def classify(old: dict[str, Any], new: dict[str, Any]) -> str | None:
    """The one kind of a Deployment change. When several things changed at once the
    first of rollout, restart, scale wins; old and new still hold everything."""
    if old.get("template_hash") != new.get("template_hash"):
        return "rollout"
    if old.get("restarted_at") != new.get("restarted_at"):
        return "restart"
    if old.get("replicas") != new.get("replicas"):
        return "scale"
    return None


def service_of_configmap(name: str) -> str | None:
    if not name.endswith(CONFIG_SUFFIX):
        return None
    service = name.removesuffix(CONFIG_SUFFIX)
    return service if service in SERVICES else None


def changed_data_keys(old: dict[str, str], new: dict[str, str]) -> list[str]:
    return sorted(k for k in {*old, *new} if old.get(k) != new.get(k))


# ------------------------------------------------------------------ writing rows


@dataclass
class Record:
    """One change_events row, possibly not written yet."""

    id: uuid.UUID
    namespace: str
    service: str
    kind: str
    at: datetime
    object_kind: str
    object_name: str
    old: dict[str, Any]
    new: dict[str, Any]
    revision: int | None = None
    commit: str | None = None
    written: bool = False
    skipped: bool = False  # already recorded earlier
    dirty: bool = False  # written, but revised since

    def summary(self) -> str:
        if self.kind == "configmap":
            keys = ", ".join(self.new.get("changed_keys") or [])
            return f"{self.object_name} changed: {keys}"
        if self.kind == "scale":
            return (
                f"{self.object_name} replicas {self.old.get('replicas')} -> "
                f"{self.new.get('replicas')}"
            )
        if self.kind == "restart":
            return f"{self.object_name} restarted"
        before = ", ".join(sorted((self.old.get("images") or {}).values()))
        after = ", ".join(sorted((self.new.get("images") or {}).values()))
        return f"{self.object_name} rollout: {before} -> {after}"


class ChangeLog:
    """Writes change_events. A row that cannot be written is kept and retried with
    its original time. The same change is never written twice."""

    def __init__(self, sessions: SessionFactory) -> None:
        self.sessions = sessions
        self.queue: list[Record] = []
        self.written = 0
        self._down = False

    def latest(
        self, namespace: str, object_kind: str, name: str
    ) -> tuple[dict, datetime] | None:
        """The `new` state and `at` of the object's latest row."""
        query = (
            select(ChangeEvent.new, ChangeEvent.at)
            .where(
                ChangeEvent.namespace == namespace,
                ChangeEvent.object_kind == object_kind,
                ChangeEvent.object_name == name,
            )
            .order_by(ChangeEvent.at.desc(), ChangeEvent.created_at.desc())
            .limit(1)
        )
        with self.sessions() as session:
            row = session.execute(query).first()
        return None if row is None else (row[0], row[1])

    def first_at(self, namespace: str) -> datetime | None:
        """The earliest row of the namespace: the watcher was in service by then."""
        query = select(func.min(ChangeEvent.at)).where(
            ChangeEvent.namespace == namespace
        )
        with self.sessions() as session:
            return session.scalar(query)

    def add(self, record: Record) -> None:
        self.queue.append(record)
        self.flush()

    def revise(self, record: Record) -> None:
        """The record's revision became known."""
        if record.skipped:
            return
        if record.written:
            record.dirty = True
            self.queue.append(record)
        self.flush()

    def flush(self) -> None:
        while self.queue:
            record = self.queue[0]
            try:
                if not record.written:
                    self._insert(record)
                elif record.dirty:
                    self._update(record)
            except SQLAlchemyError as exc:
                if not self._down:
                    logger.warning(
                        "database unavailable (%s): %d change(s) kept in memory",
                        type(exc).__name__,
                        len(self.queue),
                    )
                    self._down = True
                return
            self._down = False
            self.queue.pop(0)

    def _already_recorded(self, session: Any, record: Record) -> bool:
        same_object = (
            ChangeEvent.namespace == record.namespace,
            ChangeEvent.object_kind == record.object_kind,
            ChangeEvent.object_name == record.object_name,
        )
        if record.object_kind == "Deployment":
            uid, generation = record.new.get("uid"), record.new.get("generation")
            if uid is None or generation is None:
                return False
            return (
                session.scalar(
                    select(ChangeEvent.id)
                    .where(
                        *same_object,
                        ChangeEvent.new["uid"].astext == uid,
                        ChangeEvent.new["generation"].astext == str(generation),
                    )
                    .limit(1)
                )
                is not None
            )
        last = session.scalar(
            select(ChangeEvent.new)
            .where(*same_object)
            .order_by(ChangeEvent.at.desc(), ChangeEvent.created_at.desc())
            .limit(1)
        )
        return last is not None and last.get("data") == record.new.get("data")

    def _insert(self, record: Record) -> None:
        with self.sessions.begin() as session:
            session.execute(
                text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_KEY}
            ).close()
            record.skipped = self._already_recorded(session, record)
            if not record.skipped:
                session.add(
                    ChangeEvent(
                        id=record.id,
                        service=record.service,
                        kind=record.kind,
                        at=record.at,
                        old=record.old,
                        new=dict(record.new),
                        revision=record.revision,
                        commit=record.commit,
                        namespace=record.namespace,
                        object_kind=record.object_kind,
                        object_name=record.object_name,
                        summary=record.summary(),
                    )
                )
        record.written = True
        record.dirty = False
        if not record.skipped:
            self.written += 1
            _log(
                "change.recorded",
                service=record.service,
                kind=record.kind,
                object=f"{record.object_kind}/{record.object_name}",
                revision=record.revision,
                catch_up=bool(record.new.get("catch_up")),
                at=record.at.isoformat(),
                time_source=record.new.get("time_source"),
            )

    def _update(self, record: Record) -> None:
        with self.sessions.begin() as session:
            row = session.get(ChangeEvent, record.id)
            if row is not None:
                row.revision = record.revision
                row.new = dict(record.new)
        record.dirty = False
        _log(
            "change.revision",
            service=record.service,
            object=f"{record.object_kind}/{record.object_name}",
            revision=record.revision,
        )


# ------------------------------------------------------------------ the state machine


@dataclass
class _Deployment:
    state: dict[str, Any]
    uid: str | None
    generation: int | None
    revision: int | None


@dataclass
class _ReplicaSet:
    owner: str
    revision: int | None
    key: str  # template_key
    created: str | None
    reused: bool = False  # by a rollback: `created` is not when it became current


@dataclass
class _Pending:
    """A rollout or restart whose ReplicaSet revision is not known yet."""

    record: Record
    deployment: str
    key: str
    after: int | None  # the revision must be higher than this
    since: float


class ChangeTracker:
    """Compares each object with what was known and records the difference.

    Deleted objects stay known, so one that comes back is compared with what it was.
    """

    def __init__(self, namespace: str, log: ChangeLog) -> None:
        self.namespace = namespace
        self.log = log
        self.deployments: dict[str, _Deployment] = {}
        self.replicasets: dict[str, _ReplicaSet] = {}
        self.configmaps: dict[str, dict[str, str]] = {}
        self._pending: list[_Pending] = []

    @property
    def pending_revisions(self) -> int:
        return len(self._pending)

    # -------------------------------------------------------- baseline

    def baseline(
        self,
        deployments: list[dict],
        replicasets: list[dict],
        configmaps: list[dict],
        at: datetime,
    ) -> int:
        """Take the first listing and record catch-up changes. Returns their number.
        Raises SQLAlchemyError, having changed nothing, if the rows cannot be read.
        `at` is now: the time of a catch-up change only when nothing better is known."""
        last = {}
        for kind, items in (("Deployment", deployments), ("ConfigMap", configmaps)):
            for item in items:
                name = item["metadata"]["name"]
                last[kind, name] = self.log.latest(self.namespace, kind, name)
        since = self.log.first_at(self.namespace)
        for item in replicasets:
            self.observe_replicaset(item)

        found = 0
        for item in deployments:
            name = item["metadata"]["name"]
            if name not in SERVICES:
                continue
            seen = self._seen(item)
            self.deployments[name] = seen
            row = last["Deployment", name]
            if row is None or "template_hash" not in row[0]:
                record = self._missed_rollout(item, seen, replicasets, since, at)
                if record is not None:
                    self.log.add(record)
                    found += 1
                continue
            before, before_at = row
            old = {k: before.get(k) for k in STATE_KEYS}
            kind = classify(old, seen.state)
            if kind is None:
                continue
            record = self._deployment_record(item, seen, kind, old, at, catch_up=True)
            when = None
            if kind != "scale":
                record.revision = seen.revision
                for rs_name, rs in self.replicasets.items():
                    if rs.owner == name and rs.revision == seen.revision:
                        record.new["replicaset"] = rs_name
                        record.new["replicaset_created"] = rs.created
                        # A reused ReplicaSet (rollback) keeps its old creation time.
                        when = None if rs.reused else _time(rs.created)
            self._stamp(record, when, TIME_REPLICASET, after=before_at, now=at)
            self.log.add(record)
            found += 1

        for item in configmaps:
            name = item["metadata"]["name"]
            if service_of_configmap(name) is None:
                continue
            data = self._data(item)
            row = last["ConfigMap", name]
            if row and "data" in row[0] and row[0]["data"] != data:
                record = self._configmap_record(item, row[0]["data"], data, at, True)
                self._stamp(
                    record,
                    managed_fields_time(item),
                    TIME_MANAGED_FIELDS,
                    after=row[1],
                    now=at,
                )
                self.log.add(record)
                found += 1
            self.configmaps[name] = data
        return found

    @staticmethod
    def _stamp(
        record: Record,
        when: datetime | None,
        source: str,
        *,
        after: datetime | None,
        now: datetime,
    ) -> None:
        """Date a catch-up change `when`, if that is after the object's last row;
        otherwise it stays `now`, marked as such."""
        if when is not None and (after is None or when > after):
            record.at = min(when, now)
            record.new["time_source"] = source
        else:
            record.at = now
            record.new["time_source"] = TIME_NOTICED

    def _missed_rollout(
        self,
        item: dict,
        seen: _Deployment,
        replicasets: list[dict],
        since: datetime | None,
        now: datetime,
    ) -> Record | None:
        """A rollout or restart of a Deployment that has no row yet, made while the
        watcher was down: the live ReplicaSet compared with the one before it.

        Only when its time is known and after `since` (the watcher's first row in the
        namespace): a fresh database, a first deploy or a rollback (a reused
        ReplicaSet, whose creation time is old) give nothing."""
        name = item["metadata"]["name"]
        if since is None or seen.revision is None:
            return None
        owned: dict[int, dict] = {}
        for rs in replicasets:
            meta = rs["metadata"]
            revision = _int((meta.get("annotations") or {}).get(REVISION_ANNOTATION))
            if revision is not None and any(
                ref.get("kind") == "Deployment" and ref.get("name") == name
                for ref in meta.get("ownerReferences") or []
            ):
                owned[revision] = rs
        current = owned.get(seen.revision)
        earlier = [r for r in owned if r < seen.revision]
        if current is None or not earlier:
            return None
        meta = current["metadata"]
        created = _time(meta.get("creationTimestamp"))
        if (
            created is None
            or created <= since
            or REVISION_HISTORY in (meta.get("annotations") or {})
            or template_key(current["spec"]["template"])
            != template_key(item["spec"]["template"])
        ):
            return None
        previous = owned[max(earlier)]
        old = deployment_state(
            {
                "spec": {
                    "template": previous["spec"]["template"],
                    # Not in a ReplicaSet's template: taken as unchanged.
                    "replicas": seen.state["replicas"],
                }
            }
        )
        kind = classify(old, seen.state)
        if kind is None:
            return None
        old["replicaset"] = previous["metadata"]["name"]
        record = self._deployment_record(item, seen, kind, old, now, catch_up=True)
        record.revision = seen.revision
        record.new["replicaset"] = meta["name"]
        record.new["replicaset_created"] = meta.get("creationTimestamp")
        self._stamp(record, created, TIME_REPLICASET, after=since, now=now)
        return record

    # -------------------------------------------------------- watching

    def handle(self, event: WatchEvent) -> None:
        """One event of the deployments, replicasets or configmaps watch."""
        observe = {
            "deployments": self.observe_deployment,
            "configmaps": self.observe_configmap,
        }.get(event.resource)
        if event.type == "RELIST":
            # Changes may have been missed: the times are when we noticed.
            for item in event.items:
                if observe:
                    observe(item, event.at, catch_up=True)
                else:
                    self.observe_replicaset(item)
        elif event.type in ("ADDED", "MODIFIED"):
            if observe:
                observe(event.object, event.at)
            else:
                self.observe_replicaset(event.object)

    @staticmethod
    def _data(item: dict) -> dict[str, str]:
        return {k: str(v) for k, v in (item.get("data") or {}).items()}

    @staticmethod
    def _seen(item: dict) -> _Deployment:
        meta = item["metadata"]
        return _Deployment(
            state=deployment_state(item),
            uid=meta.get("uid"),
            generation=_int(meta.get("generation")),
            revision=_int((meta.get("annotations") or {}).get(REVISION_ANNOTATION)),
        )

    def _deployment_record(
        self,
        item: dict,
        seen: _Deployment,
        kind: str,
        old: dict,
        at: datetime,
        *,
        catch_up: bool,
    ) -> Record:
        new = {
            **seen.state,
            "uid": seen.uid,
            "generation": seen.generation,
            "observed_generation": _int(
                (item.get("status") or {}).get("observedGeneration")
            ),
        }
        if catch_up:  # dated by the caller if the cluster knows better
            new["catch_up"] = True
            new["time_source"] = TIME_NOTICED
        name = item["metadata"]["name"]
        return Record(
            id=uuid.uuid4(),
            namespace=self.namespace,
            service=name,
            kind=kind,
            at=at,
            object_kind="Deployment",
            object_name=name,
            old=old,
            new=new,
            commit=seen.state["annotations"].get(COMMIT_ANNOTATION)
            if kind == "rollout"
            else None,
        )

    def observe_deployment(
        self, item: dict, at: datetime, *, catch_up: bool = False
    ) -> None:
        name = item["metadata"]["name"]
        if name not in SERVICES:
            return
        seen = self._seen(item)
        before = self.deployments.get(name)
        self.deployments[name] = seen
        if before is None:
            return
        kind = classify(before.state, seen.state)
        if kind is not None:  # status-only updates and annotations change nothing
            record = self._deployment_record(
                item, seen, kind, before.state, at, catch_up=catch_up
            )
            self.log.add(record)
            if kind != "scale":
                self._pending.append(
                    _Pending(
                        record=record,
                        deployment=name,
                        key=template_key(item["spec"]["template"]),
                        # A new object counts its revisions from 1 again.
                        after=before.revision if before.uid == seen.uid else None,
                        since=time.monotonic(),
                    )
                )
        self._fill_revisions()

    def observe_replicaset(self, item: dict) -> None:
        meta = item["metadata"]
        owner = next(
            (
                ref.get("name")
                for ref in meta.get("ownerReferences") or []
                if ref.get("kind") == "Deployment"
            ),
            None,
        )
        if owner is None:
            return
        self.replicasets[meta["name"]] = _ReplicaSet(
            owner=owner,
            revision=_int((meta.get("annotations") or {}).get(REVISION_ANNOTATION)),
            key=template_key((item.get("spec") or {}).get("template") or {}),
            created=meta.get("creationTimestamp"),
            reused=REVISION_HISTORY in (meta.get("annotations") or {}),
        )
        self._fill_revisions()

    def _fill_revisions(self) -> None:
        """A rollback reuses an old ReplicaSet, which keeps its old revision until
        the controller updates it: only a higher revision than before counts."""
        waiting = []
        for pending in self._pending:
            matches = [
                (rs.revision, name, rs)
                for name, rs in self.replicasets.items()
                if rs.owner == pending.deployment
                and rs.key == pending.key
                and rs.revision is not None
                and (pending.after is None or rs.revision > pending.after)
            ]
            if matches:
                revision, name, rs = max(matches, key=lambda m: m[0])
                pending.record.revision = revision
                pending.record.new["replicaset"] = name
                pending.record.new["replicaset_created"] = rs.created
                self.log.revise(pending.record)
            elif time.monotonic() - pending.since < REVISION_WAIT_S:
                waiting.append(pending)
        self._pending = waiting

    def _configmap_record(
        self,
        item: dict,
        old: dict[str, str],
        new: dict[str, str],
        at: datetime,
        catch_up: bool,
    ) -> Record:
        meta = item["metadata"]
        state: dict[str, Any] = {
            "data": new,
            "changed_keys": changed_data_keys(old, new),
            "uid": meta.get("uid"),
            "resource_version": meta.get("resourceVersion"),
        }
        if catch_up:  # dated by the caller if the cluster knows better
            state["catch_up"] = True
            state["time_source"] = TIME_NOTICED
        return Record(
            id=uuid.uuid4(),
            namespace=self.namespace,
            service=service_of_configmap(meta["name"]),
            kind="configmap",
            at=at,
            object_kind="ConfigMap",
            object_name=meta["name"],
            old={"data": old},
            new=state,
        )

    def observe_configmap(
        self, item: dict, at: datetime, *, catch_up: bool = False
    ) -> None:
        name = item["metadata"]["name"]
        if service_of_configmap(name) is None:
            return
        data = self._data(item)
        before = self.configmaps.get(name)
        self.configmaps[name] = data
        if before is None or before == data:
            return
        self.log.add(self._configmap_record(item, before, data, at, catch_up))


# ------------------------------------------------------------------ the process


class Watcher:
    def __init__(
        self,
        settings: Settings,
        sessions: SessionFactory,
        client_factory: Callable[[], K8sClient] | None = None,
    ) -> None:
        self.settings = settings
        self.namespace = settings.watch_namespace
        self.client_factory = client_factory or (
            # Read again on every (re)connect: `make rbac-tokens` replaces the file.
            lambda: K8sClient.from_kubeconfig(
                Path(settings.k8s_kubeconfig), settings.telemetry_timeout_s
            )
        )
        self.log = ChangeLog(sessions)
        self.tracker = ChangeTracker(self.namespace, self.log)
        self.alerter = PlatformAlerter(sessions, settings, self.namespace)
        self.events: queue.Queue[WatchEvent] = queue.Queue()
        self.stop = threading.Event()
        self.processed = 0
        self._threads: list[threading.Thread] = []

    # -------------------------------------------------------- startup

    def start_baseline(self) -> dict[str, str | None] | None:
        """List and compare, retrying until it works. Returns the resource versions
        to watch from, or None if stopped first."""
        backoff = 1.0
        while not self.stop.is_set():
            try:
                client = self.client_factory()
                try:
                    listed = {
                        r: client.list_raw(r, self.namespace)
                        for r in ("deployments", "replicasets", "configmaps")
                    }
                finally:
                    client.close()
                alerts = self.alerter.load_firing()
                catch_up = self.tracker.baseline(
                    *(listed[r][0] for r in listed), at=datetime.now(UTC)
                )
            except (TelemetryUnavailable, KubeConfigError, SQLAlchemyError) as exc:
                reason = (
                    f"database: {type(exc).__name__}"
                    if isinstance(exc, SQLAlchemyError)
                    else str(exc)
                )
                logger.warning("cannot start yet: %s; retry in %.0f s", reason, backoff)
                self.stop.wait(backoff)
                backoff = min(backoff * 2, _BACKOFF_MAX_S)
                continue
            _log(
                "watcher.baseline",
                namespace=self.namespace,
                deployments=len(self.tracker.deployments),
                replicasets=len(self.tracker.replicasets),
                configmaps=len(self.tracker.configmaps),
                catch_up=catch_up,
                firing_k8s_alerts=alerts,
            )
            return {r: listed[r][1] for r in listed}
        return None

    # -------------------------------------------------------- reading

    def _read(self, resource: str, version: str | None) -> None:
        backoff = 1.0
        while not self.stop.is_set():
            client = None
            try:
                client = self.client_factory()
                for event in client.watch(
                    resource,
                    self.namespace,
                    version,
                    timeout_s=self.settings.watch_timeout_s,
                    stop=self.stop,
                ):
                    version = event.resource_version or version
                    backoff = 1.0
                    if event.type != "BOOKMARK":
                        self.events.put(event)
            except (TelemetryUnavailable, KubeConfigError) as exc:
                hint = (
                    " (token expired? run `make rbac-tokens`)"
                    if getattr(exc, "status", None) in (401, 403)
                    else ""
                )
                logger.warning("watch %s stopped: %s%s", resource, exc, hint)
            except Exception:  # a watch must not die silently
                logger.exception("watch %s failed", resource)
            finally:
                if client is not None:
                    client.close()
            if not self.stop.is_set():
                self.stop.wait(backoff)
                backoff = min(backoff * 2, _BACKOFF_MAX_S)

    # -------------------------------------------------------- processing

    def process(self, event: WatchEvent) -> None:
        self.processed += 1
        if event.resource == "pods":
            if event.type == "RELIST":
                self.alerter.sync_pods(event.items, event.at)
            else:
                self.alerter.observe_pod(
                    event.object, event.at, deleted=event.type == "DELETED"
                )
        elif event.resource == "events":
            if event.type == "RELIST":
                for item in event.items:
                    self.alerter.observe_event(item, event.at)
            elif event.type in ("ADDED", "MODIFIED"):
                self.alerter.observe_event(event.object, event.at)
        else:
            self.tracker.handle(event)

    def _safely(self, action: Callable[[], object], what: str) -> None:
        try:
            action()
        except Exception:  # one odd object must not stop the watcher
            logger.exception("%s failed", what)

    def status(self) -> dict[str, Any]:
        return {
            "namespace": self.namespace,
            "streams_alive": sum(t.is_alive() for t in self._threads),
            "events_processed": self.processed,
            "changes_recorded": self.log.written,
            "pending_writes": len(self.log.queue),
            "pending_revisions": self.tracker.pending_revisions,
            "platform_alerts_firing": len(self.alerter.active),
        }

    def run(self) -> int:
        """Until stop is set. Returns the exit code."""
        _log(
            "watcher.starting",
            namespace=self.namespace,
            watch_timeout_s=self.settings.watch_timeout_s,
        )
        versions = self.start_baseline()
        if versions is None:
            _log("watcher.stopped", **self.status())
            return 0
        self._threads = [
            threading.Thread(
                target=self._read,
                args=(resource, versions.get(resource)),
                name=f"watch-{resource}",
                daemon=True,  # blocked in a read: nothing to wait for at exit
            )
            for resource in RESOURCES
        ]
        for thread in self._threads:
            thread.start()

        next_tick = next_status = time.monotonic()
        next_status += STATUS_EVERY_S
        while not self.stop.is_set():
            try:
                event = self.events.get(timeout=0.5)
            except queue.Empty:
                pass
            else:
                self._safely(lambda e=event: self.process(e), "processing an event")
            now = time.monotonic()
            if now >= next_tick:
                next_tick = now + 1.0
                self._safely(self.log.flush, "writing changes")
                self._safely(self.alerter.tick, "platform alerts")
            if now >= next_status:
                next_status = now + STATUS_EVERY_S
                _log("watcher.status", **self.status())

        while not self.events.empty():  # what was received is not thrown away
            event = self.events.get_nowait()
            self._safely(lambda e=event: self.process(e), "processing an event")
        self._safely(self.log.flush, "writing changes")
        if self.log.queue:
            logger.error("%d change(s) could not be written", len(self.log.queue))
        _log("watcher.stopped", **self.status())
        return 1 if self.log.queue else 0


def main() -> int:
    configure_logging()
    settings = get_settings()
    engine = make_engine(settings, pool_size=2)
    watcher = Watcher(settings, make_session_factory(engine))

    def stop(signum: int, _frame: object) -> None:
        watcher.stop.set()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    try:
        return watcher.run()
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
