"""Integration tests for action approve, block, cancel endpoints, audit, and concurrency."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import UTC, datetime

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from app.actions.hashing import compute_action_hash
from app.actions.service import approve_action, block_action, cancel_action
from app.actions.tokens import TokenVerificationError, verify_action_token
from app.api.deps import get_current_user
from app.core import audit, events
from app.db.models import (
    Action,
    Approval,
    AuditLog,
    Hypothesis,
    Investigation,
    Review,
    User,
)
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.main import create_app
from executor.approval import (
    check_token as executor_check_token,
)
from executor.approval import (
    load_key as executor_load_key,
)
from executor.models import Refused

NOW = datetime(2026, 12, 6, 14, 0, 0, tzinfo=UTC)
_UNSET = object()


def _default_dry_run_diff(target: str = "payment") -> dict:
    return {
        "resource": f"Deployment/{target}",
        "namespace": "shop",
        "from_revision": 2,
        "to_revision": 1,
        "expected": {
            "from_revision": 2,
            "from_images": {target: f"shoplite:{target}-1.5.0"},
            "to_revision": 1,
            "to_images": {target: f"shoplite:{target}-1.4.0"},
        },
    }


@pytest.fixture
def app_and_client(make_settings, sessions):
    with sessions.begin() as session:
        seed_services(session)
    settings = make_settings(auto_investigate=False)
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield app, test_client, settings


def _seed_user(
    sessions,
    *,
    username: str,
    role: str,
    display_name: str | None = _UNSET,  # type: ignore[assignment]
    is_active: bool = True,
) -> User:
    resolved_display = (
        f"{role.title()} User" if display_name is _UNSET else display_name
    )
    with sessions.begin() as session:
        user = User(
            username=username,
            role=role,
            display_name=resolved_display,
            is_active=is_active,
        )
        session.add(user)
        session.flush()
        return user


def _seed_action(
    sessions,
    settings,
    *,
    action_id: str = "rollback_deployment",
    target: str = "payment",
    params: dict | None = None,
    status: str = "dry_run_done",
    hyp_status: str = "evidence_verified",
    hyp_service: str | None = None,
    with_hypothesis: bool = True,
    corrected_service: str | None = None,
    dry_run_diff: dict | None = _UNSET,  # type: ignore[assignment]
    action_hash: str | None = None,
) -> tuple[str, str, str | None]:
    hyp_svc = hyp_service or target
    with sessions.begin() as session:
        res = ingest_alert(
            session,
            AlertIn(
                name="HighErrorRate",
                service=hyp_svc if hyp_svc != "postgres" else "order",
                severity="critical",
                source="prometheus",
                starts_at=NOW,
            ),
            settings=settings,
            now=NOW,
        )
        incident_id = res.incident.id

        hyp_id: uuid.UUID | None = None
        if with_hypothesis:
            # Actions seeded into one incident share its one finished investigation: an
            # action of an older investigation can no longer be approved.
            inv = session.scalars(
                select(Investigation).where(Investigation.incident_id == incident_id)
            ).one_or_none()
            if inv is None:
                inv = Investigation(
                    incident_id=incident_id,
                    status="done",
                    mode="live",
                    trigger="manual",
                    started_at=NOW,
                    finished_at=NOW,
                    created_at=NOW,
                )
                session.add(inv)
                session.flush()
            rank = 1 + session.scalar(
                select(func.count()).where(Hypothesis.investigation_id == inv.id)
            )

            hyp = Hypothesis(
                investigation_id=inv.id,
                rank=rank,
                service=hyp_svc,
                category="deployment_regression",
                mechanism="recent rollout caused 5xx spike",
                causality_note="onset matches rollout",
                confirm_by="check version split",
                llm_confidence="high",
                final_score=0.91,
                final_level="high",
                status=hyp_status,
            )
            session.add(hyp)
            session.flush()
            hyp_id = hyp.id

            if corrected_service is not None:
                reviewer = User(
                    username=f"reviewer-{uuid.uuid4().hex[:8]}",
                    role="responder",
                    is_active=True,
                )
                session.add(reviewer)
                session.flush()
                session.add(
                    Review(
                        hypothesis_id=hyp.id,
                        user_id=reviewer.id,
                        verdict="correct",
                        corrected_service=corrected_service,
                        corrected_category="config_error",
                        note="corrected target service",
                    )
                )
                session.flush()

        resolved_diff = (
            _default_dry_run_diff(target) if dry_run_diff is _UNSET else dry_run_diff
        )
        action = Action(
            incident_id=incident_id,
            hypothesis_id=hyp_id,
            action_id=action_id,
            target=target,
            params=dict(params or {}),
            status=status,
            risk="low",
            dry_run_diff=resolved_diff,
            action_hash=action_hash,
            rationale="rollback latest release",
            expected_effect="error rate drops",
        )
        session.add(action)
        session.flush()
        return incident_id, str(action.id), str(hyp_id) if hyp_id else None


def _override_user(app, user: User) -> None:
    app.dependency_overrides[get_current_user] = lambda: user


# ------------------------------------------------------------------ successful approve + token + audit + SSE


def test_approve_action_success_token_audit_and_sse(
    app_and_client, sessions, database_url
):
    app, client, settings = app_and_client
    approver = _seed_user(sessions, username="approver-1", role="approver")
    _override_user(app, approver)
    inc_id, act_id, _ = _seed_action(
        sessions,
        settings,
        status="dry_run_done",
    )

    dsn = (
        make_url(database_url)
        .set(drivername="postgresql")
        .render_as_string(hide_password=False)
    )
    with psycopg.connect(dsn, autocommit=True) as listener:
        listener.execute(f"LISTEN {events.CHANNEL};")

        resp = client.post(
            f"/api/actions/{act_id}/approve",
            json={"typed_target": "payment", "reason": "  verified dry run  "},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()

        notifies = list(listener.notifies(timeout=1.0))
        assert len(notifies) == 1
        ev = json.loads(notifies[0].payload)
        assert ev["incident_id"] == inc_id
        assert ev["event"] == events.ACTION_UPDATED
        assert ev["data"] == {"action_id": act_id, "status": "approved"}

    assert body["action"]["status"] == "approved"
    assert body["action"]["action_hash"] is not None
    assert len(body["action"]["action_hash"]) == 64
    assert "approval_token" not in body
    assert "approval_token" not in body["action"]
    assert "approval_token_expires_at" not in body["action"]
    assert body["approval"]["decision"] == "approve"
    assert body["approval"]["typed_target"] == "payment"
    assert body["approval"]["reason"] == "verified dry run"
    assert body["approval"]["action_hash"] == body["action"]["action_hash"]
    assert body["approval"]["nonce"] is not None
    assert body["approval"]["expires_at"] is not None

    with sessions() as session:
        action_row = session.get(Action, uuid.UUID(act_id))
        assert action_row is not None
        assert action_row.executed_at is None
        assert action_row.result is None
        assert action_row.action_hash == compute_action_hash(action_row)
        token = action_row.approval_token
        assert isinstance(token, str) and "." in token
        assert action_row.approval_token_expires_at is not None
        created_at = datetime.fromisoformat(body["approval"]["created_at"])
        ttl = (action_row.approval_token_expires_at - created_at).total_seconds()
        expected_ttl = settings.approval_ttl_seconds
        assert expected_ttl - 5 <= ttl <= expected_ttl + 5

        claims = verify_action_token(
            token, action_row, hmac_key=settings.approval_hmac_key
        )
        assert claims.nonce == body["approval"]["nonce"]
        assert claims.approver == "Approver User"
        assert claims.user_id == str(approver.id)

        # HTTP approval_token passes SK's executor.approval.check_token directly
        exec_claims = executor_check_token(
            token,
            executor_load_key(settings.approval_hmac_key),
            action_id=str(action_row.id),
            action_hash=compute_action_hash(action_row),
            now=datetime.now(UTC),
        )
        assert exec_claims.approver == "Approver User"
        assert exec_claims.user_id == str(approver.id)
        assert exec_claims.action_id == str(action_row.id)
        assert exec_claims.action_hash == action_row.action_hash
        assert exec_claims.nonce == body["approval"]["nonce"]

        # Tampering with action execution fields invalidates the token in API and executor
        action_row.target = "order"
        with pytest.raises(TokenVerificationError, match="hash"):
            verify_action_token(token, action_row, hmac_key=settings.approval_hmac_key)
        with pytest.raises(Refused) as exc_exec_mut:
            executor_check_token(
                token,
                executor_load_key(settings.approval_hmac_key),
                action_id=str(action_row.id),
                action_hash=compute_action_hash(action_row),
                now=datetime.now(UTC),
            )
        assert exc_exec_mut.value.code == "hash_mismatch"

        approval_row = session.scalars(select(Approval)).one()
        assert approval_row.user_id == approver.id
        assert token not in (approval_row.reason or "")

        audit_row = session.scalars(select(AuditLog)).one()
        assert audit_row.event == "action.approved"
        assert audit_row.actor == "user"
        assert audit_row.actor_user_id == approver.id
        assert audit_row.entity == "action"
        assert audit_row.entity_id == act_id
        assert token not in json.dumps(audit_row.payload)
        assert audit_row.payload["reason_len"] == len("verified dry run")
        assert audit_row.prev_hash == audit.GENESIS_PREV_HASH
        assert audit_row.hash == audit.compute_hash(
            audit_row.prev_hash,
            at=audit_row.at,
            actor=audit_row.actor,
            event=audit_row.event,
            entity=audit_row.entity,
            entity_id=audit_row.entity_id,
            payload=audit_row.payload,
        )


# ------------------------------------------------------------------ authorization & roles


def test_current_user_is_the_approver_when_both_exist(app_and_client, sessions):
    _, client, settings = app_and_client
    _, act_id, _ = _seed_action(sessions, settings, status="dry_run_done")

    _seed_user(sessions, username="first-responder", role="responder")
    with sessions() as session:
        assert get_current_user(session).username == "first-responder"

    _seed_user(sessions, username="later-approver", role="approver")
    with sessions() as session:
        assert get_current_user(session).username == "later-approver"
    r = client.post(f"/api/actions/{act_id}/approve", json={"typed_target": "payment"})
    assert r.status_code == 200, r.text


def test_role_enforcement_across_approve_block_cancel(app_and_client, sessions):
    app, client, settings = app_and_client
    _, act_id, _ = _seed_action(sessions, settings, status="dry_run_done")

    # No active responder/approver in DB (with real get_current_user) -> 503
    r_no_user = client.post(
        f"/api/actions/{act_id}/approve", json={"typed_target": "payment"}
    )
    assert r_no_user.status_code == 503

    viewer = _seed_user(sessions, username="viewer-1", role="viewer")
    responder = _seed_user(sessions, username="responder-1", role="responder")

    # Viewer rejected on all three endpoints
    _override_user(app, viewer)
    assert (
        client.post(
            f"/api/actions/{act_id}/approve", json={"typed_target": "payment"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/actions/{act_id}/block", json={"reason": "blocked"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/actions/{act_id}/cancel", json={"reason": "cancelled"}
        ).status_code
        == 403
    )

    # Responder rejected on approve -> 403, allowed on block/cancel
    _override_user(app, responder)
    r_resp_approve = client.post(
        f"/api/actions/{act_id}/approve", json={"typed_target": "payment"}
    )
    assert r_resp_approve.status_code == 403
    assert r_resp_approve.json()["error"]["code"] == "forbidden"

    r_resp_block = client.post(
        f"/api/actions/{act_id}/block", json={"reason": "unsafe timing"}
    )
    assert r_resp_block.status_code == 200
    assert r_resp_block.json()["action"]["status"] == "blocked"


# ------------------------------------------------------------------ 404, 422, 409 validation & state machine


def test_approve_404_422_and_invalid_states(app_and_client, sessions):
    app, client, settings = app_and_client
    approver = _seed_user(sessions, username="approver-1", role="approver")
    _override_user(app, approver)

    # 404 bad/missing UUID
    for bad_id in ("not-a-uuid", "00000000-0000-0000-0000-000000000000"):
        resp = client.post(
            f"/api/actions/{bad_id}/approve", json={"typed_target": "payment"}
        )
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "not_found"

    # Cannot approve from proposed or non-dry_run_done states
    for bad_status in (
        "proposed",
        "approved",
        "blocked",
        "cancelled",
        "executing",
        "executed",
        "failed",
        "verified",
        "verification_failed",
    ):
        _, act_id, _ = _seed_action(sessions, settings, status=bad_status)
        resp = client.post(
            f"/api/actions/{act_id}/approve", json={"typed_target": "payment"}
        )
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "invalid_transition"
        assert resp.json()["error"]["allowed_statuses"] == ["dry_run_done"]

    # 422 typed_target mismatch / blank / bad reason / extra field
    _, dry_id, _ = _seed_action(sessions, settings, status="dry_run_done")
    for payload in (
        {"typed_target": "order"},
        {"typed_target": "   "},
        {"typed_target": "payment", "reason": "x" * 2001},
        {"typed_target": "payment", "reason": "bad\x00char"},
        {"typed_target": "payment", "extra": "nope"},
    ):
        resp = client.post(f"/api/actions/{dry_id}/approve", json=payload)
        assert resp.status_code == 422, (payload, resp.text)
        assert resp.json()["error"]["code"] == "validation_error"

    # Pre-stamped action_hash mismatch -> 409
    _, bad_hash_id, _ = _seed_action(
        sessions, settings, status="dry_run_done", action_hash="f" * 64
    )
    resp_hash = client.post(
        f"/api/actions/{bad_hash_id}/approve", json={"typed_target": "payment"}
    )
    assert resp_hash.status_code == 409
    assert resp_hash.json()["error"]["code"] == "action_hash_mismatch"


def test_approve_policy_denials_and_human_corrected_hypothesis(
    app_and_client, sessions
):
    app, client, settings = app_and_client
    approver = _seed_user(sessions, username="approver-1", role="approver")
    _override_user(app, approver)

    # Unsupported action_id
    _, unsup_act, _ = _seed_action(
        sessions, settings, action_id="restart_deployment", status="dry_run_done"
    )
    r1 = client.post(
        f"/api/actions/{unsup_act}/approve", json={"typed_target": "payment"}
    )
    assert r1.status_code == 409
    assert r1.json()["error"]["code"] == "policy_denied"
    assert r1.json()["error"]["rule"] == "unsupported_action"

    # Protected postgres target
    _, pg_act, _ = _seed_action(
        sessions, settings, target="postgres", status="dry_run_done"
    )
    r2 = client.post(
        f"/api/actions/{pg_act}/approve", json={"typed_target": "postgres"}
    )
    assert r2.status_code == 409
    assert r2.json()["error"]["rule"] == "rbac_protected_target"

    # Disallowed hypothesis statuses
    for h_status in (
        "proposed",
        "unsupported",
        "human_rejected",
        "remediation_inconclusive",
        "confirmed_by_remediation",
    ):
        _, act_id, _ = _seed_action(
            sessions, settings, status="dry_run_done", hyp_status=h_status
        )
        resp = client.post(
            f"/api/actions/{act_id}/approve", json={"typed_target": "payment"}
        )
        assert resp.status_code == 409
        assert resp.json()["error"]["rule"] == "hypothesis_status_denied"

    # human_corrected without Review -> denied
    _, no_rev_id, _ = _seed_action(
        sessions,
        settings,
        status="dry_run_done",
        hyp_status="human_corrected",
        corrected_service=None,
    )
    r_no_rev = client.post(
        f"/api/actions/{no_rev_id}/approve", json={"typed_target": "payment"}
    )
    assert r_no_rev.status_code == 409
    assert r_no_rev.json()["error"]["rule"] == "hypothesis_review_missing"

    # human_corrected mismatching Review.corrected_service -> denied
    _, corr_mismatch_id, _ = _seed_action(
        sessions,
        settings,
        target="payment",
        hyp_service="payment",
        status="dry_run_done",
        hyp_status="human_corrected",
        corrected_service="order",
    )
    r_mismatch = client.post(
        f"/api/actions/{corr_mismatch_id}/approve", json={"typed_target": "payment"}
    )
    assert r_mismatch.status_code == 409
    assert r_mismatch.json()["error"]["rule"] == "hypothesis_target_mismatch"

    # human_corrected matching Review.corrected_service -> allowed
    _, corr_ok_id, _ = _seed_action(
        sessions,
        settings,
        target="order",
        hyp_service="payment",
        status="dry_run_done",
        hyp_status="human_corrected",
        corrected_service="order",
    )
    r_ok = client.post(
        f"/api/actions/{corr_ok_id}/approve", json={"typed_target": "order"}
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["action"]["status"] == "approved"


# ------------------------------------------------------------------ block & cancel workflows


def test_block_and_cancel_workflows_and_token_invalidation(app_and_client, sessions):
    app, client, settings = app_and_client
    approver = _seed_user(sessions, username="approver-1", role="approver")
    responder = _seed_user(sessions, username="responder-1", role="responder")

    # Block from proposed, then approve fails
    _override_user(app, responder)
    _, prop_id, _ = _seed_action(sessions, settings, status="proposed")
    r_blk = client.post(
        f"/api/actions/{prop_id}/block", json={"reason": "change freeze"}
    )
    assert r_blk.status_code == 200
    assert r_blk.json()["action"]["status"] == "blocked"
    assert r_blk.json()["approval"]["decision"] == "block"

    _override_user(app, approver)
    assert (
        client.post(
            f"/api/actions/{prop_id}/approve", json={"typed_target": "payment"}
        ).status_code
        == 409
    )

    # Cancel from proposed and dry_run_done
    _override_user(app, responder)
    for start_status in ("proposed", "dry_run_done"):
        _, act_id, _ = _seed_action(sessions, settings, status=start_status)
        r_can = client.post(
            f"/api/actions/{act_id}/cancel", json={"reason": "no longer needed"}
        )
        assert r_can.status_code == 200
        assert r_can.json()["action"]["status"] == "cancelled"

    # Cancel an approved action -> token cleared from DB & old token rejected
    _override_user(app, approver)
    _, dry_id, _ = _seed_action(sessions, settings, status="dry_run_done")
    r_app = client.post(
        f"/api/actions/{dry_id}/approve", json={"typed_target": "payment"}
    )
    assert r_app.status_code == 200
    assert "approval_token" not in r_app.json()
    with sessions() as session:
        approved_row = session.get(Action, uuid.UUID(dry_id))
        assert approved_row is not None
        issued_token = approved_row.approval_token
        assert isinstance(issued_token, str) and "." in issued_token

    _override_user(app, responder)
    r_can_app = client.post(
        f"/api/actions/{dry_id}/cancel", json={"reason": "traffic recovered"}
    )
    assert r_can_app.status_code == 200
    assert r_can_app.json()["action"]["status"] == "cancelled"

    with sessions() as session:
        cancelled_row = session.get(Action, uuid.UUID(dry_id))
        assert cancelled_row is not None
        assert cancelled_row.approval_token is None
        assert cancelled_row.approval_token_expires_at is None
        with pytest.raises(TokenVerificationError) as exc_can:
            verify_action_token(
                issued_token, cancelled_row, hmac_key=settings.approval_hmac_key
            )
        assert exc_can.value.code == "action_not_approved"

    # Block/cancel invalid reasons & invalid source states
    assert (
        client.post(
            f"/api/actions/{dry_id}/cancel", json={"reason": "again"}
        ).status_code
        == 409
    )
    assert (
        client.post(f"/api/actions/{dry_id}/block", json={"reason": "   "}).status_code
        == 422
    )
    _, exec_id, _ = _seed_action(sessions, settings, status="executing")
    assert (
        client.post(
            f"/api/actions/{exec_id}/cancel", json={"reason": "too late"}
        ).status_code
        == 409
    )


# ------------------------------------------------------------------ concurrency & rollback


def test_duplicate_and_concurrent_approvals(app_and_client, sessions):
    app, client, settings = app_and_client
    approver = _seed_user(sessions, username="approver-1", role="approver")
    _override_user(app, approver)
    _, act_id, _ = _seed_action(sessions, settings, status="dry_run_done")

    barrier = threading.Barrier(2)
    statuses: list[int] = []
    lock = threading.Lock()

    def submit() -> None:
        barrier.wait(timeout=10)
        resp = client.post(
            f"/api/actions/{act_id}/approve", json={"typed_target": "payment"}
        )
        with lock:
            statuses.append(resp.status_code)

    t1 = threading.Thread(target=submit)
    t2 = threading.Thread(target=submit)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert sorted(statuses) == [200, 409]
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Approval)) == 1
        assert session.scalar(select(func.count()).select_from(AuditLog)) == 1


def test_rollback_leaves_no_rows_or_events(sessions, database_url, make_settings):
    with sessions.begin() as session:
        seed_services(session)
    settings = make_settings(auto_investigate=False)
    approver = _seed_user(sessions, username="approver-1", role="approver")
    _, act_id, _ = _seed_action(sessions, settings, status="dry_run_done")
    _, prop_id, _ = _seed_action(sessions, settings, status="proposed")

    dsn = (
        make_url(database_url)
        .set(drivername="postgresql")
        .render_as_string(hide_password=False)
    )
    with psycopg.connect(dsn, autocommit=True) as listener:
        listener.execute(f"LISTEN {events.CHANNEL};")

        session = sessions()
        try:
            approve_action(
                session,
                act_id,
                typed_target="payment",
                reason="rollback test",
                user=approver,
                settings=settings,
            )
            session.rollback()

            block_action(
                session,
                prop_id,
                reason="rollback block",
                user=approver,
            )
            session.rollback()

            cancel_action(
                session,
                prop_id,
                reason="rollback cancel",
                user=approver,
            )
            session.rollback()
        finally:
            session.close()

        assert list(listener.notifies(timeout=0.2)) == []

    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Approval)) == 0
        assert session.scalar(select(func.count()).select_from(AuditLog)) == 0
        act = session.get(Action, uuid.UUID(act_id))
        assert act is not None and act.status == "dry_run_done"
        prop = session.get(Action, uuid.UUID(prop_id))
        assert prop is not None and prop.status == "proposed"


def test_audit_hash_chain_across_block_approve_cancel(app_and_client, sessions):
    app, client, settings = app_and_client
    approver = _seed_user(sessions, username="approver-1", role="approver")
    responder = _seed_user(sessions, username="responder-1", role="responder")

    _, act1, _ = _seed_action(sessions, settings, status="proposed")
    _, act2, _ = _seed_action(sessions, settings, status="dry_run_done")

    _override_user(app, responder)
    assert (
        client.post(f"/api/actions/{act1}/block", json={"reason": "halt"}).status_code
        == 200
    )

    _override_user(app, approver)
    assert (
        client.post(
            f"/api/actions/{act2}/approve", json={"typed_target": "payment"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/actions/{act2}/cancel", json={"reason": "aborted"}
        ).status_code
        == 200
    )

    with sessions() as session:
        rows = session.scalars(select(AuditLog).order_by(AuditLog.id)).all()

    assert [row.event for row in rows] == [
        "action.blocked",
        "action.approved",
        "action.cancelled",
    ]
    expected_prev = audit.GENESIS_PREV_HASH
    for row in rows:
        assert row.prev_hash == expected_prev
        assert row.hash == audit.compute_hash(
            row.prev_hash,
            at=row.at,
            actor=row.actor,
            event=row.event,
            entity=row.entity,
            entity_id=row.entity_id,
            payload=row.payload,
        )
        expected_prev = row.hash


def test_approve_rejects_missing_or_malformed_expected_state_without_side_effects(
    app_and_client, sessions
):
    app, client, settings = app_and_client
    approver = _seed_user(sessions, username="approver-1", role="approver")
    _override_user(app, approver)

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
    ):
        _, act_id, _ = _seed_action(
            sessions,
            settings,
            status="dry_run_done",
            dry_run_diff=bad_diff,
        )
        resp = client.post(
            f"/api/actions/{act_id}/approve",
            json={"typed_target": "payment"},
        )
        assert resp.status_code == 409, (bad_diff, resp.text)
        assert resp.json()["error"]["code"] == "missing_dry_run_expected"

        with sessions() as session:
            action_row = session.get(Action, uuid.UUID(act_id))
            assert action_row is not None
            assert action_row.status == "dry_run_done"
            assert action_row.action_hash is None

    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Approval)) == 0
        assert session.scalar(select(func.count()).select_from(AuditLog)) == 0


@pytest.mark.parametrize(
    ("display_name", "expected_approver"),
    [
        (None, "alice.oncall"),
        ("   ", "bob.oncall"),
        ("  Cara Lead  ", "Cara Lead"),
    ],
)
def test_approve_resolves_approver_display_name_or_username(
    app_and_client, sessions, display_name, expected_approver
):
    app, client, settings = app_and_client
    username = expected_approver if display_name in (None, "   ") else "cara.oncall"
    approver = _seed_user(
        sessions,
        username=username,
        role="approver",
        display_name=display_name,
    )
    _override_user(app, approver)
    _, act_id, _ = _seed_action(sessions, settings, status="dry_run_done")

    resp = client.post(
        f"/api/actions/{act_id}/approve",
        json={"typed_target": "payment"},
    )
    assert resp.status_code == 200, resp.text
    assert "approval_token" not in resp.json()

    with sessions() as session:
        action_row = session.get(Action, uuid.UUID(act_id))
        assert action_row is not None
        token = action_row.approval_token
        assert isinstance(token, str) and "." in token
        claims = verify_action_token(
            token, action_row, hmac_key=settings.approval_hmac_key
        )
        assert claims.approver == expected_approver
        assert claims.user_id == str(approver.id)

        exec_claims = executor_check_token(
            token,
            executor_load_key(settings.approval_hmac_key),
            action_id=str(action_row.id),
            action_hash=compute_action_hash(action_row),
            now=datetime.now(UTC),
        )
        assert exec_claims.approver == expected_approver
        assert exec_claims.user_id == str(approver.id)
        assert exec_claims.action_id == str(action_row.id)
        assert exec_claims.action_hash == action_row.action_hash


def test_concurrent_audit_writers_form_valid_hash_chain(sessions, make_settings):
    with sessions.begin() as session:
        seed_services(session)
    settings = make_settings(auto_investigate=False)
    approver = _seed_user(sessions, username="approver-concurrent", role="approver")
    _, act1, _ = _seed_action(sessions, settings, status="dry_run_done")
    _, act2, _ = _seed_action(sessions, settings, status="dry_run_done")

    barrier = threading.Barrier(2, timeout=10)
    committed: list[str] = []
    errors: list[tuple[str, BaseException]] = []
    lock = threading.Lock()

    def approve_independent(action_id: str) -> None:
        try:
            with sessions() as session:
                try:
                    barrier.wait()
                    approve_action(
                        session,
                        action_id,
                        typed_target="payment",
                        reason="concurrent audit writer",
                        user=approver,
                        settings=settings,
                        now=NOW,
                    )
                    session.commit()
                except Exception:
                    session.rollback()
                    raise
            with lock:
                committed.append(action_id)
        except Exception as exc:  # noqa: BLE001 - surface thread errors to test assertion
            with lock:
                errors.append((action_id, exc))

    t1 = threading.Thread(target=approve_independent, args=(act1,))
    t2 = threading.Thread(target=approve_independent, args=(act2,))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert not t1.is_alive() and not t2.is_alive()
    assert errors == []
    assert sorted(committed) == sorted([act1, act2])

    with sessions() as session:
        rows = session.scalars(select(AuditLog).order_by(AuditLog.id)).all()

    assert len(rows) == 2
    assert {row.entity_id for row in rows} == {act1, act2}
    assert all(row.event == "action.approved" for row in rows)
    assert rows[0].prev_hash == audit.GENESIS_PREV_HASH
    assert rows[1].prev_hash == rows[0].hash
    for row in rows:
        assert row.hash == audit.compute_hash(
            row.prev_hash,
            at=row.at,
            actor=row.actor,
            event=row.event,
            entity=row.entity,
            entity_id=row.entity_id,
            payload=row.payload,
        )
