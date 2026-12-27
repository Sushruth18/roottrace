"""Offline unit tests for action catalog, policy engine, hashing, and HMAC tokens."""

from __future__ import annotations

import base64
import copy
import hashlib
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
from app.actions.hashing import (
    MissingExpectedStateError,
    canonical_action_json,
    compute_action_hash,
)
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
from executor.approval import (
    check_token as executor_check_token,
)
from executor.approval import (
    load_key as executor_load_key,
)
from executor.models import Refused

NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)
KEY = SecretStr("test-approval-hmac-key-material-32bytes")
OTHER_KEY = SecretStr("different-approval-hmac-key-32bytes")


def _default_dry_run_diff() -> dict:
    return {
        "namespace": "shop",
        "expected": {
            "from_revision": 2,
            "from_images": {"payment": "shoplite:payment-1.5.0"},
            "to_revision": 1,
            "to_images": {"payment": "shoplite:payment-1.4.0"},
        },
    }


def _fake_action(**overrides):
    base = {
        "id": uuid.UUID("11111111-1111-1111-1111-111111111111"),
        "incident_id": "INC-0001",
        "action_id": "rollback_deployment",
        "target": "payment",
        "params": {},
        "dry_run_diff": _default_dry_run_diff(),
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
    assert ACTION_CATALOG["revert_configmap"].supported is True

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
        ("revert_configmap", "gateway", {}, "target_not_allowed"),
        ("revert_configmap", "payment", {"unexpected": 1}, "invalid_params"),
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

    # revert_configmap requires effective config_error category, explicit status, empty params, and allowed target
    assert policy(ActionRequest("revert_configmap", "order", "order")) is not None
    # Omitting hypothesis_status must be refused even when fault_category == "config_error"
    assert (
        policy(
            ActionRequest(
                "revert_configmap",
                "order",
                "order",
                {},
                fault_category="config_error",
            )
        )
        is not None
    )
    assert (
        policy(
            ActionRequest(
                "revert_configmap",
                "order",
                "order",
                {},
                fault_category="deployment_regression",
                hypothesis_status="evidence_verified",
            )
        )
        is not None
    )
    for target in ("order", "catalog", "payment", "inventory"):
        assert (
            policy(
                ActionRequest(
                    "revert_configmap",
                    target,
                    target,
                    {},
                    fault_category="config_error",
                    hypothesis_status="evidence_verified",
                )
            )
            is None
        )
    assert (
        policy(
            ActionRequest(
                "revert_configmap",
                "order",
                "payment",
                {},
                fault_category="config_error",
                hypothesis_status="human_corrected",
                corrected_service="order",
                corrected_category="config_error",
            )
        )
        is None
    )
    assert (
        policy(
            ActionRequest(
                "revert_configmap",
                "order",
                "payment",
                {},
                fault_category="config_error",
                hypothesis_status="human_corrected",
                corrected_service="order",
                corrected_category=None,
            )
        )
        is not None
    )
    assert (
        policy(
            ActionRequest(
                "revert_configmap",
                "gateway",
                "gateway",
                {},
                fault_category="config_error",
                hypothesis_status="evidence_verified",
            )
        )
        is not None
    )
    assert (
        policy(
            ActionRequest(
                "revert_configmap",
                "order",
                "order",
                {"PAYMENT_TIMEOUT_MS": "1500"},
                fault_category="config_error",
                hypothesis_status="evidence_verified",
            )
        )
        is not None
    )


# ------------------------------------------------------------------ canonical hashing


def test_action_hash_is_deterministic_and_matches_executor_spec():
    a1 = _fake_action(
        params=None,
        dry_run_diff={
            "namespace": "evil-ns",  # ignored: namespace is always fixed to "shop"
            "warnings": ["recheck"],
            "expected": {
                "to_images": {"payment": "shoplite:payment-1.4.0"},
                "from_revision": 2,
                "to_revision": 1,
                "from_images": {"payment": "shoplite:payment-1.5.0"},
            },
        },
    )
    a2 = _fake_action(
        params={},
        dry_run_diff=_default_dry_run_diff(),
        status="cancelled",
        risk="high",
        result={"ok": True},
    )
    h1 = compute_action_hash(a1)
    h2 = compute_action_hash(a2)
    assert len(h1) == 64
    assert h1 == h2
    assert canonical_action_json(a1) == canonical_action_json(a2)
    assert '"namespace":"shop"' in canonical_action_json(a1)

    # Exact documented canonical JSON & SHA-256 hash vector from docs/executor.md
    doc_action = _fake_action(id="act-1")
    doc_canonical = (
        '{"action_id":"act-1","expected":{"from_images":{"payment":'
        '"shoplite:payment-1.5.0"},"from_revision":2,"to_images":{"payment":'
        '"shoplite:payment-1.4.0"},"to_revision":1},"kind":"Deployment",'
        '"name":"payment","namespace":"shop","params":{},"type":"rollback"}'
    )
    doc_vector = "81df38e6b40081f391c79883e5882cb7e4bb6d16b59095ad55b6b1e5511a3996"
    assert canonical_action_json(doc_action) == doc_canonical
    assert compute_action_hash(doc_action) == doc_vector
    assert hashlib.sha256(doc_canonical.encode("utf-8")).hexdigest() == doc_vector

    # Mutating execution-relevant fields changes the hash
    assert compute_action_hash(_fake_action(id="act-2")) != doc_vector
    assert compute_action_hash(_fake_action(target="order")) != h1
    changed_expected = _default_dry_run_diff()
    changed_expected["expected"]["to_revision"] = 3
    assert compute_action_hash(_fake_action(dry_run_diff=changed_expected)) != h1


def test_action_hash_rejects_missing_expected_and_unsupported_actions():
    for bad_diff in (
        None,
        {},
        {"expected": None},
        {"expected": {"from_revision": 2}},
        {
            "expected": {
                "from_revision": True,
                "from_images": {"payment": "img"},
                "to_revision": 1,
                "to_images": {"payment": "img"},
            }
        },
        {
            "expected": {
                "from_revision": 2,
                "from_images": {"payment": 123},
                "to_revision": 1,
                "to_images": {"payment": "img"},
            }
        },
        {
            "expected": {
                "from_revision": 2,
                "from_images": {"payment": "img"},
                "to_revision": 1,
                "to_images": {"payment": "img"},
                "extra": 1,
            }
        },
    ):
        with pytest.raises(MissingExpectedStateError):
            compute_action_hash(_fake_action(dry_run_diff=bad_diff))

    for bad_action in (
        _fake_action(action_id="restart_deployment"),
        _fake_action(action_id="scale_deployment", params={"replicas": 2}),
        _fake_action(action_id="revert_configmap"),
        _fake_action(target="postgres"),
        _fake_action(params={"extra": 1}),
    ):
        with pytest.raises(ValueError):
            compute_action_hash(bad_action)


# ------------------------------------------------------------------ HMAC tokens


def test_hmac_token_round_trip_and_rejection_cases():
    import hmac as stdlib_hmac

    action = _fake_action()
    action_hash = compute_action_hash(action)
    action.action_hash = action_hash
    user_id = uuid.UUID("22222222-2222-2222-2222-222222222222")
    now_with_micros = NOW.replace(microsecond=654321)

    token, claims, expires_at = issue_approval_token(
        action_id=action.id,
        action_hash=action_hash,
        user_id=user_id,
        approver="  Alice Approver  ",
        hmac_key=KEY,
        ttl_seconds=300,
        now=now_with_micros,
    )
    assert TOKEN_VERSION == 2
    assert expires_at == NOW + timedelta(seconds=300)
    assert claims.v == 2
    assert claims.action_id == str(action.id)
    assert claims.action_hash == action_hash
    assert claims.user_id == str(user_id)
    assert claims.approver == "Alice Approver"
    assert claims.iat == int(NOW.timestamp())
    assert claims.exp == int((NOW + timedelta(seconds=300)).timestamp())
    assert claims.approved_at == "2026-12-06T12:00:00Z"
    assert claims.expires_at == "2026-12-06T12:05:00Z"

    verified = verify_action_token(
        token, action, hmac_key=KEY, now=NOW + timedelta(seconds=299)
    )
    assert verified == claims

    # Executor verification accepts the API-issued v2 token directly
    exec_claims = executor_check_token(
        token,
        executor_load_key(KEY),
        action_id=str(action.id),
        action_hash=compute_action_hash(action),
        now=NOW + timedelta(seconds=299),
    )
    assert exec_claims == claims
    assert exec_claims.approver == "Alice Approver"
    assert exec_claims.action_id == str(action.id)
    assert exec_claims.action_hash == action_hash
    assert exec_claims.approved_at == "2026-12-06T12:00:00Z"
    assert exec_claims.expires_at == "2026-12-06T12:05:00Z"

    # All invalid/tampered token rejection scenarios
    payload_b64, sig_b64 = token.split(".")

    def _raw_json(obj: object) -> bytes:
        return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")

    def _b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    # 1. Empty / whitespace / oversized (> 4096 chars)
    for bad in ("", "   "):
        with pytest.raises(TokenVerificationError, match="empty"):
            verify_approval_token(bad, hmac_key=KEY, now=NOW)
    with pytest.raises(TokenVerificationError) as exc_len:
        verify_approval_token("a" * 4097, hmac_key=KEY, now=NOW)
    assert exc_len.value.code == "malformed_token"

    # 2. Short HMAC key (< 32 bytes) rejected on issue and verify
    short_key = SecretStr("short-key-under-32-bytes")
    with pytest.raises(TokenVerificationError) as exc_short_issue:
        issue_approval_token(
            action_id=action.id,
            action_hash=action_hash,
            user_id=user_id,
            approver="Alice Approver",
            hmac_key=short_key,
            ttl_seconds=300,
            now=NOW,
        )
    assert exc_short_issue.value.code == "invalid_key"
    with pytest.raises(TokenVerificationError) as exc_short_verify:
        verify_approval_token(token, hmac_key=short_key, now=NOW)
    assert exc_short_verify.value.code == "invalid_key"
    with pytest.raises(Refused) as exc_exec_short_key:
        executor_load_key(short_key)
    assert exc_exec_short_key.value.code == "key_missing"

    # 3. Malformed / missing signature part
    for bad in (
        payload_b64,
        f"{payload_b64}.",
        f".{sig_b64}",
        f"{payload_b64}.{sig_b64}.extra",
    ):
        with pytest.raises(TokenVerificationError):
            verify_approval_token(bad, hmac_key=KEY, now=NOW)

    # 4. Invalid base64url (padding or bad chars)
    for bad in (f"{payload_b64}==.{sig_b64}", f"!!!.{sig_b64}", f"{payload_b64}.!!!"):
        with pytest.raises(TokenVerificationError):
            verify_approval_token(bad, hmac_key=KEY, now=NOW)

    # 5. Invalid signature / wrong key / base64url-string signing must fail
    tampered_sig = sig_b64[:-1] + ("A" if sig_b64[-1] != "A" else "E")
    with pytest.raises(TokenVerificationError) as exc_sig:
        verify_approval_token(f"{payload_b64}.{tampered_sig}", hmac_key=KEY, now=NOW)
    assert exc_sig.value.code == "invalid_signature"

    with pytest.raises(TokenVerificationError) as exc_key:
        verify_approval_token(token, hmac_key=OTHER_KEY, now=NOW)
    assert exc_key.value.code == "invalid_signature"

    b64_signed_sig = stdlib_hmac.new(
        KEY.get_secret_value().encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    with pytest.raises(TokenVerificationError) as exc_b64_sig:
        verify_approval_token(
            f"{payload_b64}.{_b64(b64_signed_sig)}", hmac_key=KEY, now=NOW
        )
    assert exc_b64_sig.value.code == "invalid_signature"

    # 6. Expired token (at exact expiry boundary and via executor)
    with pytest.raises(TokenVerificationError) as exc_exp:
        verify_approval_token(token, hmac_key=KEY, now=NOW + timedelta(seconds=300))
    assert exc_exp.value.code == "expired_token"
    with pytest.raises(Refused) as exc_exec_exp:
        executor_check_token(
            token,
            executor_load_key(KEY),
            action_id=str(action.id),
            action_hash=compute_action_hash(action),
            now=NOW + timedelta(seconds=300),
        )
    assert exc_exec_exp.value.code == "token_expired"

    # 7. Action ID mismatch (API and executor)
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
    with pytest.raises(Refused) as exc_exec_act:
        executor_check_token(
            token,
            executor_load_key(KEY),
            action_id=str(other_id),
            action_hash=compute_action_hash(action),
            now=NOW,
        )
    assert exc_exec_act.value.code == "action_mismatch"

    # 8. Action hash mismatch (API and executor)
    with pytest.raises(TokenVerificationError) as exc_hash:
        verify_approval_token(
            token,
            hmac_key=KEY,
            expected_action_id=action.id,
            expected_action_hash="0" * 64,
            now=NOW,
        )
    assert exc_hash.value.code == "hash_mismatch"
    with pytest.raises(Refused) as exc_exec_hash:
        executor_check_token(
            token,
            executor_load_key(KEY),
            action_id=str(action.id),
            action_hash="0" * 64,
            now=NOW,
        )
    assert exc_exec_hash.value.code == "hash_mismatch"

    # 9. Signed custom tokens: legacy v1, unsupported v, invalid claims/timestamps
    def _sign_raw(obj: object) -> str:
        raw = _raw_json(obj)
        s = stdlib_hmac.new(
            KEY.get_secret_value().encode("utf-8"),
            raw,
            hashlib.sha256,
        ).digest()
        return f"{_b64(raw)}.{_b64(s)}"

    legacy_v1_claims = {
        "v": 1,
        "action_id": str(action.id),
        "action_hash": action_hash,
        "nonce": "n" * 64,
        "user_id": str(user_id),
        "iat": int(NOW.timestamp()),
        "exp": int((NOW + timedelta(minutes=5)).timestamp()),
    }
    with pytest.raises(TokenVerificationError) as exc_v1:
        verify_approval_token(_sign_raw(legacy_v1_claims), hmac_key=KEY, now=NOW)
    assert exc_v1.value.code == "unsupported_version"

    base_claims = {
        "v": TOKEN_VERSION,
        "action_id": str(action.id),
        "action_hash": action_hash,
        "nonce": "n" * 64,
        "user_id": str(user_id),
        "approver": "Alice Approver",
        "iat": int(NOW.timestamp()),
        "exp": int((NOW + timedelta(minutes=5)).timestamp()),
        "approved_at": "2026-12-06T12:00:00Z",
        "expires_at": "2026-12-06T12:05:00Z",
    }

    bad_v = copy.deepcopy(base_claims)
    bad_v["v"] = 99
    with pytest.raises(TokenVerificationError) as exc_ver:
        verify_approval_token(_sign_raw(bad_v), hmac_key=KEY, now=NOW)
    assert exc_ver.value.code == "unsupported_version"

    missing_claim = copy.deepcopy(base_claims)
    del missing_claim["nonce"]
    with pytest.raises(TokenVerificationError) as exc_missing:
        verify_approval_token(_sign_raw(missing_claim), hmac_key=KEY, now=NOW)
    assert exc_missing.value.code == "malformed_claims"

    extra_claim = copy.deepcopy(base_claims)
    extra_claim["extra"] = "nope"
    with pytest.raises(TokenVerificationError) as exc_extra:
        verify_approval_token(_sign_raw(extra_claim), hmac_key=KEY, now=NOW)
    assert exc_extra.value.code == "malformed_claims"

    bad_uuid = copy.deepcopy(base_claims)
    bad_uuid["action_id"] = "not-a-uuid"
    with pytest.raises(TokenVerificationError) as exc_uuid:
        verify_approval_token(_sign_raw(bad_uuid), hmac_key=KEY, now=NOW)
    assert exc_uuid.value.code == "malformed_claims"

    bad_approver = copy.deepcopy(base_claims)
    bad_approver["approver"] = "   "
    with pytest.raises(TokenVerificationError) as exc_app:
        verify_approval_token(_sign_raw(bad_approver), hmac_key=KEY, now=NOW)
    assert exc_app.value.code == "malformed_claims"

    naive_ts = copy.deepcopy(base_claims)
    naive_ts["expires_at"] = "2026-12-06T12:05:00"
    with pytest.raises(TokenVerificationError) as exc_naive:
        verify_approval_token(_sign_raw(naive_ts), hmac_key=KEY, now=NOW)
    assert exc_naive.value.code == "malformed_claims"

    mismatched_ts = copy.deepcopy(base_claims)
    mismatched_ts["expires_at"] = "2026-12-06T12:06:00Z"
    with pytest.raises(TokenVerificationError) as exc_ts_diff:
        verify_approval_token(_sign_raw(mismatched_ts), hmac_key=KEY, now=NOW)
    assert exc_ts_diff.value.code == "malformed_claims"

    # 10. Non-approved action states and post-approval mutation rejected by verify_action_token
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

    mutated_expected = _default_dry_run_diff()
    mutated_expected["expected"]["to_revision"] = 99
    mutated_action = _fake_action(
        status="approved", dry_run_diff=mutated_expected, action_hash=action_hash
    )
    with pytest.raises(TokenVerificationError) as exc_mut:
        verify_action_token(token, mutated_action, hmac_key=KEY, now=NOW)
    assert exc_mut.value.code == "hash_mismatch"
