"""What a rollback is, with no I/O: which revision is previous, the patch that restores
it (the way `kubectl rollout undo` builds it), and the diff a person approves.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from app.config import REPO_ROOT
from app.telemetry.k8s import COMMIT_ANNOTATION, REVISION_ANNOTATION
from executor.models import Refused

ACTION_ANNOTATION = "roottrace.io/action-id"
HASH_LABEL = "pod-template-hash"
SHOP_MANIFESTS = REPO_ROOT / "deploy" / "shop"
SHOPLITE_IMAGE = "shoplite:"
# Deployment annotations that `kubectl rollout undo` keeps from the live Deployment
# instead of copying from the old ReplicaSet.
_KEPT_ANNOTATIONS = (
    "kubectl.kubernetes.io/last-applied-configuration",
    REVISION_ANNOTATION,
    "deployment.kubernetes.io/revision-history",
    "deployment.kubernetes.io/desired-replicas",
    "deployment.kubernetes.io/max-replicas",
    "deprecated.deployment.rollback.to",
)
_SECRET_NAME = re.compile(
    r"PASSWORD|PASSWD|SECRET|TOKEN|KEY|CREDENTIAL|DSN|DATABASE_URL", re.IGNORECASE
)
_URL_PASSWORD = re.compile(r"(://[^/\s:@]*:)[^/\s@]+@")


def shop_services(manifests: Path = SHOP_MANIFESTS) -> frozenset[str]:
    """The Deployments in deploy/shop that run a ShopLite image (so not postgres)."""
    kustomization = yaml.safe_load((manifests / "kustomization.yaml").read_text())
    names = set()
    for resource in kustomization["resources"]:
        for doc in yaml.safe_load_all((manifests / resource).read_text()):
            if not doc or doc.get("kind") != "Deployment":
                continue
            containers = doc["spec"]["template"]["spec"]["containers"]
            if all(c["image"].startswith(SHOPLITE_IMAGE) for c in containers):
                names.add(doc["metadata"]["name"])
    return frozenset(names)


def revision_of(item: dict[str, Any]) -> int | None:
    value = (item.get("metadata") or {}).get("annotations", {}).get(REVISION_ANNOTATION)
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def rollout_state(deployment: Mapping[str, Any], generation: int) -> str | None:
    """succeeded, failed, or None while still rolling out."""
    status = deployment.get("status") or {}
    if status.get("observedGeneration", 0) < generation:
        return None
    for condition in status.get("conditions") or []:
        if (
            condition.get("type") == "Progressing"
            and condition.get("reason") == "ProgressDeadlineExceeded"
        ):
            return "failed"
    wanted = (deployment.get("spec") or {}).get("replicas", 1)
    counts = ("replicas", "updatedReplicas", "availableReplicas")
    if all(status.get(k, 0) == wanted for k in counts):
        return "succeeded"
    return None


def template_annotations(item: dict[str, Any]) -> dict[str, str]:
    meta = item["spec"]["template"].get("metadata") or {}
    return dict(meta.get("annotations") or {})


def images_of(template: dict[str, Any]) -> dict[str, str]:
    return {c["name"]: c["image"] for c in template["spec"]["containers"]}


def clean_template(template: dict[str, Any]) -> dict[str, Any]:
    """A pod template without what a ReplicaSet adds, so the two can be compared and
    an old one can be patched back."""
    template = copy.deepcopy(template)
    meta = template.setdefault("metadata", {})
    meta.pop("creationTimestamp", None)
    (meta.get("labels") or {}).pop(HASH_LABEL, None)
    for key in ("labels", "annotations"):
        if not meta.get(key):
            meta.pop(key, None)
    return template


def owned_replicasets(
    deployment: dict[str, Any], replicasets: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The ReplicaSets this very Deployment object controls (matched by owner uid)."""
    uid = deployment["metadata"]["uid"]
    return [
        rs
        for rs in replicasets
        if any(
            ref.get("kind") == "Deployment"
            and ref.get("uid") == uid
            and ref.get("controller")
            for ref in rs["metadata"].get("ownerReferences") or []
        )
    ]


