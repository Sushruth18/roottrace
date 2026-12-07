"""TESTS ONLY: approve an action without the API, using MS's own hash and token code.

No module outside executor/tests may import this (test_boundaries.py enforces it).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import SecretStr

from app.actions.hashing import compute_action_hash
from app.actions.tokens import issue_approval_token

KEY = "k" * 32
APPROVER_ID = "0000a5ba-0000-4000-8000-000000000001"


def sign(
    action: dict[str, Any],
    key: str = KEY,
    *,
    action_id: str | None = None,
    user_id: str = APPROVER_ID,
    now: datetime | None = None,
    ttl_s: int = 300,
) -> str:
    token, _, _ = issue_approval_token(
        action_id=action_id or action["id"],
        action_hash=compute_action_hash(action),
        user_id=user_id,
        hmac_key=SecretStr(key),
        ttl_seconds=ttl_s,
        now=now,
    )
    return token
