"""The check of an approval. No crypto here: the token and the action hash are MS's
(app.actions), so the executor verifies exactly what the API issued. This module only
insists on a usable key and turns MS's errors into executor refusals.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import SecretStr

from app.actions.tokens import (
    ApprovalTokenClaims,
    TokenVerificationError,
    verify_approval_token,
)
from executor.models import Refused

KEY_VARIABLE = "RT_APPROVAL_HMAC_KEY"
MIN_KEY_BYTES = 32
_MAX_TOKEN_CHARS = 4096

# TokenVerificationError.code -> refusal code; codes not listed pass through
# (malformed_token, action_mismatch, hash_mismatch).
_REFUSAL_CODES = {
    "empty_token": "unsigned",
    "invalid_signature": "bad_signature",
    "expired_token": "token_expired",
    "invalid_encoding": "malformed_token",
    "malformed_claims": "malformed_token",
    "unsupported_version": "malformed_token",
}


def load_key(secret: SecretStr | None) -> SecretStr:
    if secret is None or len(secret.get_secret_value().encode()) < MIN_KEY_BYTES:
        raise Refused(
            "key_missing",
            f"{KEY_VARIABLE} is not set or shorter than {MIN_KEY_BYTES} bytes",
        )
    return secret


def check_token(
    token: str | None,
    key: SecretStr,
    *,
    action_id: str,
    action_hash: str,
    now: datetime,
) -> ApprovalTokenClaims:
    """The claims of a token that approves exactly this action, or Refused."""
    if not token:
        raise Refused("unsigned", "no approval token")
    if len(token) > _MAX_TOKEN_CHARS:
        raise Refused("malformed_token", "the token is too long")
    try:
        return verify_approval_token(
            token,
            hmac_key=key,
            expected_action_id=action_id,
            expected_action_hash=action_hash,
            now=now,
        )
    except TokenVerificationError as exc:
        raise Refused(_REFUSAL_CODES.get(exc.code, exc.code), exc.message) from None
