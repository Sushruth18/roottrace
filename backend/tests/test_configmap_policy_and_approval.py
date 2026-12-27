"""Phase E tests for revert_configmap policy, eligibility, reason_gone, and approval."""

from __future__ import annotations

import copy
import threading
import uuid
from datetime import UTC, datetime, timedelta
from types import MappingProxyType

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.actions import catalog as catalog_mod
from app.actions import policy as policy_mod
from app.actions.catalog import (
    ACTION_CATALOG,
    CONFIGMAP_NAME_BY_TARGET,
    ActionCatalogEntry,
)
from app.actions.hashing import MissingExpectedStateError, compute_action_hash
from app.actions.policy import HypothesisContext, evaluate_policy
from app.actions.reason import reason_gone
from app.actions.service import (
    ActionHashMismatchError,
    ActionReasonGoneError,
    ActionValidationError,
    ApprovalTokenUnavailableError,
    InvalidActionTransitionError,
    PolicyDeniedError,
    approve_action,
    cancel_action,
    get_action,
    queue_dry_run_action,
    queue_execute_action,
)
from app.api.deps import get_current_user
from app.db.models import (
    Action,
    Approval,
    AuditLog,
    ChangeEvent,
    ConsideredChange,
    EvidenceItem,
    Hypothesis,
    HypothesisEvidence,
    Incident,
    Investigation,
    Job,
    Review,
    User,
)
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.main import create_app
from app.workers.handlers import (
    Registry,
    dry_run_action_handler,
    execute_action_handler,
)
from app.workers.loop import claim_job, run_job
from executor.audit import DbAuditSink
from executor.service import Executor
from executor.tests.fakes import SERVICES, FakeKube
from pydantic import SecretStr

