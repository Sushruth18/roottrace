"""HMAC-SHA256 approval token minting and verification."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from pydantic import SecretStr

from app.actions.hashing import compute_action_hash

if TYPE_CHECKING:
    from app.db.models import Action

TOKEN_VERSION = 1
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_EXPECTED_CLAIM_KEYS = frozenset(
    {"v", "action_id", "action_hash", "nonce", "user_id", "iat", "exp"}
)


class TokenVerificationError(ValueError):
    """Raised when an approval token fails format, signature, or claim checks."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class ApprovalTokenClaims:
    """Validated claims carried by an HMAC approval token."""

    v: int
    action_id: str
    action_hash: str
    nonce: str
    user_id: str
    iat: int
    exp: int


def _key_bytes(hmac_key: SecretStr | bytes) -> bytes:
    if isinstance(hmac_key, SecretStr):
        raw = hmac_key.get_secret_value().encode("utf-8")
    elif isinstance(hmac_key, bytes):
        raw = hmac_key
    else:
        raise TypeError("hmac_key must be SecretStr or bytes")
    if not raw:
        raise ValueError("approval HMAC key must not be empty")
    return raw


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    if not segment or "=" in segment or any(ch.isspace() for ch in segment):
        raise TokenVerificationError("invalid_encoding", "invalid base64url segment")
    padded = segment + ("=" * (-len(segment) % 4))
    try:
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise TokenVerificationError(
            "invalid_encoding", "invalid base64url segment"
        ) from exc
    if _b64url_encode(decoded) != segment:
        raise TokenVerificationError(
            "invalid_encoding", "non-canonical base64url segment"
        )
    return decoded


def _normalize_uuid(raw: Any, field: str) -> str:
    if not isinstance(raw, str) or not raw:
        raise TokenVerificationError("malformed_claims", f"invalid {field} claim")
    try:
        parsed = uuid.UUID(raw)
    except ValueError as exc:
        raise TokenVerificationError(
            "malformed_claims", f"invalid {field} UUID claim"
        ) from exc
    return str(parsed)


def _require_int(raw: Any, field: str) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise TokenVerificationError(
            "malformed_claims", f"claim {field!r} must be an integer"
        )
    return raw


