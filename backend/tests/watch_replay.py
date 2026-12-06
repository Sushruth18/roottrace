"""Helpers for the change watcher tests: the recorded watch streams in
fixtures/watch/ (live cluster, read-only) and synthetic changes made from them."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.telemetry.k8s import WatchEvent

WATCH = Path(__file__).resolve().parent / "fixtures" / "watch"
T0 = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def stream(resource: str) -> list[dict[str, Any]]:
    """The recorded watch lines: {"type": ..., "object": ...}."""
    text = (WATCH / f"{resource}.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def objects(resource: str) -> list[dict[str, Any]]:
    return [line["object"] for line in stream(resource) if line["type"] == "ADDED"]


def named(resource: str, name: str) -> dict[str, Any]:
    return copy.deepcopy(
        next(o for o in objects(resource) if o["metadata"]["name"] == name)
    )


def deployment(
    base: dict[str, Any],
    *,
    image: str | None = None,
    commit: str | None = None,
    restarted_at: str | None = None,
    replicas: int | None = None,
    revision: int | None = None,
    bump: bool = True,
) -> dict[str, Any]:
    """`base` changed the way the API server would show it."""
    item = copy.deepcopy(base)
    template = item["spec"]["template"]
    annotations = template["metadata"].setdefault("annotations", {})
    if image:
        template["spec"]["containers"][0]["image"] = image
    if commit:
        annotations["roottrace.io/commit"] = commit
    if restarted_at:
        annotations["kubectl.kubernetes.io/restartedAt"] = restarted_at
    if replicas is not None:
        item["spec"]["replicas"] = replicas
    if revision is not None:
        item["metadata"]["annotations"]["deployment.kubernetes.io/revision"] = str(
            revision
        )
    if bump:
        item["metadata"]["generation"] += 1
    return item


def revision_of(item: dict[str, Any]) -> int:
    return int(item["metadata"]["annotations"]["deployment.kubernetes.io/revision"])


def replicaset(
    of: dict[str, Any],
    name: str,
    revision: int,
    created: str = "2026-12-04T10:00:01Z",
    history: str | None = None,
) -> dict[str, Any]:
    """The ReplicaSet the controller keeps for this Deployment template. `history`:
    the revisions it had before, set by the controller when a rollback reuses it."""
    template = copy.deepcopy(of["spec"]["template"])
    template["metadata"]["labels"]["pod-template-hash"] = name.rsplit("-", 1)[-1]
    annotations = {"deployment.kubernetes.io/revision": str(revision)}
    if history is not None:
        annotations["deployment.kubernetes.io/revision-history"] = history
    return {
        "metadata": {
            "name": name,
            "namespace": "shop",
            "creationTimestamp": created,
            "annotations": annotations,
            "ownerReferences": [{"kind": "Deployment", "name": of["metadata"]["name"]}],
        },
        "spec": {"template": template},
    }


def k8s_time(seconds: float) -> str:
    """at(seconds) as the API server writes it."""
    return at(seconds).strftime("%Y-%m-%dT%H:%M:%SZ")


def configmap(base: dict[str, Any], **data: str) -> dict[str, Any]:
    item = copy.deepcopy(base)
    item["data"].update(data)
    item["metadata"]["resourceVersion"] = str(
        int(item["metadata"]["resourceVersion"]) + 1
    )
    return item


def event(
    resource: str,
    item: dict[str, Any],
    seconds: float,
    kind: str = "MODIFIED",
) -> WatchEvent:
    return WatchEvent(kind, resource, at(seconds), object=item)
