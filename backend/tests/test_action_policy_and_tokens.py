"""Offline unit tests for action catalog, policy engine, hashing, and HMAC tokens."""

from __future__ import annotations

import base64
import copy
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import MappingProxyType, SimpleNamespace

import pytest
from pydantic import SecretStr

from app.actions.catalog import (
    ACTION_CATALOG,
    ActionCatalogEntry,
    get_catalog_entry,
    resolve_configmap_name,
    validate_action_params,
)
from app.actions.hashing import canonical_action_json, compute_action_hash
from app.actions.policy import (
    HypothesisContext,
    evaluate_policy,
    verifier_policy_adapter,
)
from app.actions.tokens import (
    TOKEN_VERSION,
    TokenVerificationError,
    issue_approval_token,
    verify_action_token,
    verify_approval_token,
)
from app.ai.verifier import ActionRequest
from app.core import domain

NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)
KEY = SecretStr("test-approval-hmac-key-material-32bytes")
OTHER_KEY = SecretStr("different-approval-hmac-key-32bytes")


def _fake_action(**overrides):
    base = {
        "id": uuid.UUID("11111111-1111-1111-1111-111111111111"),
        "incident_id": "INC-0001",
        "action_id": "rollback_deployment",
        "target": "payment",
        "params": {},
        "dry_run_diff": None,
        "status": "approved",
        "risk": "low",
        "result": None,
        "action_hash": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


# ------------------------------------------------------------------ catalog


def test_catalog_matches_domain_and_mvp_support():
    assert set(ACTION_CATALOG) == set(domain.ACTION_IDS)
    assert ACTION_CATALOG["rollback_deployment"].supported is True
    assert ACTION_CATALOG["restart_deployment"].supported is False
    assert ACTION_CATALOG["scale_deployment"].supported is False
    assert ACTION_CATALOG["revert_configmap"].supported is False

    for entry in ACTION_CATALOG.values():
        assert "postgres" not in entry.allowed_targets

    assert ACTION_CATALOG["revert_configmap"].allowed_targets == frozenset(
        {"catalog", "order", "payment", "inventory"}
    )
    assert resolve_configmap_name("payment") == "payment-config"
    assert resolve_configmap_name("gateway") is None
    assert resolve_configmap_name("postgres") is None
    assert get_catalog_entry("unknown_action") is None


def test_catalog_parameter_validation():
    rollback = ACTION_CATALOG["rollback_deployment"]
    assert validate_action_params(rollback, {}) == []
    assert validate_action_params(rollback, None) == []
    assert validate_action_params(rollback, {"revision": 1})

    scale = ACTION_CATALOG["scale_deployment"]
    assert validate_action_params(scale, {"replicas": 3}) == []
    assert validate_action_params(scale, {})
    assert validate_action_params(scale, {"replicas": 0})
    assert validate_action_params(scale, {"replicas": -2})
    assert validate_action_params(scale, {"replicas": True})
    assert validate_action_params(scale, {"replicas": "3"})
    assert validate_action_params(scale, {"replicas": 2, "extra": 1})

    revert_cm = ACTION_CATALOG["revert_configmap"]
    assert validate_action_params(revert_cm, {}) == []
    assert validate_action_params(revert_cm, {"configmap": "payment-config"})


# ------------------------------------------------------------------ policy engine


def test_policy_allows_supported_action_and_valid_hypotheses():
    for status in ("evidence_verified", "human_confirmed"):
        decision = evaluate_policy(
            action_id="rollback_deployment",
            target="payment",
            params={},
            hypothesis=HypothesisContext(
                id=uuid.uuid4(),
                service="payment",
                status=status,
            ),
        )
        assert decision.allowed is True
        assert decision.rule == "allowed"
        assert decision.reason is None

    corrected = evaluate_policy(
        action_id="rollback_deployment",
        target="order",
        params={},
        hypothesis=HypothesisContext(
            id=uuid.uuid4(),
            service="payment",
            status="human_corrected",
            corrected_service="order",
        ),
    )
    assert corrected.allowed is True
    assert corrected.rule == "allowed"


@pytest.mark.parametrize(
    ("action_id", "target", "params", "expected_rule"),
    [
        ("delete_deployment", "payment", {}, "deny_delete_action"),
        ("DELETE_POD", "payment", {}, "deny_delete_action"),
        ("exec_shell", "payment", {}, "unknown_action"),
        ("restart_deployment", "payment", {}, "unsupported_action"),
        ("scale_deployment", "payment", {"replicas": 0}, "deny_scale_to_zero"),
        ("scale_deployment", "payment", {"replicas": 3}, "unsupported_action"),
        ("revert_configmap", "payment", {}, "unsupported_action"),
        ("rollback_deployment", "postgres", {}, "rbac_protected_target"),
        ("rollback_deployment", "unknown_svc", {}, "target_not_allowed"),
        ("rollback_deployment", "payment", {"unexpected": 1}, "invalid_params"),
    ],
)
def test_policy_hard_denials(action_id, target, params, expected_rule):
    decision = evaluate_policy(action_id=action_id, target=target, params=params)
    assert decision.allowed is False
    assert decision.rule == expected_rule
    assert decision.reason


def test_policy_rejects_scale_params_and_configmap_targets_when_supported():
    custom = MappingProxyType(
        {
            name: ActionCatalogEntry(
                action_id=entry.action_id,
                description=entry.description,
                supported=True,
                allowed_targets=entry.allowed_targets,
                configmap_names=entry.configmap_names,
                params_schema=entry.params_schema,
                default_risk=entry.default_risk,
                k8s_resource=entry.k8s_resource,
            )
            for name, entry in ACTION_CATALOG.items()
        }
    )
    assert (
        evaluate_policy(
            action_id="scale_deployment",
            target="payment",
            params={"replicas": 3},
            catalog=custom,
        ).allowed
        is True
    )
    assert (
        evaluate_policy(
            action_id="scale_deployment",
            target="payment",
            params={"replicas": True},
            catalog=custom,
        ).rule
        == "invalid_params"
    )
    assert (
        evaluate_policy(
            action_id="revert_configmap",
            target="gateway",
            params={},
            catalog=custom,
        ).rule
        == "target_not_allowed"
    )
    assert (
        evaluate_policy(
            action_id="revert_configmap",
            target="payment",
            params={},
            catalog=custom,
        ).allowed
        is True
    )


@pytest.mark.parametrize(
    "status",
    [
        "proposed",
        "unsupported",
        "human_rejected",
        "remediation_inconclusive",
        "confirmed_by_remediation",
        "invented_status",
    ],
)
def test_policy_denies_disallowed_hypothesis_statuses(status):
    decision = evaluate_policy(
        action_id="rollback_deployment",
        target="payment",
        params={},
        hypothesis=HypothesisContext(
            id=uuid.uuid4(),
            service="payment",
            status=status,
        ),
    )
    assert decision.allowed is False
    assert decision.rule == "hypothesis_status_denied"


def test_policy_hypothesis_target_and_missing_review_checks():
    missing_hyp = evaluate_policy(
        action_id="rollback_deployment",
        target="payment",
        params={},
        hypothesis=None,
        require_hypothesis=True,
    )
    assert missing_hyp.rule == "hypothesis_missing"

    missing_review = evaluate_policy(
        action_id="rollback_deployment",
        target="payment",
        params={},
        hypothesis=HypothesisContext(
            id=uuid.uuid4(),
            service="payment",
            status="human_corrected",
            corrected_service=None,
        ),
    )
    assert missing_review.rule == "hypothesis_review_missing"

    corrected_mismatch = evaluate_policy(
        action_id="rollback_deployment",
        target="payment",
        params={},
        hypothesis=HypothesisContext(
            id=uuid.uuid4(),
            service="payment",
            status="human_corrected",
            corrected_service="order",
        ),
    )
    assert corrected_mismatch.rule == "hypothesis_target_mismatch"

    normal_mismatch = evaluate_policy(
        action_id="rollback_deployment",
        target="catalog",
        params={},
        hypothesis=HypothesisContext(
            id=uuid.uuid4(),
            service="payment",
            status="evidence_verified",
        ),
    )
    assert normal_mismatch.rule == "hypothesis_target_mismatch"


def test_verifier_policy_adapter():
    policy = verifier_policy_adapter()
    assert policy(ActionRequest("rollback_deployment", "payment", "payment")) is None
    assert (
        policy(ActionRequest("rollback_deployment", "postgres", "postgres")) is not None
    )
    assert (
        policy(ActionRequest("scale_deployment", "payment", "payment", {"replicas": 0}))
        is not None
    )


# ------------------------------------------------------------------ canonical hashing


def test_action_hash_is_deterministic_and_bound_to_execution_fields():
    a1 = _fake_action(
        params={"b": {"y": 2, "x": 1}, "a": [1, 2]},
        dry_run_diff={"after": 1, "before": 2},
    )
    a2 = _fake_action(
        params={"a": [1, 2], "b": {"x": 1, "y": 2}},
        dry_run_diff={"before": 2, "after": 1},
        status="cancelled",
        risk="high",
        result={"ok": True},
    )
    h1 = compute_action_hash(a1)
    h2 = compute_action_hash(a2)
    assert len(h1) == 64
    assert h1 == h2
    assert canonical_action_json(a1) == canonical_action_json(a2)

    # None vs {} for params and null for dry_run_diff
    none_params = _fake_action(params=None, dry_run_diff=None)
    empty_params = _fake_action(params={}, dry_run_diff=None)
    assert compute_action_hash(none_params) == compute_action_hash(empty_params)
    assert '"dry_run_diff":null' in canonical_action_json(empty_params)

    # Mutating execution-relevant fields changes the hash
    assert compute_action_hash(
        _fake_action(action_id="restart_deployment")
    ) != compute_action_hash(_fake_action())
    assert compute_action_hash(_fake_action(target="order")) != compute_action_hash(
        _fake_action()
    )
    assert compute_action_hash(
        _fake_action(params={"replicas": 2})
    ) != compute_action_hash(_fake_action())
    assert compute_action_hash(
        _fake_action(dry_run_diff={"image": "1.4.0"})
    ) != compute_action_hash(_fake_action())


# ------------------------------------------------------------------ HMAC tokens


def test_hmac_token_round_trip_and_rejection_cases():
    action = _fake_action()
    action_hash = compute_action_hash(action)
    action.action_hash = action_hash
    user_id = uuid.UUID("22222222-2222-2222-2222-222222222222")

    token, claims, expires_at = issue_approval_token(
        action_id=action.id,
        action_hash=action_hash,
        user_id=user_id,
        hmac_key=KEY,
        ttl_seconds=300,
        now=NOW,
    )
    assert expires_at == NOW + timedelta(seconds=300)
    assert claims.v == TOKEN_VERSION
    assert claims.action_id == str(action.id)
    assert claims.action_hash == action_hash

    verified = verify_action_token(
        token, action, hmac_key=KEY, now=NOW + timedelta(seconds=299)
    )
    assert verified == claims

    # All invalid/tampered token rejection scenarios
    payload_b64, sig_b64 = token.split(".")

    def _encode_json(obj: object) -> str:
        raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    # 1. Empty / whitespace
    for bad in ("", "   "):
        with pytest.raises(TokenVerificationError, match="empty"):
            verify_approval_token(bad, hmac_key=KEY, now=NOW)

    # 2. Malformed / missing signature part
    for bad in (
        payload_b64,
        f"{payload_b64}.",
        f".{sig_b64}",
        f"{payload_b64}.{sig_b64}.extra",
    ):
        with pytest.raises(TokenVerificationError):
            verify_approval_token(bad, hmac_key=KEY, now=NOW)

    # 3. Invalid base64url (padding or bad chars)
    for bad in (f"{payload_b64}==.{sig_b64}", f"!!!.{sig_b64}", f"{payload_b64}.!!!"):
        with pytest.raises(TokenVerificationError):
            verify_approval_token(bad, hmac_key=KEY, now=NOW)

    # 4. Invalid signature / wrong key
    tampered_sig = sig_b64[:-1] + ("A" if sig_b64[-1] != "A" else "B")
    with pytest.raises(TokenVerificationError) as exc_sig:
        verify_approval_token(f"{payload_b64}.{tampered_sig}", hmac_key=KEY, now=NOW)
    assert exc_sig.value.code == "invalid_signature"

    with pytest.raises(TokenVerificationError) as exc_key:
        verify_approval_token(token, hmac_key=OTHER_KEY, now=NOW)
    assert exc_key.value.code == "invalid_signature"

    # 5. Expired token
    with pytest.raises(TokenVerificationError) as exc_exp:
        verify_approval_token(token, hmac_key=KEY, now=NOW + timedelta(seconds=300))
    assert exc_exp.value.code == "expired_token"

    # 6. Action ID mismatch
    other_id = uuid.UUID("33333333-3333-3333-3333-333333333333")
    with pytest.raises(TokenVerificationError) as exc_act:
        verify_approval_token(
            token,
            hmac_key=KEY,
            expected_action_id=other_id,
            expected_action_hash=action_hash,
            now=NOW,
        )
    assert exc_act.value.code == "action_mismatch"

    # 7. Action hash mismatch
    with pytest.raises(TokenVerificationError) as exc_hash:
        verify_approval_token(
            token,
            hmac_key=KEY,
            expected_action_id=action.id,
            expected_action_hash="0" * 64,
            now=NOW,
        )
    assert exc_hash.value.code == "hash_mismatch"

    # 8. Signed tokens with unsupported version / missing claims / malformed UUIDs
    import hashlib
    import hmac as stdlib_hmac

    def _sign_custom(obj: object) -> str:
        p = _encode_json(obj)
        s = stdlib_hmac.new(
            KEY.get_secret_value().encode("utf-8"),
            p.encode("ascii"),
            hashlib.sha256,
        ).digest()
        return f"{p}.{base64.urlsafe_b64encode(s).rstrip(b'=').decode('ascii')}"

    base_claims = {
        "v": TOKEN_VERSION,
        "action_id": str(action.id),
        "action_hash": action_hash,
        "nonce": "n" * 64,
        "user_id": str(user_id),
        "iat": int(NOW.timestamp()),
        "exp": int((NOW + timedelta(minutes=5)).timestamp()),
    }
    bad_v = copy.deepcopy(base_claims)
    bad_v["v"] = 99
    with pytest.raises(TokenVerificationError) as exc_ver:
        verify_approval_token(_sign_custom(bad_v), hmac_key=KEY, now=NOW)
    assert exc_ver.value.code == "unsupported_version"

    missing_claim = copy.deepcopy(base_claims)
    del missing_claim["nonce"]
    with pytest.raises(TokenVerificationError) as exc_missing:
        verify_approval_token(_sign_custom(missing_claim), hmac_key=KEY, now=NOW)
    assert exc_missing.value.code == "malformed_claims"

    bad_uuid = copy.deepcopy(base_claims)
    bad_uuid["action_id"] = "not-a-uuid"
    with pytest.raises(TokenVerificationError) as exc_uuid:
        verify_approval_token(_sign_custom(bad_uuid), hmac_key=KEY, now=NOW)
    assert exc_uuid.value.code == "malformed_claims"

    # 9. Non-approved action states and post-approval mutation rejected by verify_action_token
    for non_approved in (
        "proposed",
        "dry_run_done",
        "blocked",
        "cancelled",
        "executing",
        "executed",
    ):
        bad_state_action = _fake_action(status=non_approved, action_hash=action_hash)
        with pytest.raises(TokenVerificationError) as exc_state:
            verify_action_token(token, bad_state_action, hmac_key=KEY, now=NOW)
        assert exc_state.value.code == "action_not_approved"

    mutated_action = _fake_action(
        status="approved", target="order", action_hash=action_hash
    )
    with pytest.raises(TokenVerificationError) as exc_mut:
        verify_action_token(token, mutated_action, hmac_key=KEY, now=NOW)
    assert exc_mut.value.code == "hash_mismatch"
