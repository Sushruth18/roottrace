"""The action hash and the check of an approval token. Verify only: the executor never
signs. The format is specified in docs/executor.md; the API signs the same way.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import SecretStr

from executor.models import ActionSpec, Refused

KEY_VARIABLE = "RT_APPROVAL_HMAC_KEY"
MIN_KEY_BYTES = 32
_MAX_TOKEN_CHARS = 4096


@dataclass(frozen=True)
class Approval:
    action_hash: str
    approver: str
    approved_at: datetime
    expires_at: datetime


def canonical_json(value: Any) -> bytes:
    """Sorted keys, no spaces, UTF-8 (non-ASCII is not escaped), no NaN."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def action_hash(action: ActionSpec) -> str:
    """sha256 hex of the canonical JSON of the seven fields of the action."""
    if action.expected is None:
        raise Refused("malformed_action", "the action has no expected block")
    try:
        body = canonical_json(action.model_dump())
    except (TypeError, ValueError):
        raise Refused("malformed_action", "the action is not plain JSON") from None
    return hashlib.sha256(body).hexdigest()


def load_key(secret: SecretStr | None) -> bytes:
    """The HMAC key: the UTF-8 bytes of the setting, as written."""
    value = b"" if secret is None else secret.get_secret_value().encode("utf-8")
    if len(value) < MIN_KEY_BYTES:
        raise Refused(
            "key_missing",
            f"{KEY_VARIABLE} is not set or shorter than {MIN_KEY_BYTES} bytes",
        )
    return value


def _b64url(part: str) -> bytes:
    try:
        raw = part.encode("ascii")
        return base64.b64decode(
            raw + b"=" * (-len(raw) % 4), altchars=b"-_", validate=True
        )
    except (UnicodeEncodeError, binascii.Error, ValueError):
        raise Refused("malformed_token", "the token is not base64url") from None


def _timestamp(value: Any) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        parsed = None
    if parsed is None or parsed.tzinfo is None:
        raise Refused("malformed_token", "token times must be ISO 8601 with a zone")
    return parsed


def verify_token(
    token: str | None, key: bytes, expected_hash: str, now: datetime
) -> Approval:
    """The approval inside `token`, or Refused. Checked in this order: signature,
    contents, expiry, action hash."""
    if not token:
        raise Refused("unsigned", "no approval token")
    if len(token) > _MAX_TOKEN_CHARS:
        raise Refused("malformed_token", "the token is too long")
    parts = token.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise Refused("unsigned", "the token has no signature")
    payload, signature = _b64url(parts[0]), _b64url(parts[1])
    if not hmac.compare_digest(signature, hmac.digest(key, payload, "sha256")):
        raise Refused("bad_signature", "the token signature does not match")

    try:
        body = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise Refused("malformed_token", "the token payload is not JSON") from None
    if not isinstance(body, dict):
        raise Refused("malformed_token", "the token payload is not an object")
    approver, signed_hash = body.get("approver"), body.get("action_hash")
    if not isinstance(approver, str) or not approver.strip():
        raise Refused("malformed_token", "the token names no approver")
    if not isinstance(signed_hash, str):
        raise Refused("malformed_token", "the token has no action hash")
    approved_at = _timestamp(body.get("approved_at"))
    expires_at = _timestamp(body.get("expires_at"))

    if now >= expires_at:
        raise Refused("token_expired", "the approval has expired")
    if not hmac.compare_digest(signed_hash.encode(), expected_hash.encode()):
        raise Refused(
            "hash_mismatch", "the action differs from the one that was approved"
        )
    return Approval(signed_hash, approver, approved_at, expires_at)
