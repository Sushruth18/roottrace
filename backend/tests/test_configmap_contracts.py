"""Phase D tests for revert_configmap contracts, strict validation, and approval hashing."""

from __future__ import annotations

import copy
import hashlib
import uuid

import pytest
from pydantic import ValidationError

from app.actions.catalog import CONFIGMAP_NAME_BY_TARGET
from app.actions.hashing import (
    MissingExpectedStateError,
    canonical_action_json,
    canonical_action_payload,
    compute_action_hash,
)
from app.db.models import Action
from executor.models import DryRunConfigMapResult, Expected, ExpectedConfigMap


def _valid_cm_expected(**overrides):
    base = {
        "service": "order",
        "configmap": "order-config",
        "namespace": "shop",
        "change_event_id": "11111111-1111-4111-8111-111111111111",
        "configmap_uid": "cm-uid-order-1",
        "configmap_resource_version": "42",
        "changes": [
            {
                "key": "PAYMENT_TIMEOUT_MS",
                "from_value": "40",
                "to_value": "1500",
            }
        ],
        "deployment": "order",
        "deployment_uid": "dep-uid-order-1",
        "deployment_generation": 2,
        "deployment_revision": 2,
        "restart_required": True,
    }
    base.update(overrides)
    return base


def _cm_action(*, dry_run_diff=None, **overrides):
    base = {
        "id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "incident_id": "INC-0001",
        "action_id": "revert_configmap",
        "target": "order",
        "params": {},
        "dry_run_diff": (
            {"namespace": "shop", "expected": _valid_cm_expected()}
            if dry_run_diff is None
            else dry_run_diff
        ),
        "status": "dry_run_done",
        "risk": "medium",
    }
    base.update(overrides)
    return base


def _rollback_action(**overrides):
    base = {
        "id": "act-1",
        "incident_id": "INC-0001",
        "action_id": "rollback_deployment",
        "target": "payment",
        "params": {},
        "dry_run_diff": {
            "resource": "Deployment/payment",
            "namespace": "shop",
            "expected": {
                "from_revision": 2,
                "from_images": {"payment": "shoplite:payment-1.5.0"},
                "to_revision": 1,
                "to_images": {"payment": "shoplite:payment-1.4.0"},
            },
        },
    }
    base.update(overrides)
    return base


# ------------------------------------------------------------------ contracts


def test_valid_revert_configmap_expected_contract_all_targets():
    for service, configmap_name in CONFIGMAP_NAME_BY_TARGET.items():
        raw = _valid_cm_expected(
            service=service,
            configmap=configmap_name,
            deployment=service,
        )
        model = ExpectedConfigMap.model_validate(raw)
        assert model.service == service
        assert model.configmap == configmap_name
        assert model.deployment == service
        assert model.restart_required is True
        assert len(model.changes) == 1
        assert model.model_dump() == raw

        # Empty string restoration value is valid and preserved distinctly.
        empty_restore = _valid_cm_expected(
            service=service,
            configmap=configmap_name,
            deployment=service,
            changes=[
                {"key": "FEATURE_FLAG", "from_value": "broken", "to_value": ""}
            ],
        )
        parsed = ExpectedConfigMap.model_validate(empty_restore)
        assert parsed.changes[0].to_value == ""


def test_missing_required_expected_state_fields_rejected():
    base = _valid_cm_expected()
    for field_name in list(base):
        incomplete = copy.deepcopy(base)
        del incomplete[field_name]
        with pytest.raises(ValidationError):
            ExpectedConfigMap.model_validate(incomplete)
        with pytest.raises(MissingExpectedStateError):
            compute_action_hash(
                _cm_action(dry_run_diff={"namespace": "shop", "expected": incomplete})
            )

    # Empty changes list or missing nested fields rejected too.
    with pytest.raises(ValidationError):
        ExpectedConfigMap.model_validate(_valid_cm_expected(changes=[]))
    with pytest.raises(MissingExpectedStateError):
        compute_action_hash(
            _cm_action(
                dry_run_diff={
                    "namespace": "shop",
                    "expected": _valid_cm_expected(changes=[]),
                }
            )
        )