@dataclass(frozen=True)
class Plan:
    from_revision: int
    to_revision: int
    from_images: dict[str, str]
    to_images: dict[str, str]
    target: dict[str, Any]  # the previous ReplicaSet
    generation: int
    replicas: int


def plan_rollback(
    deployment: dict[str, Any], replicasets: list[dict[str, Any]]
) -> Plan:
    spec, meta = deployment["spec"], deployment["metadata"]
    if spec.get("paused"):
        raise Refused("paused", "the Deployment is paused")
    limit = spec.get("revisionHistoryLimit")
    if limit is not None and limit < 1:
        raise Refused(
            "history_limit_too_low",
            f"revisionHistoryLimit is {limit}: old revisions are not kept",
        )
    replicas = spec.get("replicas", 1)
    if replicas < 1:
        raise Refused(
            "scale_to_zero", "the Deployment would be left with 0 replicas: refused"
        )
    current = revision_of(deployment)
    status = deployment.get("status") or {}
    if current is None or status.get("observedGeneration", 0) < meta["generation"]:
        raise Refused(
            "not_settled", "the Deployment controller has not caught up: try again"
        )
    owned = {
        revision: rs
        for rs in owned_replicasets(deployment, replicasets)
        if (revision := revision_of(rs)) is not None
    }
    live = owned.get(current)
    if live is None or clean_template(live["spec"]["template"]) != clean_template(
        spec["template"]
    ):
        raise Refused(
            "not_settled", "the current ReplicaSet does not match the Deployment"
        )
    earlier = [revision for revision in owned if revision < current]
    if not earlier:
        raise Refused(
            "no_previous_revision", f"there is no revision before revision {current}"
        )
    target = owned[max(earlier)]
    previous = target["spec"]["template"]
    if clean_template(previous) == clean_template(spec["template"]):
        raise Refused(
            "same_template", "the previous revision has the same pod template"
        )
    return Plan(
        from_revision=current,
        to_revision=max(earlier),
        from_images=images_of(spec["template"]),
        to_images=images_of(previous),
        target=target,
        generation=meta["generation"],
        replicas=replicas,
    )


def change_note(revision: int, action_id: str) -> str:
    """What the change watcher will record as the commit of the rollback."""
    return f"rollback to revision {revision} by RootTrace action {action_id}"


def build_patch(
    deployment: dict[str, Any], plan: Plan, action_id: str
) -> list[dict[str, Any]]:
    """The JSON patch of `kubectl rollout undo` (replace the pod template and the
    annotations), plus two annotations naming this action, behind a test that the
    spec has not changed since it was read."""
    template = clean_template(plan.target["spec"]["template"])
    meta = template.setdefault("metadata", {})
    meta["annotations"] = {
        **(meta.get("annotations") or {}),
        ACTION_ANNOTATION: action_id,
        COMMIT_ANNOTATION: change_note(plan.to_revision, action_id),
    }
    live = deployment["metadata"].get("annotations") or {}
    annotations = {k: live[k] for k in _KEPT_ANNOTATIONS if k in live}
    annotations.update(
        {
            k: v
            for k, v in (plan.target["metadata"].get("annotations") or {}).items()
            if k not in _KEPT_ANNOTATIONS
        }
    )
    return [
        {"op": "test", "path": "/metadata/generation", "value": plan.generation},
        {"op": "replace", "path": "/spec/template", "value": template},
        {"op": "replace", "path": "/metadata/annotations", "value": annotations},
    ]


# ------------------------------------------------------------------ diff


def _redact(name: str, value: str) -> str:
    if _SECRET_NAME.search(name):
        return "<redacted>"
    return _URL_PASSWORD.sub(r"\1<redacted>@", value)


