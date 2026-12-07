"""Canonical action hashing bound to immutable action execution fields."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.db.models import Action


def _extract_field(action: Action | Mapping[str, Any], name: str) -> Any:
    if isinstance(action, Mapping):
        return action.get(name)
    return getattr(action, name)


def canonical_action_payload(action: Action | Mapping[str, Any]) -> dict[str, Any]:
    """Build the deterministic payload dict covered by ``actions.action_hash``.

    Excludes mutable lifecycle and approval fields (status, action_hash, result,
    verification, timestamps, approvals).
    """
    raw_id = _extract_field(action, "id")
    raw_params = _extract_field(action, "params")
    if raw_params is None:
        params: dict[str, Any] = {}
    elif isinstance(raw_params, Mapping):
        params = dict(raw_params)
    else:
        raise TypeError("action.params must be a mapping or None")

    dry_run_diff = _extract_field(action, "dry_run_diff")
    if dry_run_diff is not None and not isinstance(dry_run_diff, Mapping):
        raise TypeError("action.dry_run_diff must be a mapping or None")

    return {
        "id": str(raw_id),
        "incident_id": _extract_field(action, "incident_id"),
        "action_id": _extract_field(action, "action_id"),
        "target": _extract_field(action, "target"),
        "params": params,
        "dry_run_diff": dict(dry_run_diff) if dry_run_diff is not None else None,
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