def issue_approval_token(
    *,
    action_id: uuid.UUID | str,
    action_hash: str,
    user_id: uuid.UUID | str,
    hmac_key: SecretStr | bytes,
    ttl_seconds: int,
    nonce: str | None = None,
    now: datetime | None = None,
) -> tuple[str, ApprovalTokenClaims, datetime]:
    """Issue a signed HMAC-SHA256 approval token bound to ``action_id`` and ``action_hash``.

    Returns ``(token, claims, expires_at)``. Callers must never log or persist
    the raw returned ``token``.
    """
    if ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be positive")
    if not isinstance(action_hash, str) or not _HEX64_RE.fullmatch(action_hash):
        raise ValueError("action_hash must be a 64-char lowercase hex digest")

    action_uuid = str(uuid.UUID(str(action_id)))
    user_uuid = str(uuid.UUID(str(user_id)))
    token_nonce = nonce if nonce is not None else secrets.token_hex(32)
    if not token_nonce or len(token_nonce) > 64:
        raise ValueError("nonce must be 1..64 characters")

    issued_dt = (now or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
    expires_dt = issued_dt + timedelta(seconds=ttl_seconds)

    claims_dict = {
        "v": TOKEN_VERSION,
        "action_id": action_uuid,
        "action_hash": action_hash,
        "nonce": token_nonce,
        "user_id": user_uuid,
        "iat": int(issued_dt.timestamp()),
        "exp": int(expires_dt.timestamp()),
    }
    canonical_payload = json.dumps(
        claims_dict,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    payload_b64 = _b64url_encode(canonical_payload)

    sig = hmac.new(
        _key_bytes(hmac_key), payload_b64.encode("ascii"), hashlib.sha256
    ).digest()
    token = f"{payload_b64}.{_b64url_encode(sig)}"
    claims = ApprovalTokenClaims(**claims_dict)  # type: ignore[arg-type]
    return token, claims, expires_dt


def verify_approval_token(
    token: str,
    *,
    hmac_key: SecretStr | bytes,
    expected_action_id: uuid.UUID | str | None = None,
    expected_action_hash: str | None = None,
    now: datetime | None = None,
) -> ApprovalTokenClaims:
    """Verify HMAC signature, format, expiry, and bindings of an approval token."""
    if not isinstance(token, str) or not token.strip():
        raise TokenVerificationError("empty_token", "approval token is empty")

    parts = token.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise TokenVerificationError(
            "malformed_token", "approval token must have two dot-separated parts"
        )
    payload_b64, sig_b64 = parts

    actual_sig = _b64url_decode(sig_b64)
    payload_bytes = _b64url_decode(payload_b64)

    expected_sig = hmac.new(
        _key_bytes(hmac_key), payload_b64.encode("ascii"), hashlib.sha256
    ).digest()
    if len(actual_sig) != len(expected_sig) or not hmac.compare_digest(
        expected_sig, actual_sig
    ):
        raise TokenVerificationError(
            "invalid_signature", "approval token signature is invalid"
        )

    try:
        raw_claims = json.loads(payload_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TokenVerificationError(
            "malformed_claims", "approval token payload is not valid UTF-8 JSON"
        ) from exc

    if not isinstance(raw_claims, dict):
        raise TokenVerificationError(
            "malformed_claims", "approval token payload must be a JSON object"
        )

    if set(raw_claims.keys()) != _EXPECTED_CLAIM_KEYS:
        raise TokenVerificationError(
            "malformed_claims", "approval token claims do not match expected schema"
        )

    version = _require_int(raw_claims["v"], "v")
    if version != TOKEN_VERSION:
        raise TokenVerificationError(
            "unsupported_version", f"unsupported approval token version {version}"
        )

    action_id = _normalize_uuid(raw_claims["action_id"], "action_id")
    user_id = _normalize_uuid(raw_claims["user_id"], "user_id")

    action_hash = raw_claims["action_hash"]
    if not isinstance(action_hash, str) or not _HEX64_RE.fullmatch(action_hash):
        raise TokenVerificationError("malformed_claims", "invalid action_hash claim")

    nonce = raw_claims["nonce"]
    if not isinstance(nonce, str) or not nonce or len(nonce) > 64:
        raise TokenVerificationError("malformed_claims", "invalid nonce claim")

    iat = _require_int(raw_claims["iat"], "iat")
    exp = _require_int(raw_claims["exp"], "exp")
    if exp <= iat:
        raise TokenVerificationError("malformed_claims", "token exp must exceed iat")

    current_ts = int((now or datetime.now(UTC)).astimezone(UTC).timestamp())
    if exp <= current_ts:
        raise TokenVerificationError("expired_token", "approval token has expired")

    if expected_action_id is not None:
        try:
            expected_uuid = str(uuid.UUID(str(expected_action_id)))
        except ValueError as exc:
            raise TokenVerificationError(
                "action_mismatch", "expected action_id is invalid"
            ) from exc
        if action_id != expected_uuid:
            raise TokenVerificationError(
                "action_mismatch", "approval token does not belong to this action"
            )

    if expected_action_hash is not None and not hmac.compare_digest(
        action_hash, expected_action_hash
    ):
        raise TokenVerificationError(
            "hash_mismatch",
            "approval token action_hash does not match action hash",
        )

    return ApprovalTokenClaims(
        v=version,
        action_id=action_id,
        action_hash=action_hash,
        nonce=nonce,
        user_id=user_id,
        iat=iat,
        exp=exp,
    )


def verify_action_token(
    token: str,
    action: Action,
    *,
    hmac_key: SecretStr | bytes,
    now: datetime | None = None,
) -> ApprovalTokenClaims:
    """Verify both token cryptography and that ``action`` is currently ``approved``.

    A cryptographically valid token is rejected if the action is cancelled,
    blocked, or otherwise not in ``approved`` status, or if its stored/computed
    action hash no longer matches.
    """
    if action.status != "approved":
        raise TokenVerificationError(
            "action_not_approved",
            f"action {action.id} is {action.status!r}, not 'approved'",
        )

    computed_hash = compute_action_hash(action)
    if action.action_hash is None or not hmac.compare_digest(
        action.action_hash, computed_hash
    ):
        raise TokenVerificationError(
            "hash_mismatch",
            "action stored action_hash does not match canonical hash",
        )

    return verify_approval_token(
        token,
        hmac_key=hmac_key,
        expected_action_id=action.id,
        expected_action_hash=computed_hash,
        now=now,
    )
