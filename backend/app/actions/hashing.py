"""Canonical action hashing aligned with the Kubernetes executor ActionSpec."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from app.actions.catalog import (
    CONFIGMAP_ALLOWED_TARGETS,
    DEPLOYMENT_ALLOWED_TARGETS,
    resolve_configmap_name,
)
from app.actions.configmap import (
    ConfigMapResolutionError,
    validate_configmap_key_change,
)

if TYPE_CHECKING:
    from app.db.models import Action

EXECUTOR_NAMESPACE = "shop"
EXECUTOR_KIND = "Deployment"
EXECUTOR_ROLLBACK_TYPE = "rollback"
EXECUTOR_CONFIGMAP_KIND = "ConfigMap"
EXECUTOR_CONFIGMAP_TYPE = "revert_configmap"

_ACTION_INSTANCE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_EXPECTED_KEYS = frozenset({"from_revision", "from_images", "to_revision", "to_images"})
_CONFIGMAP_EXPECTED_KEYS = frozenset(
    {
        "service",
        "configmap",
        "namespace",
        "change_event_id",
        "configmap_uid",
        "configmap_resource_version",
        "changes",
        "deployment",
        "deployment_uid",
        "deployment_generation",
        "deployment_revision",
        "restart_required",
    }
)
_CONFIGMAP_CHANGE_KEYS = frozenset({"key", "from_value", "to_value"})


class MissingExpectedStateError(ValueError):
    """Raised when dry_run_diff.expected is missing or invalid for hashing."""


def _extract_field(action: Action | Mapping[str, Any], name: str) -> Any:
    if isinstance(action, Mapping):
        return action.get(name)
    return getattr(action, name)


def _require_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise MissingExpectedStateError(f"expected.{field} must be an integer")
    return value


def _require_image_map(value: Any, field: str) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise MissingExpectedStateError(f"expected.{field} must be an object")
    out: dict[str, str] = {}
    for k, v in value.items():
        if not isinstance(k, str) or not isinstance(v, str):
            raise MissingExpectedStateError(
                f"expected.{field} must map string container names to string images"
            )
        out[k] = v
    return out


def _validate_expected(dry_run_diff: Any) -> dict[str, Any]:
    if not isinstance(dry_run_diff, Mapping) or "expected" not in dry_run_diff:
        raise MissingExpectedStateError(
            "dry_run_diff must contain an 'expected' block before approval"
        )
    expected = dry_run_diff["expected"]
    if not isinstance(expected, Mapping):
        raise MissingExpectedStateError("dry_run_diff.expected must be a JSON object")
    if set(expected.keys()) != _EXPECTED_KEYS:
        raise MissingExpectedStateError(
            "dry_run_diff.expected must contain exact keys: "
            "from_revision, from_images, to_revision, to_images"
        )
    return {
        "from_revision": _require_int(expected["from_revision"], "from_revision"),
        "from_images": _require_image_map(expected["from_images"], "from_images"),
        "to_revision": _require_int(expected["to_revision"], "to_revision"),
        "to_images": _require_image_map(expected["to_images"], "to_images"),
    }


def _require_non_empty_str(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise MissingExpectedStateError(
            f"expected.{field} must be a non-empty string"
        )
    return value


def _require_positive_int(value: Any, field: str) -> int:
    val = _require_int(value, field)
    if val < 1:
        raise MissingExpectedStateError(f"expected.{field} must be >= 1")
    return val


def _validate_configmap_expected(
    dry_run_diff: Any, *, target: str, configmap_name: str
) -> dict[str, Any]:
    if not isinstance(dry_run_diff, Mapping) or "expected" not in dry_run_diff:
        raise MissingExpectedStateError(
            "dry_run_diff must contain an 'expected' block before approval"
        )
    expected = dry_run_diff["expected"]
    if not isinstance(expected, Mapping):
        raise MissingExpectedStateError("dry_run_diff.expected must be a JSON object")
    if set(expected.keys()) != _CONFIGMAP_EXPECTED_KEYS:
        raise MissingExpectedStateError(
            "dry_run_diff.expected does not match required revert_configmap schema"
        )

    service = _require_non_empty_str(expected["service"], "service")
    if service != target:
        raise MissingExpectedStateError(
            f"expected.service {service!r} does not match target {target!r}"
        )
    cm = _require_non_empty_str(expected["configmap"], "configmap")
    if cm != configmap_name:
        raise MissingExpectedStateError(
            f"expected.configmap {cm!r} does not match {configmap_name!r}"
        )
    namespace = _require_non_empty_str(expected["namespace"], "namespace")
    if namespace != EXECUTOR_NAMESPACE:
        raise MissingExpectedStateError(
            f"expected.namespace must be {EXECUTOR_NAMESPACE!r}"
        )
    raw_event_id = _require_non_empty_str(
        expected["change_event_id"], "change_event_id"
    )
    try:
        change_event_id = str(uuid.UUID(raw_event_id))
    except ValueError as err:
        raise MissingExpectedStateError(
            "expected.change_event_id must be a valid UUID"
        ) from err

    cm_uid = _require_non_empty_str(expected["configmap_uid"], "configmap_uid")
    cm_rv = _require_non_empty_str(
        expected["configmap_resource_version"], "configmap_resource_version"
    )

    raw_changes = expected["changes"]
    if not isinstance(raw_changes, list) or not raw_changes:
        raise MissingExpectedStateError(
            "expected.changes must be a non-empty list of key changes"
        )
    seen_keys: set[str] = set()
    normalized_changes: list[dict[str, str]] = []
    for entry in raw_changes:
        if not isinstance(entry, Mapping) or set(entry.keys()) != _CONFIGMAP_CHANGE_KEYS:
            raise MissingExpectedStateError(
                "each expected.changes item must contain exact keys: key, from_value, to_value"
            )
        key = entry["key"]
        from_value = entry["from_value"]
        to_value = entry["to_value"]
        try:
            validate_configmap_key_change(
                key, to_value, from_value, configmap_name=configmap_name
            )
        except ConfigMapResolutionError as err:
            raise MissingExpectedStateError(err.message) from err
        if key in seen_keys:
            raise MissingExpectedStateError(
                f"duplicate key {key!r} in expected.changes"
            )
        seen_keys.add(key)
        normalized_changes.append(
            {"key": key, "from_value": from_value, "to_value": to_value}
        )
    normalized_changes.sort(key=lambda item: item["key"])

    deployment = _require_non_empty_str(expected["deployment"], "deployment")
    if deployment != target:
        raise MissingExpectedStateError(
            f"expected.deployment {deployment!r} does not match target {target!r}"
        )
    deployment_uid = _require_non_empty_str(
        expected["deployment_uid"], "deployment_uid"
    )
    deployment_generation = _require_positive_int(
        expected["deployment_generation"], "deployment_generation"
    )
    deployment_revision = _require_positive_int(
        expected["deployment_revision"], "deployment_revision"
    )
    restart_required = expected["restart_required"]
    if not isinstance(restart_required, bool) or restart_required is not True:
        raise MissingExpectedStateError(
            "expected.restart_required must be boolean true"
        )

    return {
        "service": service,
        "configmap": cm,
        "namespace": namespace,
        "change_event_id": change_event_id,
        "configmap_uid": cm_uid,
        "configmap_resource_version": cm_rv,
        "changes": normalized_changes,
        "deployment": deployment,
        "deployment_uid": deployment_uid,
        "deployment_generation": deployment_generation,
        "deployment_revision": deployment_revision,
        "restart_required": True,
    }


def _extract_params(action: Action | Mapping[str, Any], action_type: str) -> dict[str, Any]:
    raw_params = _extract_field(action, "params")
    if raw_params is None:
        params: dict[str, Any] = {}
    elif isinstance(raw_params, Mapping):
        params = dict(raw_params)
    else:
        raise ValueError("action.params must be a mapping or None")
    if params:
        raise ValueError(f"{action_type} requires empty params {{}}")
    return params


def _extract_instance_id(action: Action | Mapping[str, Any]) -> str:
    raw_id = _extract_field(action, "id")
    if isinstance(raw_id, uuid.UUID):
        return str(raw_id)
    if isinstance(raw_id, str) and _ACTION_INSTANCE_ID_RE.fullmatch(raw_id):
        return raw_id
    raise ValueError("action.id must be a valid action instance identifier")


def canonical_action_payload(action: Action | Mapping[str, Any]) -> dict[str, Any]:
    """Build the executor ActionSpec payload covered by ``action_hash``.

    Supports ``rollback_deployment`` and ``revert_configmap`` with empty ``params``
    and explicit action-specific expected state validation. The execution namespace
    is always fixed to ``"shop"``.
    """
    action_type = _extract_field(action, "action_id")
    target = _extract_field(action, "target")

    if action_type == "rollback_deployment":
        if not isinstance(target, str) or target not in DEPLOYMENT_ALLOWED_TARGETS:
            raise ValueError(
                f"target {target!r} is not a permitted ShopLite deployment target"
            )
        params = _extract_params(action, action_type)
        instance_id = _extract_instance_id(action)
        expected = _validate_expected(_extract_field(action, "dry_run_diff"))
        return {
            "action_id": instance_id,
            "type": EXECUTOR_ROLLBACK_TYPE,
            "namespace": EXECUTOR_NAMESPACE,
            "kind": EXECUTOR_KIND,
            "name": target,
            "params": params,
            "expected": expected,
        }

    if action_type == "revert_configmap":
        if not isinstance(target, str) or target not in CONFIGMAP_ALLOWED_TARGETS:
            raise ValueError(
                f"target {target!r} is not a permitted ShopLite ConfigMap target"
            )
        configmap_name = resolve_configmap_name(target)
        if configmap_name is None:
            raise ValueError(
                f"target {target!r} has no allowed ShopLite ConfigMap mapping"
            )
        params = _extract_params(action, action_type)
        instance_id = _extract_instance_id(action)
        expected = _validate_configmap_expected(
            _extract_field(action, "dry_run_diff"),
            target=target,
            configmap_name=configmap_name,
        )
        return {
            "action_id": instance_id,
            "type": EXECUTOR_CONFIGMAP_TYPE,
            "namespace": EXECUTOR_NAMESPACE,
            "kind": EXECUTOR_CONFIGMAP_KIND,
            "name": configmap_name,
            "target": target,
            "params": params,
            "expected": expected,
        }

    raise ValueError(
        f"action {action_type!r} is not supported for executor canonical hashing"
    )


def canonical_action_json(action: Action | Mapping[str, Any]) -> str:
    """Serialize ``canonical_action_payload`` to deterministic compact UTF-8 JSON."""
    payload = canonical_action_payload(action)
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def compute_action_hash(action: Action | Mapping[str, Any]) -> str:
    """Return the 64-character lowercase SHA-256 hex digest for ``action``."""
    canonical = canonical_action_json(action)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