def _env(container: dict[str, Any]) -> dict[str, str]:
    """name -> what a person should see. References are shown, never resolved."""
    result = {}
    for item in container.get("env") or []:
        name = item["name"]
        if "valueFrom" in item:
            result[name] = "from " + json.dumps(item["valueFrom"], sort_keys=True)
        else:
            result[name] = _redact(name, str(item.get("value", "")))
    for source in container.get("envFrom") or []:
        result["envFrom " + json.dumps(source, sort_keys=True)] = "present"
    return result


def _flatten(value: Any, path: str = "") -> dict[str, str]:
    """Leaves of a template by path; lists of named things are keyed by name."""
    if isinstance(value, dict) and value:
        out: dict[str, str] = {}
        for key, item in value.items():
            out.update(_flatten(item, f"{path}.{key}" if path else key))
        return out
    if isinstance(value, list) and value:
        out = {}
        for index, item in enumerate(value):
            key = item.get("name", index) if isinstance(item, dict) else index
            out.update(_flatten(item, f"{path}[{key}]"))
        return out
    return {path: json.dumps(value, sort_keys=True)}


def _rest(template: dict[str, Any]) -> dict[str, str]:
    """Everything in a template that images, env and annotations do not cover."""
    template = clean_template(template)
    template["metadata"].pop("annotations", None)
    for kind in ("containers", "initContainers"):
        for container in template["spec"].get(kind) or []:
            for key in ("env", "envFrom"):
                container.pop(key, None)
            if kind == "containers":
                container.pop("image", None)
    return _flatten(template)


def _pairs(old: dict[str, str], new: dict[str, str]) -> list[dict[str, Any]]:
    return [
        {"name": key, "from": old.get(key), "to": new.get(key)}
        for key in sorted(old.keys() | new.keys())
        if old.get(key) != new.get(key)
    ]


def _lines(label: str, old: str | None, new: str | None) -> list[str]:
    lines = [] if old is None else [f"- {label}: {old}"]
    return lines if new is None else [*lines, f"+ {label}: {new}"]


def diff_templates(
    old: dict[str, Any], new: dict[str, Any], replicas: tuple[int, int]
) -> dict[str, Any]:
    """The fields of DryRunResult that describe the change."""
    old_images, new_images = images_of(old), images_of(new)
    images = {
        name: {"from": old_images.get(name), "to": new_images.get(name)}
        for name in sorted(old_images.keys() | new_images.keys())
    }
    old_env = {c["name"]: _env(c) for c in old["spec"]["containers"]}
    new_env = {c["name"]: _env(c) for c in new["spec"]["containers"]}
    env = [
        {"container": container, **change}
        for container in sorted(old_env.keys() | new_env.keys())
        for change in _pairs(old_env.get(container, {}), new_env.get(container, {}))
    ]
    old_notes = (old.get("metadata") or {}).get("annotations") or {}
    new_notes = (new.get("metadata") or {}).get("annotations") or {}
    annotations = _pairs(old_notes, new_notes)
    other = _pairs(_rest(old), _rest(new))

    lines: list[str] = []
    for name, image in images.items():
        if image["from"] != image["to"]:
            lines += _lines(f"image ({name})", image["from"], image["to"])
    for item in env:
        label = f"env ({item['container']}) {item['name']}"
        lines += _lines(label, item["from"], item["to"])
    for item in annotations:
        lines += _lines(f"annotation {item['name']}", item["from"], item["to"])
    for item in other:
        lines += _lines(item["name"], item["from"], item["to"])
    suffix = " (unchanged)" if replicas[0] == replicas[1] else f" -> {replicas[1]}"
    lines.append(f"  replicas: {replicas[0]}{suffix}")

    warnings = []
    image_changed = any(i["from"] != i["to"] for i in images.values())
    if not image_changed and not env and not other:
        warnings.append(
            "Only annotations differ: the containers would run the same thing. "
            "ConfigMap values are not rolled back."
        )
    elif not image_changed:
        warnings.append("The images do not change.")
    return {
        "images": images,
        "env": env,
        "template_annotations": annotations,
        "replicas": {"from": replicas[0], "to": replicas[1]},
        "other_changes": other,
        "changes": lines,
        "warnings": warnings,
    }