def current_utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp rounded to whole seconds."""
    return datetime.now(UTC).replace(microsecond=0)


@pytest.fixture
def enabled_configmap_catalog(monkeypatch):
    """Enable revert_configmap only inside isolated Phase E policy/approval tests."""
    custom = MappingProxyType(
        {
            name: (
                ActionCatalogEntry(
                    action_id=entry.action_id,
                    description=entry.description,
                    supported=True,
                    allowed_targets=entry.allowed_targets,
                    configmap_names=entry.configmap_names,
                    params_schema=entry.params_schema,
                    default_risk=entry.default_risk,
                    k8s_resource=entry.k8s_resource,
                )
                if name == "revert_configmap"
                else entry
            )
            for name, entry in ACTION_CATALOG.items()
        }
    )
    monkeypatch.setattr(catalog_mod, "ACTION_CATALOG", custom)
    monkeypatch.setattr(policy_mod, "ACTION_CATALOG", custom)
    monkeypatch.setitem(evaluate_policy.__kwdefaults__, "catalog", custom)
    return custom


def _expected_for(
    *,
    service: str = "order",
    change_event_id: str = "11111111-1111-4111-8111-111111111111",
    cm_uid: str | None = None,
    cm_rv: str = "42",
    from_val: str = "40",
    to_val: str = "1500",
    dep_uid: str | None = None,
    dep_gen: int = 2,
    dep_rev: int = 2,
    restart_required: bool = True,
) -> dict:
    cm_name = CONFIGMAP_NAME_BY_TARGET[service]
    return {
        "service": service,
        "configmap": cm_name,
        "namespace": "shop",
        "change_event_id": change_event_id,
        "configmap_uid": cm_uid or f"cm-uid-{service}-1",
        "configmap_resource_version": cm_rv,
        "changes": [
            {
                "key": "PAYMENT_TIMEOUT_MS",
                "from_value": from_val,
                "to_value": to_val,
            }
        ],
        "deployment": service,
        "deployment_uid": dep_uid or f"dep-uid-{service}-1",
        "deployment_generation": dep_gen,
        "deployment_revision": dep_rev,
        "restart_required": restart_required,
    }


def _ui_diff_for(service: str = "order", **expected_overrides) -> dict:
    expected = _expected_for(service=service, **expected_overrides)
    cm_name = expected["configmap"]
    return {
        "action_type": "revert_configmap",
        "resource": f"ConfigMap/{cm_name}",
        "namespace": "shop",
        "service": service,
        "configmap": cm_name,
        "deployment": service,
        "change_event_id": expected["change_event_id"],
        "restart_required": expected["restart_required"],
        "dry_run_server_side": "passed",
        "key_changes": [
            {
                "key": "PAYMENT_TIMEOUT_MS",
                "current_value": expected["changes"][0]["from_value"],
                "restored_value": expected["changes"][0]["to_value"],
            }
        ],
        "changes": [
            f"- PAYMENT_TIMEOUT_MS: {expected['changes'][0]['from_value']}",
            f"+ PAYMENT_TIMEOUT_MS: {expected['changes'][0]['to_value']}",
            f"  deployment restart required: {service}",
        ],
        "warnings": [
            f"Applying this revert will restart Deployment/{service} so pods reload restored ConfigMap values."
        ],
        "expected": expected,
    }


def _seed_configmap_world(
    sessions,
    make_settings,
    *,
    service: str = "order",
    hyp_category: str = "config_error",
    hyp_status: str = "evidence_verified",
    cite_change: bool = True,
    with_dry_run_done: bool = False,
    kube: FakeKube | None = None,
    now: datetime | None = None,
):
    settings = make_settings(auto_investigate=False)
    cm_name = CONFIGMAP_NAME_BY_TARGET.get(service, f"{service}-config")
    event_id = uuid.uuid4()
    with sessions.begin() as session:
        if now is not None:
            base_now = now.astimezone(UTC).replace(microsecond=0)
        else:
            db_now = session.scalar(select(func.now()))
            base_now = (
                db_now if isinstance(db_now, datetime) else current_utc_now()
            ).astimezone(UTC).replace(microsecond=0)
        seed_services(session)
        approver = User(
            username=f"approver-{uuid.uuid4().hex[:6]}",
            role="approver",
            display_name="Alice Approver",
            is_active=True,
        )
        responder = User(
            username=f"responder-{uuid.uuid4().hex[:6]}",
            role="responder",
            display_name="Bob Responder",
            is_active=True,
        )
        viewer = User(
            username=f"viewer-{uuid.uuid4().hex[:6]}",
            role="viewer",
            display_name="Cara Viewer",
            is_active=True,
        )
        session.add_all([approver, responder, viewer])
        incident = ingest_alert(
            session,
            AlertIn(
                name="HighErrorRate",
                service=service if service in SERVICES else "order",
                severity="critical",
                source="prometheus",
                starts_at=base_now,
            ),
            settings=settings,
            now=base_now,
        ).incident
        incident.status = "diagnosed"
        inv = Investigation(
            incident_id=incident.id,
            status="done",
            mode="live",
            trigger="manual",
            created_at=base_now - timedelta(minutes=2),
            finished_at=base_now - timedelta(minutes=1),
        )
        session.add(inv)
        session.flush()
        hyp = Hypothesis(
            investigation_id=inv.id,
            rank=1,
            service=service,
            category=hyp_category,
            mechanism="ConfigMap edit broke timeout",
            status=hyp_status,
        )
        session.add(hyp)
        session.flush()

        session.add(
            ChangeEvent(
                id=event_id,
                service=service,
                kind="configmap",
                at=base_now - timedelta(minutes=4),
                namespace="shop",
                object_kind="ConfigMap",
                object_name=cm_name,
                old={"data": {"PAYMENT_TIMEOUT_MS": "1500", "LOG_LEVEL": "INFO"}},
                new={
                    "data": {"PAYMENT_TIMEOUT_MS": "40", "LOG_LEVEL": "INFO"},
                    "changed_keys": ["PAYMENT_TIMEOUT_MS"],
                    "uid": f"cm-uid-{service}-1",
                    "resource_version": "42",
                },
            )
        )
        session.add(
            EvidenceItem(
                investigation_id=inv.id,
                id="E-C-001",
                type="change",
                service=service,
                ts_start=base_now - timedelta(minutes=4),
                ts_end=base_now - timedelta(minutes=4),
                summary={"data": {"kind": "configmap", "object": f"ConfigMap/{cm_name}"}},
                query="change_events",
            )
        )
        session.flush()
        session.add(
            ConsideredChange(
                investigation_id=inv.id,
                change_event_id=event_id,
                verdict="likely_causal",
                reason="Timeout edited",
                evidence_id="E-C-001",
            )
        )
        if cite_change:
            session.add(
                HypothesisEvidence(
                    hypothesis_id=hyp.id,
                    investigation_id=inv.id,
                    evidence_id="E-C-001",
                    relation="supports",
                    claim="ConfigMap change broke timeout",
                    verification="verified",
                )
            )
        action = Action(
            incident_id=incident.id,
            investigation_id=inv.id,
            hypothesis_id=hyp.id,
            action_id="revert_configmap",
            target=service,
            params={},
            risk="medium",
            status="proposed",
        )
        if with_dry_run_done:
            ui_diff = _ui_diff_for(service=service, change_event_id=str(event_id))
            action.dry_run_diff = ui_diff
            action.status = "dry_run_done"
        session.add(action)
        session.flush()
        if with_dry_run_done:
            action.action_hash = compute_action_hash(action)
        return {
            "settings": settings,
            "approver": approver,
            "responder": responder,
            "viewer": viewer,
            "incident_id": incident.id,
            "investigation_id": inv.id,
            "hypothesis_id": hyp.id,
            "action_id": action.id,
            "event_id": event_id,
            "kube": kube or FakeKube(),
            "now": base_now,
        }


# ------------------------------------------------------------------ catalog & policy


def test_production_catalog_enables_revert_configmap_while_unsupported_stay_disabled():
    assert ACTION_CATALOG["revert_configmap"].supported is True
    assert ACTION_CATALOG["rollback_deployment"].supported is True
    assert ACTION_CATALOG["restart_deployment"].supported is False
    assert ACTION_CATALOG["scale_deployment"].supported is False
    assert (
        evaluate_policy(
            action_id="revert_configmap", target="order", params={}
        ).allowed
        is True
    )
    assert (
        evaluate_policy(
            action_id="restart_deployment", target="order", params={}
        ).rule
        == "unsupported_action"
    )


def test_enabled_configmap_catalog_fixture_is_isolated(enabled_configmap_catalog):
    assert (
        evaluate_policy(
            action_id="revert_configmap", target="order", params={}
        ).allowed
        is True
    )
    assert (
        evaluate_policy(
            action_id="restart_deployment", target="order", params={}
        ).rule
        == "unsupported_action"
    )
    assert (
        evaluate_policy(
            action_id="rollback_deployment", target="payment", params={}
        ).allowed
        is True
    )


def test_policy_allows_all_four_configmap_targets_and_rejects_disallowed(
    enabled_configmap_catalog,
):
    for target in ("order", "catalog", "payment", "inventory"):
        decision = evaluate_policy(
            action_id="revert_configmap",
            target=target,
            params={},
            hypothesis=HypothesisContext(
                id=uuid.uuid4(),
                service=target,
                status="evidence_verified",
                category="config_error",
            ),
            catalog=enabled_configmap_catalog,
        )
        assert decision.allowed is True, decision.reason

    for bad_target, expected_rule in (
        ("postgres", "rbac_protected_target"),
        ("gateway", "target_not_allowed"),
        ("auth", "target_not_allowed"),
        ("nosuch", "target_not_allowed"),
    ):
        denied = evaluate_policy(
            action_id="revert_configmap",
            target=bad_target,
            params={},
            catalog=enabled_configmap_catalog,
        )
        assert denied.allowed is False
        assert denied.rule == expected_rule

    assert (
        evaluate_policy(
            action_id="revert_configmap",
            target="order",
            params={"configmap": "order-config"},
            catalog=enabled_configmap_catalog,
        ).rule
        == "invalid_params"
    )
    assert (
        evaluate_policy(
            action_id="restart_deployment",
            target="order",
            params={},
            catalog=enabled_configmap_catalog,
        ).rule
        == "unsupported_action"
    )
    assert (
        evaluate_policy(
            action_id="rollback_deployment",
            target="payment",
            params={},
            hypothesis=HypothesisContext(
                id=uuid.uuid4(),
                service="payment",
                status="evidence_verified",
                category="deployment_regression",
            ),
            catalog=enabled_configmap_catalog,
        ).allowed
        is True
    )


def test_policy_rejects_incompatible_category_and_corrected_category(
    enabled_configmap_catalog,
):
    bad_cat = evaluate_policy(
        action_id="revert_configmap",
        target="order",
        params={},
        hypothesis=HypothesisContext(
            id=uuid.uuid4(),
            service="order",
            status="evidence_verified",
            category="memory_exhaustion",
        ),
        catalog=enabled_configmap_catalog,
    )
    assert bad_cat.allowed is False
    assert "category" in bad_cat.rule

    bad_corrected = evaluate_policy(
        action_id="revert_configmap",
        target="order",
        params={},
        hypothesis=HypothesisContext(
            id=uuid.uuid4(),
            service="order",
            status="human_corrected",
            category="config_error",
            corrected_service="order",
            corrected_category="cpu_saturation",
        ),
        catalog=enabled_configmap_catalog,
    )
    assert bad_corrected.allowed is False
    assert "category" in bad_corrected.rule


@pytest.mark.parametrize(
    ("hyp_kwargs", "expected_allowed", "expected_rule"),
    [
        # 1) Missing original category refused
        (
            {"status": "evidence_verified", "category": None},
            False,
            "hypothesis_category_missing",
        ),
        # 2) Incompatible original category refused
        (
            {"status": "evidence_verified", "category": "memory_exhaustion"},
            False,
            "hypothesis_category_incompatible",
        ),
        # 3) Valid config_error category allowed
        (
            {"status": "evidence_verified", "category": "config_error"},
            True,
            "allowed",
        ),
        # 4) Human-corrected incompatible category refused
        (
            {
                "status": "human_corrected",
                "category": "config_error",
                "corrected_service": "order",
                "corrected_category": "database_slow_query",
            },
            False,
            "hypothesis_category_incompatible",
        ),
        # 5) Human-corrected valid config_error category allowed
        (
            {
                "status": "human_corrected",
                "category": "unknown",
                "corrected_service": "order",
                "corrected_category": "config_error",
            },
            True,
            "allowed",
        ),
        # 6) Unresolved effective category after correction refused (no fallback to original)
        (
            {
                "status": "human_corrected",
                "category": "config_error",
                "corrected_service": "order",
                "corrected_category": None,
            },
            False,
            "hypothesis_category_missing",
        ),
    ],
)
def test_policy_requires_resolved_config_error_category_for_revert_configmap(
    enabled_configmap_catalog, hyp_kwargs, expected_allowed, expected_rule
):
    decision = evaluate_policy(
        action_id="revert_configmap",
        target="order",
        params={},
        hypothesis=HypothesisContext(
            id=uuid.uuid4(),
            service="order",
            **hyp_kwargs,
        ),
        catalog=enabled_configmap_catalog,
    )
    assert decision.allowed is expected_allowed
    assert decision.rule == expected_rule


# ------------------------------------------------------------------ eligibility & reason_gone


@pytest.mark.parametrize(
    "case",
    ["uncited", "rejected_hypothesis", "resolved_incident", "newer_investigation"],
)
def test_dry_run_queue_refuses_invalid_or_stale_configmap_actions(
    sessions, make_settings, enabled_configmap_catalog, case
):
    if case == "uncited":
        ctx = _seed_configmap_world(sessions, make_settings, cite_change=False)
        with sessions.begin() as session:
            with pytest.raises(ActionReasonGoneError) as exc_info:
                queue_dry_run_action(
                    session,
                    ctx["action_id"],
                    user=ctx["responder"],
                    settings=ctx["settings"],
                )
            assert exc_info.value.rule == "config_change_missing"
        expected_status = "blocked"
    elif case == "rejected_hypothesis":
        ctx = _seed_configmap_world(
            sessions, make_settings, hyp_status="human_rejected"
        )
        with sessions.begin() as session:
            with pytest.raises(PolicyDeniedError) as pol_exc:
                queue_dry_run_action(
                    session,
                    ctx["action_id"],
                    user=ctx["responder"],
                    settings=ctx["settings"],
                )
            assert pol_exc.value.decision.rule == "hypothesis_status_denied"
            assert "human_rejected" in str(pol_exc.value)
        expected_status = "proposed"
    elif case == "resolved_incident":
        ctx = _seed_configmap_world(sessions, make_settings)
        with sessions.begin() as session:
            inc = session.get(Incident, ctx["incident_id"])
            assert inc is not None
            inc.status = "resolved"
        with sessions.begin() as session:
            with pytest.raises(ActionReasonGoneError) as res_exc:
                queue_dry_run_action(
                    session,
                    ctx["action_id"],
                    user=ctx["responder"],
                    settings=ctx["settings"],
                )
            assert res_exc.value.rule == "incident_resolved"
        expected_status = "blocked"
    else:
        ctx = _seed_configmap_world(sessions, make_settings)
        with sessions.begin() as session:
            newer_inv = Investigation(
                incident_id=ctx["incident_id"],
                status="done",
                mode="live",
                trigger="manual",
                created_at=ctx["now"],
                finished_at=ctx["now"] + timedelta(seconds=30),
            )
            session.add(newer_inv)
            session.flush()
            session.add(
                Hypothesis(
                    investigation_id=newer_inv.id,
                    rank=1,
                    service="payment",
                    category="deployment_regression",
                    mechanism="Different root cause",
                    status="evidence_verified",
                )
            )
        with sessions.begin() as session:
            with pytest.raises(ActionReasonGoneError) as newer_exc:
                queue_dry_run_action(
                    session,
                    ctx["action_id"],
                    user=ctx["responder"],
                    settings=ctx["settings"],
                )
            assert newer_exc.value.rule
        expected_status = "blocked"

    with sessions() as session:
        assert session.scalars(select(Job)).all() == []
        row = session.get(Action, ctx["action_id"])
        assert row is not None
        assert row.status == expected_status
        assert row.patch_sent_at is None
        assert row.restart_sent_at is None
        assert ctx["kube"].configmap_patches == []
        assert ctx["kube"].real_patches == []


@pytest.mark.parametrize(
    ("events_to_add", "expected_rule"),
    [
        # 1) Only subsequent ConfigMap modification -> config_value_changed
        (
            [
                {
                    "kind": "configmap",
                    "object_kind": "ConfigMap",
                    "object_name": "order-config",
                    "old": {"data": {"PAYMENT_TIMEOUT_MS": "40"}},
                    "new": {
                        "data": {"PAYMENT_TIMEOUT_MS": "80"},
                        "changed_keys": ["PAYMENT_TIMEOUT_MS"],
                    },
                }
            ],
            "config_value_changed",
        ),
        # 2) Only subsequent Deployment rollout -> service_changed
        (
            [
                {
                    "kind": "rollout",
                    "object_kind": "Deployment",
                    "object_name": "order",
                    "old": {"images": {"order": "shoplite:order-1.4.0"}},
                    "new": {"images": {"order": "shoplite:order-1.5.0"}},
                }
            ],
            "service_changed",
        ),
        # 3) Only subsequent Deployment restart -> service_changed
        (
            [
                {
                    "kind": "restart",
                    "object_kind": "Deployment",
                    "object_name": "order",
                    "old": {"restarted_at": None},
                    "new": {"restarted_at": "__NOW__"},
                }
            ],
            "service_changed",
        ),
        # 4) Both ConfigMap and Deployment changes -> deterministic precedence: configmap check runs first
        (
            [
                {
                    "kind": "configmap",
                    "object_kind": "ConfigMap",
                    "object_name": "order-config",
                    "old": {"data": {"PAYMENT_TIMEOUT_MS": "40"}},
                    "new": {
                        "data": {"PAYMENT_TIMEOUT_MS": "80"},
                        "changed_keys": ["PAYMENT_TIMEOUT_MS"],
                    },
                },
                {
                    "kind": "rollout",
                    "object_kind": "Deployment",
                    "object_name": "order",
                    "old": {"images": {"order": "shoplite:order-1.4.0"}},
                    "new": {"images": {"order": "shoplite:order-1.5.0"}},
                },
            ],
            "config_value_changed",
        ),
    ],
)
def test_reason_gone_detects_configmap_and_deployment_changes_after_investigation(
    sessions, make_settings, enabled_configmap_catalog, events_to_add, expected_rule
):
    ctx = _seed_configmap_world(sessions, make_settings, with_dry_run_done=True)
    now_iso = ctx["now"].strftime("%Y-%m-%dT%H:%M:%SZ")
    with sessions.begin() as session:
        for ev in events_to_add:
            new_payload = dict(ev["new"])
            if new_payload.get("restarted_at") == "__NOW__":
                new_payload["restarted_at"] = now_iso
            session.add(
                ChangeEvent(
                    id=uuid.uuid4(),
                    service="order",
                    kind=ev["kind"],
                    at=ctx["now"],  # after investigation.created_at (base_now - 2m)
                    namespace="shop",
                    object_kind=ev["object_kind"],
                    object_name=ev["object_name"],
                    old=ev["old"],
                    new=new_payload,
                )
            )
    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        gone = reason_gone(session, action)
        assert gone is not None
        assert gone.rule == expected_rule


def test_human_corrected_service_or_category_invalidating_action_is_refused(
    sessions, make_settings, enabled_configmap_catalog
):
    ctx = _seed_configmap_world(sessions, make_settings, with_dry_run_done=True)
    with sessions.begin() as session:
        hyp = session.get(Hypothesis, ctx["hypothesis_id"])
        hyp.status = "human_corrected"
        session.add(
            Review(
                hypothesis_id=hyp.id,
                user_id=ctx["approver"].id,
                verdict="correct",
                corrected_service="payment",
                corrected_category="deployment_regression",
                note="Actually payment deployment",
            )
        )
    with sessions.begin() as session:
        with pytest.raises(ActionReasonGoneError):
            approve_action(
                session,
                ctx["action_id"],
                typed_target="order",
                user=ctx["approver"],
                settings=ctx["settings"],
                now=ctx["now"],
            )


# ------------------------------------------------------------------ typed approval & binding


def test_typed_approval_requires_exact_service_name_and_exposes_configmap_separately(
    sessions, make_settings, enabled_configmap_catalog
):
    ctx = _seed_configmap_world(sessions, make_settings, with_dry_run_done=True)
    app = create_app(ctx["settings"])

    # Unauthorized roles refused (403)
    for bad_user in (ctx["viewer"], ctx["responder"]):
        app.dependency_overrides[get_current_user] = lambda u=bad_user: u
        with TestClient(app) as client:
            resp = client.post(
                f"/api/actions/{ctx['action_id']}/approve",
                json={"typed_target": "order"},
            )
            assert resp.status_code == 403

    app.dependency_overrides[get_current_user] = lambda: ctx["approver"]
    with TestClient(app) as client:
        # ConfigMap name entered instead of service name must be refused
        for wrong_target in ("order-config", "payment", "Order", "", "   "):
            resp = client.post(
                f"/api/actions/{ctx['action_id']}/approve",
                json={"typed_target": wrong_target},
            )
            assert resp.status_code in (400, 422), wrong_target

        # ActionOut exposes ConfigMap name separately in dry_run_diff while target is service name
        action_resp = client.get(f"/api/actions/{ctx['action_id']}")
        assert action_resp.status_code == 200
        body = action_resp.json()
        assert body["target"] == "order"
        assert body["dry_run_diff"]["configmap"] == "order-config"
        assert body["dry_run_diff"]["restart_required"] is True

        # Exact service name accepted
        ok_resp = client.post(
            f"/api/actions/{ctx['action_id']}/approve",
            json={"typed_target": "order", "reason": "Revert timeout to 1500ms"},
        )
        assert ok_resp.status_code == 200, ok_resp.text
        assert "approval_token" not in ok_resp.text

    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "approved"
        assert row.patch_sent_at is None
        assert row.restart_sent_at is None
        assert row.approval_token is not None


def test_approval_rejects_missing_dry_run_tampered_plan_and_expired_token(
    sessions, make_settings, enabled_configmap_catalog
):
    # 1) Approval without dry run refused
    ctx_no_dry = _seed_configmap_world(
        sessions, make_settings, with_dry_run_done=False
    )
    with sessions.begin() as session:
        with pytest.raises(InvalidActionTransitionError):
            approve_action(
                session,
                ctx_no_dry["action_id"],
                typed_target="order",
                user=ctx_no_dry["approver"],
                settings=ctx_no_dry["settings"],
                now=ctx_no_dry["now"],
            )

    # 2) Tampered restoration value invalidates action hash
    ctx_tamper = _seed_configmap_world(
        sessions, make_settings, with_dry_run_done=True
    )
    with sessions.begin() as session:
        row = session.get(Action, ctx_tamper["action_id"])
        tampered = copy.deepcopy(row.dry_run_diff)
        tampered["expected"]["changes"][0]["to_value"] = "9999"
        row.dry_run_diff = tampered
    with sessions.begin() as session:
        with pytest.raises(ActionHashMismatchError):
            approve_action(
                session,
                ctx_tamper["action_id"],
                typed_target="order",
                user=ctx_tamper["approver"],
                settings=ctx_tamper["settings"],
                now=ctx_tamper["now"],
            )

    # 3) Missing restart_required=True or malformed expected refused cleanly
    ctx_no_restart = _seed_configmap_world(
        sessions, make_settings, with_dry_run_done=True
    )
    with sessions.begin() as session:
        row = session.get(Action, ctx_no_restart["action_id"])
        bad_diff = copy.deepcopy(row.dry_run_diff)
        bad_diff["expected"]["restart_required"] = False
        row.dry_run_diff = bad_diff
    with sessions.begin() as session:
        with pytest.raises(MissingExpectedStateError):
            approve_action(
                session,
                ctx_no_restart["action_id"],
                typed_target="order",
                user=ctx_no_restart["approver"],
                settings=ctx_no_restart["settings"],
                now=ctx_no_restart["now"],
            )

    # 4) Expired approval refused at execute queue time with ApprovalTokenUnavailableError
    ctx_exp = _seed_configmap_world(
        sessions, make_settings, with_dry_run_done=True
    )
    with sessions.begin() as session:
        approve_action(
            session,
            ctx_exp["action_id"],
            typed_target="order",
            user=ctx_exp["approver"],
            settings=ctx_exp["settings"],
            now=ctx_exp["now"] - timedelta(hours=2),
        )
    with sessions.begin() as session:
        with pytest.raises(ApprovalTokenUnavailableError) as exp_exc:
            queue_execute_action(
                session,
                ctx_exp["action_id"],
                user=ctx_exp["approver"],
                settings=ctx_exp["settings"],
                now=ctx_exp["now"],
            )
        assert "expired" in str(exp_exc.value).lower()
    with sessions() as session:
        row = session.get(Action, ctx_exp["action_id"])
        assert row.status == "approved"
        assert row.patch_sent_at is None
        assert row.restart_sent_at is None
        assert session.scalars(select(Job)).all() == []
        assert len(session.scalars(select(Approval)).all()) == 1


# ------------------------------------------------------------------ concurrency & Phase F guard


def test_concurrent_approval_and_post_approval_invalidation_and_phase_d_guard(
    sessions, make_settings, enabled_configmap_catalog
):
    # 1) Concurrent approval race: exactly 1 succeeds, second rejected
    ctx = _seed_configmap_world(sessions, make_settings, with_dry_run_done=True)
    barrier = threading.Barrier(2)
    results: list[str] = []
    errors: list[BaseException] = []

    def try_approve() -> None:
        barrier.wait()
        try:
            with sessions.begin() as session:
                approve_action(
                    session,
                    ctx["action_id"],
                    typed_target="order",
                    user=ctx["approver"],
                    settings=ctx["settings"],
                    now=ctx["now"],
                )
            results.append("ok")
        except InvalidActionTransitionError:
            results.append("conflict")
        except BaseException as exc:  # noqa: BLE001 - surface unexpected thread failures
            errors.append(exc)

    t1 = threading.Thread(target=try_approve)
    t2 = threading.Thread(target=try_approve)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert not errors, f"unexpected worker thread error(s): {errors!r}"
    assert sorted(results) == ["conflict", "ok"]

    # Repeated execution requests: first claims token & queues, second fails;
    # worker execution runs against live DB/executor clock with fresh relative approval.
    with sessions.begin() as session:
        queue_execute_action(
            session,
            ctx["action_id"],
            user=ctx["approver"],
            settings=ctx["settings"],
            now=ctx["now"],
        )
    with sessions.begin() as session:
        with pytest.raises(InvalidActionTransitionError):
            queue_execute_action(
                session,
                ctx["action_id"],
                user=ctx["approver"],
                settings=ctx["settings"],
                now=ctx["now"],
            )

    kube = FakeKube()
    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    registry = Registry()
    registry.add(
        "execute_action", execute_action_handler(ctx["settings"], lambda: executor)
    )
    job = claim_job(sessions, "test:phase-e")
    assert job is not None and job.kind == "execute_action"
    run_job(sessions, job, ctx["settings"], registry)

    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "executed"
        assert row.result["outcome"] == "succeeded"
        assert row.result["configmap_restored"] is True
        assert row.result["restart_confirmed"] is True
        assert row.patch_sent_at is not None
        assert row.restart_sent_at is not None
        assert kube.configmaps["order-config"]["data"]["PAYMENT_TIMEOUT_MS"] == "1500"
        assert len(kube.real_patches) == 1

    # 2) Approval followed by cancellation refuses execution
    ctx_cancel = _seed_configmap_world(
        sessions, make_settings, with_dry_run_done=True
    )
    with sessions.begin() as session:
        approve_action(
            session,
            ctx_cancel["action_id"],
            typed_target="order",
            user=ctx_cancel["approver"],
            settings=ctx_cancel["settings"],
            now=ctx_cancel["now"],
        )
    with sessions.begin() as session:
        cancel_action(
            session,
            ctx_cancel["action_id"],
            reason="Operator handled manually",
            user=ctx_cancel["responder"],
        )
    with sessions.begin() as session:
        with pytest.raises(InvalidActionTransitionError):
            queue_execute_action(
                session,
                ctx_cancel["action_id"],
                user=ctx_cancel["approver"],
                settings=ctx_cancel["settings"],
                now=ctx_cancel["now"],
            )

    # 3) Approval followed by hypothesis rejection refuses execution
    ctx_rej = _seed_configmap_world(sessions, make_settings, with_dry_run_done=True)
    with sessions.begin() as session:
        approve_action(
            session,
            ctx_rej["action_id"],
            typed_target="order",
            user=ctx_rej["approver"],
            settings=ctx_rej["settings"],
            now=ctx_rej["now"],
        )
    with sessions.begin() as session:
        hyp = session.get(Hypothesis, ctx_rej["hypothesis_id"])
        hyp.status = "human_rejected"
    with sessions.begin() as session:
        with pytest.raises(ActionReasonGoneError):
            queue_execute_action(
                session,
                ctx_rej["action_id"],
                user=ctx_rej["approver"],
                settings=ctx_rej["settings"],
                now=ctx_rej["now"],
            )

    # 4) Audit records persisted cleanly without leaking tokens
    with sessions() as session:
        logs = session.scalars(
            select(AuditLog).where(AuditLog.entity_id == str(ctx["action_id"]))
        ).all()
        assert any(log.event == "action.approved" for log in logs)
        for log in logs:
            assert "approval_token" not in str(log.payload)


def test_duplicate_remediation_distinguishes_verified_uncertain_and_prewrite_failure(
    sessions, make_settings, enabled_configmap_catalog
):
    # Base verified remediation on same change_event_id blocks a new action
    ctx = _seed_configmap_world(sessions, make_settings, with_dry_run_done=True)
    with sessions.begin() as session:
        first = session.get(Action, ctx["action_id"])
        second = Action(
            incident_id=ctx["incident_id"],
            investigation_id=ctx["investigation_id"],
            hypothesis_id=ctx["hypothesis_id"],
            action_id="revert_configmap",
            target="order",
            params={},
            risk="medium",
            status="proposed",
        )
        session.add(second)
        session.flush()
        second_id = second.id

        # 1) Pre-write failure (no sent markers, outcome=refused) does NOT block retry
        first.status = "failed"
        first.result = {"outcome": "refused", "code": "execution_not_enabled"}
        first.patch_sent_at = None
        first.restart_sent_at = None
    with sessions.begin() as session:
        assert reason_gone(session, session.get(Action, second_id)) is None
        assert get_action(session, second_id).still_allowed is True

    # 2) Uncertain / indeterminate with patch_sent_at blocks duplicate remediation
    with sessions.begin() as session:
        first = session.get(Action, ctx["action_id"])
        first.status = "executing"
        first.patch_sent_at = ctx["now"]
        first.result = {"outcome": "indeterminate"}
    with sessions.begin() as session:
        gone_uncertain = reason_gone(session, session.get(Action, second_id))
        assert gone_uncertain is not None
        assert gone_uncertain.rule == "config_remediation_uncertain"

    # 3) Verified remediation blocks duplicate remediation
    with sessions.begin() as session:
        first = session.get(Action, ctx["action_id"])
        first.status = "verified"
        first.result = {"outcome": "succeeded", "configmap_restored": True}
    with sessions.begin() as session:
        gone_verified = reason_gone(session, session.get(Action, second_id))
        assert gone_verified is not None
        assert gone_verified.rule == "config_already_reverted"
        assert get_action(session, second_id).still_allowed is False


def test_dry_run_worker_processes_valid_configmap_and_blocks_stale_on_recheck(
    sessions, make_settings, enabled_configmap_catalog
):
    ctx = _seed_configmap_world(sessions, make_settings, with_dry_run_done=False)
    with sessions.begin() as session:
        queue_dry_run_action(
            session,
            ctx["action_id"],
            user=ctx["responder"],
            settings=ctx["settings"],
            now=ctx["now"],
        )

    kube = ctx["kube"]
    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    registry = Registry()
    registry.add(
        "dry_run_action", dry_run_action_handler(ctx["settings"], lambda: executor)
    )
    job = claim_job(sessions, "test:phase-e-dry")
    assert job is not None and job.kind == "dry_run_action"
    run_job(sessions, job, ctx["settings"], registry)

    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "dry_run_done"
        assert row.action_hash is not None
        assert row.dry_run_diff["configmap"] == "order-config"
        assert row.dry_run_diff["restart_required"] is True
        assert row.patch_sent_at is None
        assert row.restart_sent_at is None
        assert get_action(session, ctx["action_id"]).still_allowed is True
