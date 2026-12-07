"""TESTS ONLY: sign an approval the way docs/executor.md tells the API to.

Written from the spec, not from executor.approval, so the two check each other. No
module outside executor/tests may import this (test_boundaries.py enforces it).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from typing import Any

KEY = "k" * 32


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def hash_action(action: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(action)).hexdigest()


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def sign_payload(payload: bytes, key: str = KEY) -> str:
    mac = hmac.new(key.encode("utf-8"), payload, hashlib.sha256).digest()
    return f"{b64url(payload)}.{b64url(mac)}"


def sign(
    action: dict[str, Any],
    key: str = KEY,
    *,
    approver: str = "asha",
    now: datetime | None = None,
    ttl_s: float = 300,
) -> str:
    now = now or datetime.now(UTC)
    body = {
        "action_hash": hash_action(action),
        "approver": approver,
        "approved_at": now.isoformat(),
        "expires_at": (now + timedelta(seconds=ttl_s)).isoformat(),
    }
    return sign_payload(canonical(body), key)
