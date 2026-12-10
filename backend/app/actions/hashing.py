"""Canonical action hashing aligned with the Kubernetes executor ActionSpec."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from app.actions.catalog import DEPLOYMENT_ALLOWED_TARGETS

if TYPE_CHECKING:
    from app.db.models import Action

EXECUTOR_NAMESPACE = "shop"
EXECUTOR_KIND = "Deployment"
EXECUTOR_ROLLBACK_TYPE = "rollback"

_ACTION_INSTANCE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_EXPECTED_KEYS = frozenset({"from_revision", "from_images", "to_revision", "to_images"})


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


def canonical_action_payload(action: Action | Mapping[str, Any]) -> dict[str, Any]:
    """Build the 7-field executor ActionSpec payload covered by ``action_hash``.

    Only ``rollback_deployment`` with empty ``params`` and a ShopLite deployment
    target is supported for executor-compatible hashing. The execution namespace
    is always fixed to ``"shop"``.
    """
    action_type = _extract_field(action, "action_id")
    if action_type != "rollback_deployment":
        raise ValueError(
            f"action {action_type!r} is not supported for executor canonical hashing"
        )

    target = _extract_field(action, "target")
    if not isinstance(target, str) or target not in DEPLOYMENT_ALLOWED_TARGETS:
        raise ValueError(
            f"target {target!r} is not a permitted ShopLite deployment target"
        )

    raw_params = _extract_field(action, "params")
    if raw_params is None:
        params: dict[str, Any] = {}
    elif isinstance(raw_params, Mapping):
        params = dict(raw_params)
    else:
        raise ValueError("action.params must be a mapping or None")
    if params:
        raise ValueError("rollback_deployment requires empty params {}")

    raw_id = _extract_field(action, "id")
    if isinstance(raw_id, uuid.UUID):
        instance_id = str(raw_id)
    elif isinstance(raw_id, str) and _ACTION_INSTANCE_ID_RE.fullmatch(raw_id):
        instance_id = raw_id
    else:
        raise ValueError("action.id must be a valid action instance identifier")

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
