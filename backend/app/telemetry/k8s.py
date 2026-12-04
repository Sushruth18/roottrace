"""Kubernetes API, read-only by construction. No Kubernetes client library.

`KubeConfig.load()` reads a token-based kubeconfig (server, CA, bearer token): the
files `make rbac-up` writes to secrets/. Client-certificate, exec and auth-provider
kubeconfigs are refused: RootTrace must run as roottrace-reader, never as the admin.

`K8sClient` sends GETs only, through ReadOnlyHTTP (which has no other method). Even
with a token that could write, nothing here can. `watch()` is the same GET with
?watch=1, read line by line.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import ssl
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml

from app.telemetry.errors import TelemetryUnavailable
from app.telemetry.http import ReadOnlyHTTP
from app.telemetry.models import (
    ConfigMap,
    ContainerImage,
    ContainerStatus,
    Deployment,
    EventList,
    Health,
    K8sEvent,
    Pod,
    PodLogs,
    ReplicaSet,
    utc,
)

logger = logging.getLogger(__name__)

SOURCE = "kubernetes"
COMMIT_ANNOTATION = "roottrace.io/commit"
REVISION_ANNOTATION = "deployment.kubernetes.io/revision"
# ConfigMaps every namespace has; not configuration of the app.
IGNORED_CONFIGMAPS = frozenset({"kube-root-ca.crt"})
# Events about experiment tooling never reach RootTrace (blueprint): see is_tooling_event.
_TOOLING_API_GROUP = "chaos-mesh.org"
_TOOLING_COMPONENT = "chaos-mesh"
_TOOLING_NAMESPACE = "chaos-testing"
_PAGE = 500

# What watch() and list_raw() accept: resource -> API group path.
WATCH_RESOURCES = {
    "deployments": "/apis/apps/v1",
    "replicasets": "/apis/apps/v1",
    "configmaps": "/api/v1",
    "pods": "/api/v1",
    "events": "/api/v1",
}
WATCH_TIMEOUT_S = 300  # the server ends each connection after this; we reconnect
_READ_MARGIN_S = 15.0  # silence this long past the server timeout: a dead connection
_BACKOFF_MIN_S = 1.0
_BACKOFF_MAX_S = 30.0


class KubeConfigError(ValueError):
    """The kubeconfig is missing, malformed or not token-based. Never holds the token."""


@dataclass(frozen=True)
class KubeConfig:
    server: str
    namespace: str | None
    ca_pem: str | None = None
    insecure: bool = False
    token: str = field(default="", repr=False)  # never printed

    @classmethod
    def load(cls, path: Path, context: str | None = None) -> KubeConfig:
        try:
            doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise KubeConfigError(
                f"kubeconfig {path} not found: run `make rbac-up` (or make rbac-tokens)"
            ) from None
        except (OSError, yaml.YAMLError) as exc:
            raise KubeConfigError(f"kubeconfig {path}: {type(exc).__name__}") from None
        if not isinstance(doc, dict):
            raise KubeConfigError(f"kubeconfig {path} is not a mapping")

        def named(section: str, name: str) -> dict[str, Any]:
            for item in doc.get(section) or []:
                if item.get("name") == name:
                    return item.get(section[:-1]) or {}
            raise KubeConfigError(
                f"kubeconfig {path}: no {section[:-1]} named {name!r}"
            )

        ctx_name = context or doc.get("current-context")
        if not ctx_name:
            raise KubeConfigError(f"kubeconfig {path}: no current-context")
        ctx = named("contexts", ctx_name)
        cluster = named("clusters", ctx.get("cluster", ""))
        user = named("users", ctx.get("user", ""))

        refused = [
            k
            for k in (
                "client-certificate",
                "client-certificate-data",
                "client-key",
                "client-key-data",
                "exec",
                "auth-provider",
                "username",
                "password",
            )
            if k in user
        ]
        if refused:
            raise KubeConfigError(
                f"kubeconfig {path}: user uses {', '.join(refused)}; only bearer-token "
                "kubeconfigs are accepted (RootTrace reads as roottrace-reader: "
                "`make rbac-up` writes secrets/roottrace-reader.kubeconfig)"
            )
        token = user.get("token")
        if not token and user.get("tokenFile"):
            try:
                token = Path(user["tokenFile"]).read_text(encoding="utf-8").strip()
            except OSError:
                raise KubeConfigError(
                    f"kubeconfig {path}: tokenFile unreadable"
                ) from None
        if not token:
            raise KubeConfigError(f"kubeconfig {path}: user has no token")
        server = cluster.get("server")
        if not server or not str(server).startswith("https://"):
            raise KubeConfigError(f"kubeconfig {path}: cluster server must be https://")

        ca_pem = None
        if cluster.get("certificate-authority-data"):
            try:
                ca_pem = base64.b64decode(
                    cluster["certificate-authority-data"]
                ).decode()
            except (binascii.Error, UnicodeDecodeError):
                raise KubeConfigError(f"kubeconfig {path}: bad CA data") from None
        elif cluster.get("certificate-authority"):
            try:
                ca_pem = Path(cluster["certificate-authority"]).read_text()
            except OSError:
                raise KubeConfigError(
                    f"kubeconfig {path}: CA file unreadable"
                ) from None
        return cls(
            server=str(server),
            namespace=ctx.get("namespace"),
            ca_pem=ca_pem,
            insecure=bool(cluster.get("insecure-skip-tls-verify", False)),
            token=str(token),
        )

    def ssl_context(self) -> ssl.SSLContext | bool:
        if self.insecure:
            return False
        if self.ca_pem:
            return ssl.create_default_context(cadata=self.ca_pem)
        return True


# ------------------------------------------------------------------ parsing


def _time(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value).astimezone(UTC)


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _containers(spec: dict[str, Any]) -> list[ContainerImage]:
    return [
        ContainerImage(name=c.get("name", ""), image=c.get("image", ""))
        for c in spec.get("containers") or []
    ]


def _owner(meta: dict[str, Any], kind: str) -> str | None:
    for ref in meta.get("ownerReferences") or []:
        if ref.get("kind") == kind:
            return ref.get("name")
    return None


def parse_pod(item: dict[str, Any]) -> Pod:
    meta, status = item.get("metadata") or {}, item.get("status") or {}
    containers = []
    for cs in status.get("containerStatuses") or []:
        state = cs.get("state") or {}
        state_name = next(iter(state), "unknown")
        detail = state.get(state_name) or {}
        last = (cs.get("lastState") or {}).get("terminated") or {}
        containers.append(
            ContainerStatus(
                name=cs.get("name", ""),
                image=cs.get("image", ""),
                ready=bool(cs.get("ready")),
                restart_count=int(cs.get("restartCount") or 0),
                state=state_name,
                state_reason=detail.get("reason"),
                started_at=_time(detail.get("startedAt")),
                last_terminated_reason=last.get("reason"),
                last_exit_code=_int(last.get("exitCode")),
                last_finished_at=_time(last.get("finishedAt")),
            )
        )
    labels = dict(meta.get("labels") or {})
    return Pod(
        name=meta.get("name", ""),
        namespace=meta.get("namespace", ""),
        app=labels.get("app"),
        phase=status.get("phase"),
        created=_time(meta.get("creationTimestamp")),
        started=_time(status.get("startTime")),
        owner=_owner(meta, "ReplicaSet"),
        labels=labels,
        annotations=dict(meta.get("annotations") or {}),
        containers=sorted(containers, key=lambda c: c.name),
    )


def is_tooling_event(item: dict[str, Any]) -> bool:
    """True for events about the experiment tooling (Chaos Mesh): they must not
    reach RootTrace. Matches the API group of the object, the reporting component
    or source, and the tooling namespace."""
    obj = item.get("involvedObject") or item.get("regarding") or {}
    if str(obj.get("apiVersion", "")).startswith(_TOOLING_API_GROUP):
        return True
    if obj.get("namespace") == _TOOLING_NAMESPACE:
        return True
    if (item.get("metadata") or {}).get("namespace") == _TOOLING_NAMESPACE:
        return True
    components = (
        item.get("reportingComponent"),
        item.get("reportingController"),
        (item.get("source") or {}).get("component"),
    )
    return any(_TOOLING_COMPONENT in str(c or "").lower() for c in components)


def parse_event(item: dict[str, Any]) -> K8sEvent:
    obj = item.get("involvedObject") or {}
    series = item.get("series") or {}
    meta = item.get("metadata") or {}
    first = _time(item.get("firstTimestamp")) or _time(item.get("eventTime"))
    last = (
        _time(series.get("lastObservedTime"))
        or _time(item.get("lastTimestamp"))
        or _time(item.get("eventTime"))
        or first
        or _time(meta.get("creationTimestamp"))
    )
    count = int(item.get("count") or series.get("count") or 1)
    return K8sEvent(
        type=item.get("type"),
        reason=item.get("reason", ""),
        kind=obj.get("kind", ""),
        name=obj.get("name", ""),
        namespace=obj.get("namespace"),
        count=max(count, 1),
        first_at=first or last,
        last_at=last,
        message=" ".join(str(item.get("message", "")).split()),
        reporting_component=item.get("reportingComponent")
        or (item.get("source") or {}).get("component")
        or None,
    )


def filter_events(items: list[dict[str, Any]], since: datetime | None) -> EventList:
    """Drop tooling events (counted), parse the rest, keep those last seen at or
    after `since`, sorted by (last_at, reason, object)."""
    kept, dropped = [], 0
    for item in items:
        if is_tooling_event(item):
            dropped += 1
            continue
        ev = parse_event(item)
        if since is not None and ev.last_at is not None and ev.last_at < utc(since):
            continue
        kept.append(ev)
    epoch = datetime.min.replace(tzinfo=UTC)
    kept.sort(key=lambda e: (e.last_at or epoch, e.reason, e.kind, e.name, e.message))
    return EventList(events=kept, dropped=dropped)


def merge_events(events: list[K8sEvent]) -> list[K8sEvent]:
    """Deduplicate by (reason, kind, name): counts summed, first/last widened,
    message of the most recent."""
    merged: dict[tuple[str, str, str], K8sEvent] = {}
    for ev in events:
        key = (ev.reason, ev.kind, ev.name)
        prev = merged.get(key)
        if prev is None:
            merged[key] = ev
            continue
        firsts = [t for t in (prev.first_at, ev.first_at) if t]
        lasts = [t for t in (prev.last_at, ev.last_at) if t]
        newer = (
            ev if (ev.last_at or prev.last_at) >= (prev.last_at or ev.last_at) else prev
        )
        merged[key] = newer.model_copy(
            update={
                "count": prev.count + ev.count,
                "first_at": min(firsts) if firsts else None,
                "last_at": max(lasts) if lasts else None,
            }
        )
    return sorted(merged.values(), key=lambda e: (e.reason, e.kind, e.name))


def parse_deployment(item: dict[str, Any]) -> Deployment:
    meta, spec, status = (
        item["metadata"],
        item.get("spec") or {},
        item.get("status") or {},
    )
    template = spec.get("template") or {}
    return Deployment(
        name=meta.get("name", ""),
        namespace=meta.get("namespace", ""),
        replicas=int(spec.get("replicas") or 0),
        ready_replicas=int(status.get("readyReplicas") or 0),
        updated_replicas=int(status.get("updatedReplicas") or 0),
        available_replicas=int(status.get("availableReplicas") or 0),
        revision=_int((meta.get("annotations") or {}).get(REVISION_ANNOTATION)),
        generation=_int(meta.get("generation")),
        observed_generation=_int(status.get("observedGeneration")),
        containers=_containers(template.get("spec") or {}),
        template_annotations=dict(
            (template.get("metadata") or {}).get("annotations") or {}
        ),
        created=_time(meta.get("creationTimestamp")),
    )


def parse_replicaset(item: dict[str, Any]) -> ReplicaSet:
    meta, spec, status = (
        item["metadata"],
        item.get("spec") or {},
        item.get("status") or {},
    )
    template = spec.get("template") or {}
    annotations = meta.get("annotations") or {}
    tmpl_annotations = (template.get("metadata") or {}).get("annotations") or {}
    return ReplicaSet(
        name=meta.get("name", ""),
        namespace=meta.get("namespace", ""),
        owner=_owner(meta, "Deployment"),
        app=(meta.get("labels") or {}).get("app"),
        revision=_int(annotations.get(REVISION_ANNOTATION)),
        containers=_containers(template.get("spec") or {}),
        commit=tmpl_annotations.get(COMMIT_ANNOTATION)
        or annotations.get(COMMIT_ANNOTATION),
        created=_time(meta.get("creationTimestamp")),
        replicas=int(status.get("replicas") or 0),
        ready_replicas=int(status.get("readyReplicas") or 0),
    )


def parse_configmap(item: dict[str, Any]) -> ConfigMap:
    meta = item["metadata"]
    return ConfigMap(
        name=meta.get("name", ""),
        namespace=meta.get("namespace", ""),
        data={k: str(v) for k, v in (item.get("data") or {}).items()},
        resource_version=meta.get("resourceVersion"),
        created=_time(meta.get("creationTimestamp")),
    )


# ------------------------------------------------------------------ watch


@dataclass(frozen=True)
class WatchEvent:
    """One thing a watch reports.

    ADDED, MODIFIED, DELETED   `object` is the raw API object
    RELIST                     `items` is a full listing (first connection without a
                               resource version, or after 410 Gone): compare it with
                               what you knew, changes may have been missed
    BOOKMARK                   nothing changed; only `resource_version` moved on
    """

    type: Literal["ADDED", "MODIFIED", "DELETED", "RELIST", "BOOKMARK"]
    resource: str
    at: datetime  # when it was received (UTC)
    resource_version: str | None = None
    object: dict[str, Any] = field(default_factory=dict)
    items: list[dict[str, Any]] = field(default_factory=list)


class _Gone(Exception):
    """410: the resource version is too old, list again."""


def _hidden(resource: str, item: dict[str, Any]) -> bool:
    """Objects RootTrace never sees: tooling events, and the cluster's CA ConfigMap."""
    if resource == "events":
        return is_tooling_event(item)
    if resource == "configmaps":
        return (item.get("metadata") or {}).get("name") in IGNORED_CONFIGMAPS
    return False