def test_unknown_fields_and_invalid_types_rejected():
    with pytest.raises(ValidationError):
        ExpectedConfigMap.model_validate(_valid_cm_expected(extra_field="nope"))
    with pytest.raises(ValidationError):
        ExpectedConfigMap.model_validate(
            _valid_cm_expected(
                changes=[
                    {
                        "key": "PAYMENT_TIMEOUT_MS",
                        "from_value": "40",
                        "to_value": "1500",
                        "unexpected": "x",
                    }
                ]
            )
        )
    # bool cannot masquerade as int in strict mode
    with pytest.raises(ValidationError):
        ExpectedConfigMap.model_validate(_valid_cm_expected(deployment_generation=True))
    with pytest.raises(MissingExpectedStateError):
        compute_action_hash(
            _cm_action(
                dry_run_diff={
                    "namespace": "shop",
                    "expected": _valid_cm_expected(extra_field="nope"),
                }
            )
        )
    # Client/LLM params remain strictly disallowed for revert_configmap.
    with pytest.raises(ValueError):
        compute_action_hash(
            _cm_action(params={"configmap": "order-config", "values": {"A": "1"}})
        )


def test_cross_action_payloads_and_invalid_configmap_bindings_rejected():
    # Rollback payload rejected under revert_configmap, and vice versa.
    rollback_expected = _rollback_action()["dry_run_diff"]
    cm_expected = _cm_action()["dry_run_diff"]
    with pytest.raises(MissingExpectedStateError):
        compute_action_hash(_cm_action(dry_run_diff=rollback_expected))
    with pytest.raises(MissingExpectedStateError):
        compute_action_hash(_rollback_action(dry_run_diff=cm_expected))

    # Strict Expected model for rollback also still rejects ConfigMap fields & extra.
    with pytest.raises(ValidationError):
        Expected.model_validate(_valid_cm_expected())

    bad_variants = [
        {"service": "payment"},  # mismatches action target "order"
        {"configmap": "payment-config"},  # mismatches order-config
        {"deployment": "payment"},  # mismatches order
        {"namespace": "default"},  # wrong namespace
        {"restart_required": False},  # restart must be required and True
        {"change_event_id": "not-a-uuid"},
        {"deployment_generation": 0},
        {"deployment_revision": 0},
        {
            "changes": [
                {"key": "PAYMENT_TIMEOUT_MS", "from_value": "40", "to_value": "40"}
            ]
        },
        {
            "changes": [
                {"key": "PAYMENT_TIMEOUT_MS", "from_value": "40", "to_value": "1500"},
                {"key": "PAYMENT_TIMEOUT_MS", "from_value": "40", "to_value": "1500"},
            ]
        },
        {
            "changes": [
                {"key": "DB_PASSWORD", "from_value": "bad", "to_value": "old"}
            ]
        },
    ]
    for override in bad_variants:
        bad = _valid_cm_expected(**override)
        with pytest.raises((ValidationError, ValueError)):
            ExpectedConfigMap.model_validate(bad)
        with pytest.raises(ValueError):
            compute_action_hash(
                _cm_action(dry_run_diff={"namespace": "shop", "expected": bad})
            )

    # Disallowed service target rejected cleanly.
    with pytest.raises(ValueError):
        compute_action_hash(
            _cm_action(
                target="postgres",
                dry_run_diff={
                    "namespace": "shop",
                    "expected": _valid_cm_expected(
                        service="postgres", configmap="postgres-config", deployment="postgres"
                    ),
                },
            )
        )


def test_existing_rollback_canonicalization_and_hash_vector_preserved():
    doc_action = _rollback_action()
    doc_canonical = (
        '{"action_id":"act-1","expected":{"from_images":{"payment":'
        '"shoplite:payment-1.5.0"},"from_revision":2,"to_images":{"payment":'
        '"shoplite:payment-1.4.0"},"to_revision":1},"kind":"Deployment",'
        '"name":"payment","namespace":"shop","params":{},"type":"rollback"}'
    )
    doc_vector = "81df38e6b40081f391c79883e5882cb7e4bb6d16b59095ad55b6b1e5511a3996"
    assert canonical_action_json(doc_action) == doc_canonical
    assert compute_action_hash(doc_action) == doc_vector


