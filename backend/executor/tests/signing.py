"""TESTS ONLY: approve an action without the API, using MS's own hash and token code.

No module outside executor/tests may import this (test_boundaries.py enforces it).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from pydantic import SecretStr

from app.actions.hashing import compute_action_hash
from app.actions.tokens import issue_approval_token

KEY = "k" * 32
APPROVER_ID = "0000a5ba-0000-4000-8000-000000000001"
APPROVER = "Test Approver"  # the approver claim: display name, else username


def _hash(action: dict[str, Any]) -> str:
    """MS's hash. An action MS will not hash (a delete, a non-ShopLite target) gets a
    stand-in, so a test can show the executor refuses it even with a signed token."""
    try:
        return compute_action_hash(action)
    except (TypeError, ValueError):
        body = json.dumps(action, sort_keys=True, default=str).encode()
        return hashlib.sha256(body).hexdigest()


def sign(
    action: dict[str, Any],
    key: str = KEY,
    *,
    action_id: str | None = None,
    user_id: str = APPROVER_ID,
    approver: str = APPROVER,
    now: datetime | None = None,
    ttl_s: int = 300,
) -> str:
    token, _, _ = issue_approval_token(
        action_id=action_id or action["id"],
        action_hash=_hash(action),
        user_id=user_id,
        approver=approver,
        hmac_key=SecretStr(key),
        ttl_seconds=ttl_s,
        now=now,
    )
    return token