# ------------------------------------------------------------------ client


class K8sClient:
    """GET-only reads of one namespace's pods, events, Deployments, ReplicaSets,
    ConfigMaps and pod logs."""

    def __init__(
        self,
        config: KubeConfig,
        timeout_s: float,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.default_namespace = config.namespace or "default"
        self.http = ReadOnlyHTTP(
            SOURCE,
            config.server,
            timeout_s,
            headers={"Authorization": f"Bearer {config.token}"},
            verify=config.ssl_context(),
            transport=transport,
        )

    @classmethod
    def from_kubeconfig(cls, path: Path, timeout_s: float, **kw: Any) -> K8sClient:
        return cls(KubeConfig.load(path), timeout_s, **kw)

    def _list(self, path: str) -> list[dict[str, Any]]:
        return self._list_versioned(path)[0]

    def _list_versioned(self, path: str) -> tuple[list[dict[str, Any]], str | None]:
        items: list[dict[str, Any]] = []
        params: dict[str, str | int] = {"limit": _PAGE}
        while True:
            _, body = self.http.get_json(path, params)
            items.extend(body.get("items") or [])
            meta = body.get("metadata") or {}
            cont = meta.get("continue")
            if not cont:
                return items, meta.get("resourceVersion")
            params = {"limit": _PAGE, "continue": cont}

    def _resource_path(self, resource: str, namespace: str | None) -> str:
        if resource not in WATCH_RESOURCES:
            raise ValueError(f"cannot watch {resource!r}")
        return (
            f"{WATCH_RESOURCES[resource]}/namespaces/{self._ns(namespace)}/{resource}"
        )

    def list_raw(
        self, resource: str, namespace: str | None = None
    ) -> tuple[list[dict[str, Any]], str | None]:
        """The raw objects of one resource and the list's resourceVersion, from which
        a watch continues without a gap."""
        items, version = self._list_versioned(self._resource_path(resource, namespace))
        return [i for i in items if not _hidden(resource, i)], version

    def watch(
        self,
        resource: str,
        namespace: str | None = None,
        resource_version: str | None = None,
        *,
        timeout_s: int = WATCH_TIMEOUT_S,
        stop: threading.Event | None = None,
        sleep: Callable[[float], object] | None = None,
    ) -> Iterator[WatchEvent]:
        """Watch one resource until `stop` is set. A streaming GET, nothing else.

        - Without a resource_version it lists first and yields RELIST.
        - The server closes the stream after `timeout_s`; we reconnect from the last
          resourceVersion seen (bookmarks keep it fresh).
        - 410 Gone (as an HTTP status or an ERROR event): list again, yield RELIST.
        - Network errors and 5xx: retry with backoff, 1 s doubling to 30 s.
        - 401 and 403 raise TelemetryUnavailable: waiting will not help, the caller
          has to load a new token.
        """
        path = self._resource_path(resource, namespace)
        stop = stop or threading.Event()
        pause = sleep or stop.wait
        version = resource_version
        backoff = _BACKOFF_MIN_S

        def now() -> datetime:
            return datetime.now(UTC)

        while not stop.is_set():
            try:
                if version is None:
                    items, version = self.list_raw(resource, namespace)
                    yield WatchEvent("RELIST", resource, now(), version, items=items)
                    continue
                started, received = time.monotonic(), 0
                for line in self._stream(path, version, timeout_s):
                    if stop.is_set():
                        return
                    kind, item = line.get("type"), line.get("object") or {}
                    if kind == "ERROR":
                        if item.get("code") == 410:
                            raise _Gone
                        raise TelemetryUnavailable(
                            SOURCE, f"watch error {item.get('code')} on {resource}"
                        )
                    received += 1
                    backoff = _BACKOFF_MIN_S
                    version = (item.get("metadata") or {}).get(
                        "resourceVersion"
                    ) or version
                    if kind == "BOOKMARK":
                        yield WatchEvent("BOOKMARK", resource, now(), version)
                    elif kind in ("ADDED", "MODIFIED", "DELETED") and not _hidden(
                        resource, item
                    ):
                        yield WatchEvent(kind, resource, now(), version, item)
                # A normal end. If the server hangs up at once, do not spin.
                quick = not received and time.monotonic() - started < 1.0
                if quick and not stop.is_set():
                    pause(backoff)
                    backoff = min(backoff * 2, _BACKOFF_MAX_S)
            except _Gone:
                logger.info("watch %s: resource version expired; listing again", path)
                version = None
            except TelemetryUnavailable as exc:
                if exc.status in (401, 403):
                    raise
                if exc.status == 410:
                    version = None
                    continue
                logger.warning(
                    "watch %s: %s; retry in %.0f s", path, exc.reason, backoff
                )
                pause(backoff)
                backoff = min(backoff * 2, _BACKOFF_MAX_S)

    def _stream(
        self, path: str, version: str, timeout_s: int
    ) -> Iterator[dict[str, Any]]:
        """One watch connection: each line of the response, parsed."""
        response = self.http.get(
            path,
            {
                "watch": 1,
                "allowWatchBookmarks": "true",
                "resourceVersion": version,
                "timeoutSeconds": timeout_s,
            },
            stream=True,
            read_timeout_s=timeout_s + _READ_MARGIN_S,
        )
        try:
            for line in response.iter_lines():
                if line.strip():
                    yield json.loads(line)
        except (httpx.HTTPError, ValueError) as exc:
            raise TelemetryUnavailable(
                SOURCE, f"{type(exc).__name__} watching {path}"
            ) from None
        finally:
            response.close()

    def _ns(self, namespace: str | None) -> str:
        return namespace or self.default_namespace

    def pods(self, namespace: str | None = None) -> list[Pod]:
        items = self._list(f"/api/v1/namespaces/{self._ns(namespace)}/pods")
        return sorted((parse_pod(i) for i in items), key=lambda p: p.name)

    def events(
        self, namespace: str | None = None, since: datetime | None = None
    ) -> EventList:
        items = self._list(f"/api/v1/namespaces/{self._ns(namespace)}/events")
        return filter_events(items, since)

    def deployments(self, namespace: str | None = None) -> list[Deployment]:
        items = self._list(
            f"/apis/apps/v1/namespaces/{self._ns(namespace)}/deployments"
        )
        return sorted((parse_deployment(i) for i in items), key=lambda d: d.name)

    def replicasets(self, namespace: str | None = None) -> list[ReplicaSet]:
        items = self._list(
            f"/apis/apps/v1/namespaces/{self._ns(namespace)}/replicasets"
        )
        return sorted(
            (parse_replicaset(i) for i in items),
            key=lambda r: (r.owner or "", r.revision or 0, r.name),
        )

    def configmaps(self, namespace: str | None = None) -> list[ConfigMap]:
        items = self._list(f"/api/v1/namespaces/{self._ns(namespace)}/configmaps")
        cms = (parse_configmap(i) for i in items)
        return sorted(
            (c for c in cms if c.name not in IGNORED_CONFIGMAPS), key=lambda c: c.name
        )

    def pod_logs(
        self,
        pod: str,
        namespace: str | None = None,
        container: str | None = None,
        previous: bool = True,
        tail: int = 200,
    ) -> PodLogs:
        """The last `tail` lines of a container's log; `previous=True` reads the
        container that crashed (lost from Loki if it died before the Collector read it).
        A pod that never restarted has no previous log: available=False."""
        params: dict[str, str | int] = {
            "tailLines": tail,
            "previous": str(previous).lower(),
        }
        if container:
            params["container"] = container
        path = f"/api/v1/namespaces/{self._ns(namespace)}/pods/{pod}/log"
        response = self.http.get(path, params, ok_statuses=(200, 400, 404))
        if response.status_code != 200:
            reason = (
                "not found" if response.status_code == 404 else "no such container log"
            )
            try:
                reason = str(response.json().get("message", reason))[:200]
            except ValueError:
                pass
            return PodLogs(
                pod=pod,
                container=container,
                previous=previous,
                available=False,
                reason=reason,
            )
        return PodLogs(
            pod=pod,
            container=container,
            previous=previous,
            available=True,
            lines=response.text.splitlines(),
        )

    def health(self) -> Health:
        try:
            self.http.get("/readyz", ok_statuses=(200,))
        except TelemetryUnavailable:
            return "unreachable"
        return "available"

    def close(self) -> None:
        self.http.close()