def test_dry_run_configmap_result_ui_diff_shape():
    expected = ExpectedConfigMap.model_validate(_valid_cm_expected())
    cm_action = _cm_action()
    result = DryRunConfigMapResult(
        ok=True,
        action_id=cm_action["id"],
        action=cm_action,
        action_hash="0" * 64,
        service="order",
        configmap="order-config",
        deployment="order",
        namespace="shop",
        change_event_id=expected.change_event_id,
        key_changes=[
            {
                "key": "PAYMENT_TIMEOUT_MS",
                "current_value": "40",
                "restored_value": "1500",
            }
        ],
        changes=[
            "- PAYMENT_TIMEOUT_MS: 40",
            "+ PAYMENT_TIMEOUT_MS: 1500",
            "  deployment restart required: order",
        ],
        warnings=[
            "Applying this revert will restart Deployment/order to reload restored ConfigMap values."
        ],
        expected=expected.model_dump(),
        restart_required=True,
    )
    ui = result.ui_diff()
    assert ui["action_type"] == "revert_configmap"
    assert ui["resource"] == "ConfigMap/order-config"
    assert ui["service"] == "order"
    assert ui["configmap"] == "order-config"
    assert ui["deployment"] == "order"
    assert ui["namespace"] == "shop"
    assert ui["restart_required"] is True
    assert ui["key_changes"] == [
        {
            "key": "PAYMENT_TIMEOUT_MS",
            "current_value": "40",
            "restored_value": "1500",
        }
    ]
    assert ui["expected"] == expected.model_dump()


# ------------------------------------------------------------------ approval binding


def test_canonical_payload_is_deterministic_across_key_order_and_orm_model():
    changes_ab = [
        {"key": "INVENTORY_TIMEOUT_MS", "from_value": "50", "to_value": "1500"},
        {"key": "PAYMENT_TIMEOUT_MS", "from_value": "40", "to_value": "1500"},
    ]
    changes_ba = list(reversed(changes_ab))
    a1 = _cm_action(
        dry_run_diff={
            "namespace": "evil-ns",  # canonicalization pins namespace to shop
            "warnings": ["restart notice"],
            "expected": _valid_cm_expected(
                change_event_id=str(
                    uuid.UUID("11111111-1111-4111-8111-111111111111")
                ).upper(),
                changes=changes_ba,
            ),
        }
    )
    a2 = _cm_action(
        status="approved",
        risk="high",
        dry_run_diff={
            "namespace": "shop",
            "expected": _valid_cm_expected(changes=changes_ab),
        },
    )
    assert canonical_action_payload(a1) == canonical_action_payload(a2)
    assert canonical_action_json(a1) == canonical_action_json(a2)
    assert compute_action_hash(a1) == compute_action_hash(a2)

    # ORM Action model instance hashes identically too.
    orm_action = Action(
        id=uuid.UUID(a2["id"]),
        incident_id="INC-0001",
        action_id="revert_configmap",
        target="order",
        params={},
        status="dry_run_done",
        risk="medium",
        dry_run_diff=a2["dry_run_diff"],
    )
    assert compute_action_hash(orm_action) == compute_action_hash(a2)

    # Verify canonical binding carries expected type/target/ConfigMap/deployment.
    payload = canonical_action_payload(a2)
    assert payload["type"] == "revert_configmap"
    assert payload["kind"] == "ConfigMap"
    assert payload["name"] == "order-config"
    assert payload["target"] == "order"
    assert payload["namespace"] == "shop"


def test_material_changes_alter_approval_binding_hash():
    base_action = _cm_action()
    base_hash = compute_action_hash(base_action)

    mutations = [
        # 1) Restored value changed
        {
            "changes": [
                {"key": "PAYMENT_TIMEOUT_MS", "from_value": "40", "to_value": "2000"}
            ]
        },
        # 2) Current recorded value changed
        {
            "changes": [
                {"key": "PAYMENT_TIMEOUT_MS", "from_value": "50", "to_value": "1500"}
            ]
        },
        # 3) ConfigMap UID changed (recreated)
        {"configmap_uid": "cm-uid-order-2"},
        # 4) ConfigMap resourceVersion changed
        {"configmap_resource_version": "43"},
        # 5) Historical event ID changed
        {"change_event_id": "22222222-2222-4222-8222-222222222222"},
        # 6) Associated Deployment state changed
        {"deployment_uid": "dep-uid-order-2"},
        {"deployment_generation": 3},
        {"deployment_revision": 3},
    ]
    hashes = {base_hash}
    for mut in mutations:
        mutated = _cm_action(
            dry_run_diff={"namespace": "shop", "expected": _valid_cm_expected(**mut)}
        )
        mut_hash = compute_action_hash(mutated)
        assert mut_hash not in hashes, f"collision for mutation {mut}"
        hashes.add(mut_hash)

    # Target/ConfigMap identity change produces different hash too.
    payment_action = _cm_action(
        target="payment",
        dry_run_diff={
            "namespace": "shop",
            "expected": _valid_cm_expected(
                service="payment", configmap="payment-config", deployment="payment"
            ),
        },
    )
    assert compute_action_hash(payment_action) not in hashes
    assert hashlib.sha256(canonical_action_json(base_action).encode()).hexdigest() == base_hash
