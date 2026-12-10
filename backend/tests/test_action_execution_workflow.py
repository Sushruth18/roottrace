"""Dec 8 action workflow tests: dry-run, execute, atomic claim, read endpoint, and verification."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.actions.hashing import compute_action_hash
from app.api.deps import get_current_user
from app.core import events
from app.db.models import (
    Action,
    AuditLog,
    Hypothesis,
    Investigation,
    Job,
    User,
)
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.main import create_app
from app.workers.handlers import (
    JobContext,
    Registry,
    dry_run_action_handler,
    execute_action_handler,
    register_handlers,
)
from app.workers.jobs import enqueue
from app.workers.loop import ClaimedJob, claim_job, recover_stale_jobs, run_job
from executor.models import DryRunResult, ExecuteResult

NOW = datetime(2026, 12, 8, 12, 0, 0, tzinfo=UTC)


def _seed_user(
    sessions, *, username: str, role: str, display_name: str | None = None
) -> User:
    with sessions.begin() as session:
        user = User(
            username=username,
            role=role,
            display_name=display_name,
            is_active=True,
        )
        session.add(user)
    return user


def _seed_action(
    sessions,
    settings,
    *,
    status: str = "proposed",
    action_id_name: str = "rollback_deployment",
    target: str = "payment",
    params: dict[str, Any] | None = None,
    hypothesis_status: str = "evidence_verified",
    dry_run_diff: dict[str, Any] | None = None,
) -> tuple[str, str, str]:
    with sessions.begin() as session:
        seed_services(session)
        incident = ingest_alert(
            session,
            AlertIn(
                name="HighErrorRate",
                service=target,
                severity="critical",
                source="prometheus",
                starts_at=NOW,
            ),
            settings=settings,
            now=NOW,
        ).incident
        inv = Investigation(
            incident_id=incident.id,
            status="done",
            mode="live",
            trigger="manual",
        )
        session.add(inv)
        session.flush()
        hyp = Hypothesis(
            investigation_id=inv.id,
            rank=1,
            service=target,
            category="deployment_regression",
            mechanism="bad rollout",
            status=hypothesis_status,
        )
        session.add(hyp)
        session.flush()
        action = Action(
            incident_id=incident.id,
            investigation_id=inv.id,
            hypothesis_id=hyp.id,
            action_id=action_id_name,
            target=target,
            params=params or {},
            status=status,
            risk="low",
            dry_run_diff=dry_run_diff,
        )
        session.add(action)
        session.flush()
        return incident.id, str(action.id), str(hyp.id)


@pytest.fixture
def app_and_client(make_settings, sessions):
    settings = make_settings(
        env="dev",
        auto_investigate=False,
        approval_hmac_key="a" * 64,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        yield app, client, settings
    app.dependency_overrides.clear()


def _expected_diff(target: str = "payment") -> dict[str, Any]:
    return {
        "resource": f"Deployment/{target}",
        "namespace": "shop",
        "from_revision": 2,
        "to_revision": 1,
        "replicas": 1,
        "dry_run_server_side": "passed",
        "changes": [
            "- image: shoplite:payment-1.5.0",
            "+ image: shoplite:payment-1.4.0",
        ],
        "warnings": [],
        "expected": {
            "from_revision": 2,
            "from_images": {target: f"shoplite:{target}-1.5.0"},
            "to_revision": 1,
            "to_images": {target: f"shoplite:{target}-1.4.0"},
        },
    }


def test_dry_run_route_enqueues_deduped_job_and_enforces_roles_and_policy(
    app_and_client, sessions
):
    app, client, settings = app_and_client
    viewer = _seed_user(sessions, username="viewer-1", role="viewer")
    responder = _seed_user(sessions, username="responder-1", role="responder")
    inc_id, act_id, _ = _seed_action(sessions, settings, status="proposed")

    app.dependency_overrides[get_current_user] = lambda: viewer
    assert client.post(f"/api/actions/{act_id}/dry-run").status_code == 403

    app.dependency_overrides[get_current_user] = lambda: responder
    r1 = client.post(f"/api/actions/{act_id}/dry-run")
    r2 = client.post(f"/api/actions/{act_id}/dry-run")
    assert r1.status_code == 202, r1.text
    assert r2.status_code == 202, r2.text
    assert r1.json()["job_id"] == r2.json()["job_id"]
    assert r1.json()["status"] == "queued"
    assert r1.json()["action"]["incident_id"] == inc_id
    assert r1.json()["action"]["status"] == "proposed"

    with sessions() as session:
        jobs = list(session.scalars(select(Job).where(Job.kind == "dry_run_action")))
    assert len(jobs) == 1
    assert jobs[0].dedupe_key == f"dry_run:{act_id}"
    assert jobs[0].payload == {"action_id": act_id}

    # Invalid state and policy denial
    _, done_id, _ = _seed_action(
        sessions, settings, status="dry_run_done", dry_run_diff=_expected_diff()
    )
    assert client.post(f"/api/actions/{done_id}/dry-run").status_code == 409

    _, unsupported_id, _ = _seed_action(
        sessions, settings, status="proposed", action_id_name="restart_deployment"
    )
    bad = client.post(f"/api/actions/{unsupported_id}/dry-run")
    assert bad.status_code == 409
    assert bad.json()["error"]["code"] == "policy_denied"


def test_dry_run_worker_handler_handles_success_and_refusal(sessions, make_settings):
    settings = make_settings(auto_investigate=False, approval_hmac_key="b" * 64)
    _, ok_id, _ = _seed_action(sessions, settings, status="proposed")
    _, refused_id, _ = _seed_action(sessions, settings, status="proposed")

    class FakeDryRunExecutor:
        def dry_run(self, raw) -> DryRunResult:
            aid = str(raw.id)
            if aid == ok_id:
                action_dict = {
                    "id": aid,
                    "incident_id": raw.incident_id,
                    "action_id": raw.action_id,
                    "target": raw.target,
                    "params": dict(raw.params),
                    "dry_run_diff": _expected_diff(raw.target),
                }
                return DryRunResult(
                    ok=True,
                    action_id=aid,
                    action=action_dict,
                    action_hash=compute_action_hash(action_dict),
                    expected=_expected_diff(raw.target)["expected"],
                    from_revision=2,
                    to_revision=1,
                    replicas={"from": 1, "to": 1},
                    changes=_expected_diff(raw.target)["changes"],
                )
            return DryRunResult(
                ok=False,
                action_id=aid,
                code="no_previous_revision",
                reason="nothing to roll back to",
            )

    registry = Registry()
    registry.add(
        "dry_run_action",
        dry_run_action_handler(settings, executor_factory=FakeDryRunExecutor),
    )

    with sessions.begin() as session:
        enqueue(
            session,
            "dry_run_action",
            {"action_id": ok_id},
            dedupe_key=f"dry_run:{ok_id}",
        )
        enqueue(
            session,
            "dry_run_action",
            {"action_id": refused_id},
            dedupe_key=f"dry_run:{refused_id}",
        )

    run_job(sessions, claim_job(sessions, "test:w1"), settings, registry)
    run_job(sessions, claim_job(sessions, "test:w1"), settings, registry)

    with sessions() as session:
        ok_row = session.get(Action, uuid.UUID(ok_id))
        refused_row = session.get(Action, uuid.UUID(refused_id))
        assert ok_row is not None and refused_row is not None
        assert ok_row.status == "dry_run_done"
        assert ok_row.action_hash == compute_action_hash(ok_row)
        assert ok_row.dry_run_diff is not None and "expected" in ok_row.dry_run_diff

        assert refused_row.status == "proposed"
        assert refused_row.action_hash is None
        assert refused_row.dry_run_diff == {
            "refused": "no_previous_revision",
            "reason": "nothing to roll back to",
        }


def test_execute_route_enforces_approver_token_and_prevents_duplicates(
    app_and_client, sessions, database_url
):
    app, client, settings = app_and_client
    responder = _seed_user(sessions, username="resp-exec", role="responder")
    approver = _seed_user(sessions, username="app-exec", role="approver")
    inc_id, act_id, _ = _seed_action(
        sessions, settings, status="dry_run_done", dry_run_diff=_expected_diff()
    )

    app.dependency_overrides[get_current_user] = lambda: approver
    app_resp = client.post(
        f"/api/actions/{act_id}/approve", json={"typed_target": "payment"}
    )
    assert app_resp.status_code == 200
    assert "approval_token" not in app_resp.json()

    app.dependency_overrides[get_current_user] = lambda: responder
    assert client.post(f"/api/actions/{act_id}/execute").status_code == 403

    app.dependency_overrides[get_current_user] = lambda: approver
    dsn = (
        make_url(database_url)
        .set(drivername="postgresql")
        .render_as_string(hide_password=False)
    )
    with psycopg.connect(dsn, autocommit=True) as listener:
        listener.execute(f"LISTEN {events.CHANNEL};")
        exec_resp = client.post(f"/api/actions/{act_id}/execute")
        assert exec_resp.status_code == 202, exec_resp.text
        body = exec_resp.json()
        assert body["status"] == "queued"
        assert body["action"]["status"] == "executing"
        assert "approval_token" not in body["action"]
        assert "approval_token_expires_at" not in body["action"]

        notifies = list(listener.notifies(timeout=1.0))
        assert len(notifies) == 1
        ev = psycopg.rows  # verify payload structure below
        del ev
        assert notifies[0].payload
        assert f'"incident_id":"{inc_id}"' in notifies[0].payload
        assert '"status":"executing"' in notifies[0].payload

    # Duplicate execute rejected cleanly
    dup = client.post(f"/api/actions/{act_id}/execute")
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "invalid_transition"

    with sessions() as session:
        job = session.scalars(
            select(Job).where(Job.dedupe_key == f"execute:{act_id}")
        ).one()
        assert job.kind == "execute_action"
        assert job.max_attempts == 1
        assert job.payload == {"action_id": act_id}


def test_execute_route_rejects_missing_and_expired_tokens(app_and_client, sessions):
    app, client, settings = app_and_client
    approver = _seed_user(sessions, username="app-exp", role="approver")
    app.dependency_overrides[get_current_user] = lambda: approver

    _, missing_id, _ = _seed_action(
        sessions, settings, status="dry_run_done", dry_run_diff=_expected_diff()
    )
    assert (
        client.post(
            f"/api/actions/{missing_id}/approve", json={"typed_target": "payment"}
        ).status_code
        == 200
    )
    with sessions.begin() as session:
        row = session.get(Action, uuid.UUID(missing_id))
        assert row is not None
        row.approval_token = None

    r_missing = client.post(f"/api/actions/{missing_id}/execute")
    assert r_missing.status_code == 409
    assert r_missing.json()["error"]["code"] == "approval_token_missing"

    _, exp_id, _ = _seed_action(
        sessions, settings, status="dry_run_done", dry_run_diff=_expected_diff()
    )
    assert (
        client.post(
            f"/api/actions/{exp_id}/approve", json={"typed_target": "payment"}
        ).status_code
        == 200
    )
    with sessions.begin() as session:
        row = session.get(Action, uuid.UUID(exp_id))
        assert row is not None
        row.approval_token_expires_at = datetime.now(UTC) - timedelta(seconds=5)

    r_exp = client.post(f"/api/actions/{exp_id}/execute")
    assert r_exp.status_code == 409
    assert r_exp.json()["error"]["code"] == "approval_token_expired"


def test_atomic_claim_consumes_token_and_fails_invalid_claims(app_and_client, sessions):
    app, client, settings = app_and_client
    approver = _seed_user(sessions, username="app-claim", role="approver")
    app.dependency_overrides[get_current_user] = lambda: approver

    # 1. Valid atomic claim transfers token in memory & clears DB columns
    _, ok_id, _ = _seed_action(
        sessions, settings, status="dry_run_done", dry_run_diff=_expected_diff()
    )
    assert (
        client.post(
            f"/api/actions/{ok_id}/approve", json={"typed_target": "payment"}
        ).status_code
        == 200
    )
    with sessions() as session:
        raw_row = session.get(Action, uuid.UUID(ok_id))
        assert raw_row is not None
        expected_token = raw_row.approval_token
        assert expected_token is not None

    assert client.post(f"/api/actions/{ok_id}/execute").status_code == 202

    claimed = claim_job(sessions, "test:w1")
    assert isinstance(claimed, ClaimedJob)
    assert claimed.approval_token == expected_token
    assert claimed.lease_token is not None
    assert expected_token not in repr(claimed)
    assert claimed.lease_token not in repr(claimed)

    ctx = JobContext(
        claimed.id,
        claimed.kind,
        claimed.payload,
        claimed.attempts,
        sessions,
        worker_id=claimed.worker_id,
        approval_token=claimed.approval_token,
        lease_token=claimed.lease_token,
    )
    assert expected_token not in repr(ctx)
    assert claimed.lease_token not in repr(ctx)

    with sessions() as session:
        row_after = session.get(Action, uuid.UUID(ok_id))
        job_row = session.get(Job, claimed.id)
        assert row_after is not None and job_row is not None
        assert row_after.approval_token is None
        assert row_after.approval_token_expires_at is None
        assert row_after.lease_token == claimed.lease_token
        assert claimed.lease_token not in str(job_row.payload)
        assert row_after.status == "executing"

    # Re-running/re-claiming cannot get a second token
    assert claim_job(sessions, "test:w2") is None

    # 2. Expired token cleared atomically & job failed on claim without running handler
    _, exp_id, _ = _seed_action(
        sessions, settings, status="dry_run_done", dry_run_diff=_expected_diff()
    )
    assert (
        client.post(
            f"/api/actions/{exp_id}/approve", json={"typed_target": "payment"}
        ).status_code
        == 200
    )
    assert client.post(f"/api/actions/{exp_id}/execute").status_code == 202
    with sessions.begin() as session:
        exp_row = session.get(Action, uuid.UUID(exp_id))
        assert exp_row is not None
        exp_row.approval_token_expires_at = datetime.now(UTC) - timedelta(seconds=10)

    assert claim_job(sessions, "test:w1") is None
    with sessions() as session:
        exp_row = session.get(Action, uuid.UUID(exp_id))
        exp_job = session.scalars(
            select(Job).where(Job.dedupe_key == f"execute:{exp_id}")
        ).one()
        assert exp_row is not None
        assert exp_row.approval_token is None
        assert exp_row.approval_token_expires_at is None
        assert exp_row.status == "failed"
        assert exp_row.result is not None and exp_row.result["code"] == "token_expired"
        assert exp_job.status == "failed"
        assert exp_job.error is not None and "expired" in exp_job.error

    # 3. Missing token / wrong status fails job on claim and clears any lingering token
    _, bad_id, _ = _seed_action(sessions, settings, status="cancelled")
    with sessions.begin() as session:
        bad_row = session.get(Action, uuid.UUID(bad_id))
        assert bad_row is not None
        bad_row.approval_token = "stale-secret-token"
        bad_row.approval_token_expires_at = datetime.now(UTC) + timedelta(minutes=5)
        bad_job = enqueue(
            session,
            "execute_action",
            {"action_id": bad_id},
            dedupe_key=f"execute:{bad_id}",
            max_attempts=1,
        )
        bad_job_id = bad_job.id

    assert claim_job(sessions, "test:w1") is None
    with sessions() as session:
        bad_row = session.get(Action, uuid.UUID(bad_id))
        bad_job = session.get(Job, bad_job_id)
        assert bad_row is not None and bad_job is not None
        assert bad_row.status == "cancelled"
        assert bad_row.approval_token is None
        assert bad_row.approval_token_expires_at is None
        assert bad_job.status == "failed"
        assert "stale-secret-token" not in (bad_job.error or "")


def test_execute_worker_and_incident_actions_read_endpoint_and_verify_wiring(
    app_and_client, sessions
):
    app, client, settings = app_and_client
    approver = _seed_user(
        sessions, username="app-full", role="approver", display_name="Full Approver"
    )
    app.dependency_overrides[get_current_user] = lambda: approver
    inc_id, act_id, _ = _seed_action(
        sessions, settings, status="dry_run_done", dry_run_diff=_expected_diff()
    )

    assert (
        client.post(
            f"/api/actions/{act_id}/approve", json={"typed_target": "payment"}
        ).status_code
        == 200
    )
    assert client.post(f"/api/actions/{act_id}/execute").status_code == 202

    seen_tokens: list[str] = []

    class FakeExecuteExecutor:
        def execute(self, raw, token: str | None, *, fence=None) -> ExecuteResult:
            assert token is not None
            seen_tokens.append(token)
            if fence is not None:
                with fence:
                    pass
            return ExecuteResult(
                outcome="succeeded",
                action_id=str(raw.id),
                action_hash=compute_action_hash(raw),
                from_revision=2,
                to_revision=1,
                new_revision=3,
                new_replicaset="payment-rev3",
                duration_s=1.2,
            )

    registry = Registry()
    registry.add(
        "execute_action",
        execute_action_handler(settings, executor_factory=FakeExecuteExecutor),
    )

    claimed = claim_job(sessions, "test:w1")
    assert claimed is not None
    run_job(sessions, claimed, settings, registry)

    assert len(seen_tokens) == 1
    with sessions() as session:
        action_row = session.get(Action, uuid.UUID(act_id))
        assert action_row is not None
        assert action_row.status == "executed"
        assert action_row.executed_at is not None
        assert action_row.result is not None
        assert action_row.result["outcome"] == "succeeded"
        assert action_row.result["new_replicaset"] == "payment-rev3"
        verify_job = session.scalars(
            select(Job).where(Job.kind == "verify_action")
        ).one()
        assert verify_job.dedupe_key == f"verify:{act_id}:0"
        assert verify_job.payload == {"action_id": act_id, "check": 0}
        # Never store the raw token in jobs.payload or audit_log
        assert seen_tokens[0] not in str(verify_job.payload)
        audits = list(session.scalars(select(AuditLog)))
        assert all(seen_tokens[0] not in str(a.payload) for a in audits)

    # Read endpoint exposes result/verification/timestamps and excludes secret columns
    list_resp = client.get(f"/api/incidents/{inc_id}/actions")
    assert list_resp.status_code == 200, list_resp.text
    items = list_resp.json()
    assert len(items) == 1
    assert items[0]["id"] == act_id
    assert items[0]["status"] == "executed"
    assert items[0]["result"]["outcome"] == "succeeded"
    assert items[0]["executed_at"] is not None
    assert items[0]["verified_at"] is None
    assert "approval_token" not in items[0]
    assert "approval_token_expires_at" not in items[0]

    assert client.get("/api/incidents/INC-999999/actions").status_code == 404


def test_stale_worker_lock_loss_preserves_reconciled_state(app_and_client, sessions):
    app, client, settings = app_and_client
    approver = _seed_user(sessions, username="app-stale", role="approver")
    app.dependency_overrides[get_current_user] = lambda: approver
    _, act_id, _ = _seed_action(
        sessions, settings, status="dry_run_done", dry_run_diff=_expected_diff()
    )

    assert (
        client.post(
            f"/api/actions/{act_id}/approve", json={"typed_target": "payment"}
        ).status_code
        == 200
    )
    assert client.post(f"/api/actions/{act_id}/execute").status_code == 202

    claimed = claim_job(sessions, "test:w1")
    assert claimed is not None

    # Simulate worker stalling longer than lock_timeout_s so recover_stale_jobs runs
    with sessions.begin() as session:
        job_row = session.get(Job, claimed.id)
        assert job_row is not None
        job_row.locked_at = datetime.now(UTC) - timedelta(seconds=600)

    recovered = recover_stale_jobs(sessions, lock_timeout_s=300)
    assert recovered == 1

    with sessions() as session:
        action_row = session.get(Action, uuid.UUID(act_id))
        job_row = session.get(Job, claimed.id)
        assert action_row is not None and job_row is not None
        assert job_row.status == "failed"
        assert action_row.status == "failed"
        assert action_row.result is not None
        assert action_row.result["code"] == "worker_lost_lock"

    # Late worker result after lock loss must preserve worker_lost_lock without overwriting
    class LateExecutor:
        def execute(self, raw, token: str | None, *, fence=None) -> ExecuteResult:
            del fence
            return ExecuteResult(
                outcome="succeeded",
                action_id=str(raw.id),
                action_hash=compute_action_hash(raw),
            )

    registry = Registry()
    registry.add(
        "execute_action",
        execute_action_handler(settings, executor_factory=LateExecutor),
    )
    run_job(sessions, claimed, settings, registry)

    with sessions() as session:
        action_row = session.get(Action, uuid.UUID(act_id))
        verify_jobs = list(
            session.scalars(select(Job).where(Job.kind == "verify_action"))
        )
        assert action_row is not None
        assert action_row.status == "failed"
        assert action_row.result is not None
        assert action_row.result["code"] == "worker_lost_lock"
        assert action_row.executed_at is None
        assert verify_jobs == []


def test_verify_action_handler_is_wired_to_executor_verify_job(
    sessions, make_settings, monkeypatch
):
    settings = make_settings(auto_investigate=False)
    registry = register_handlers(settings)
    calls: list[dict[str, Any]] = []

    def fake_run_verify_job(sess_factory, payload) -> None:
        calls.append({"sessions": sess_factory, "payload": payload})

    monkeypatch.setattr("executor.verify_job.run_verify_job", fake_run_verify_job)
    with sessions.begin() as session:
        job = enqueue(
            session,
            "verify_action",
            {"action_id": str(uuid.uuid4()), "check": 0},
            dedupe_key=f"verify:{uuid.uuid4()}:0",
        )
        job_id = job.id

    claimed = claim_job(sessions, "test:w1")
    assert claimed is not None and claimed.id == job_id
    run_job(sessions, claimed, settings, registry)
    assert len(calls) == 1
    assert calls[0]["sessions"] is sessions
    assert calls[0]["payload"] == claimed.payload


def test_get_action_route_returns_action_out_and_handles_missing_ids(
    app_and_client, sessions
):
    app, client, settings = app_and_client
    approver = _seed_user(
        sessions, username="app-get", role="approver", display_name="Reader One"
    )
    app.dependency_overrides[get_current_user] = lambda: approver
    inc_id, act_id, _ = _seed_action(
        sessions, settings, status="dry_run_done", dry_run_diff=_expected_diff()
    )

    assert (
        client.post(
            f"/api/actions/{act_id}/approve", json={"typed_target": "payment"}
        ).status_code
        == 200
    )

    # Simulate an active lease_token in addition to the stored approval_token
    executed_at = datetime(2026, 12, 8, 12, 5, 0, tzinfo=UTC)
    verified_at = datetime(2026, 12, 8, 12, 7, 0, tzinfo=UTC)
    with sessions.begin() as session:
        action_row = session.get(Action, uuid.UUID(act_id))
        assert action_row is not None
        assert action_row.approval_token is not None
        assert action_row.approval_token_expires_at is not None
        action_row.lease_token = "secret-lease-token"
        action_row.rationale = "bad rollout"
        action_row.expected_effect = "restore payment"
        action_row.result = {"outcome": "succeeded"}
        action_row.verification = {"verdict": "healthy"}
        action_row.executed_at = executed_at
        action_row.verified_at = verified_at

    resp = client.get(f"/api/actions/{act_id}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == act_id
    assert body["incident_id"] == inc_id
    assert body["action_id"] == "rollback_deployment"
    assert body["target"] == "payment"
    assert body["params"] == {}
    assert body["status"] == "approved"
    assert body["risk"] == "low"
    assert body["dry_run_diff"] == _expected_diff()
    assert body["action_hash"] is not None
    assert body["rationale"] == "bad rollout"
    assert body["expected_effect"] == "restore payment"
    assert body["result"] == {"outcome": "succeeded"}
    assert body["verification"] == {"verdict": "healthy"}
    assert body["executed_at"] is not None
    assert body["verified_at"] is not None
    assert body["created_at"] is not None
    assert body["latest_approval"] is not None
    assert body["latest_approval"]["decision"] == "approve"
    assert body["latest_approval"]["action_id"] == act_id
    assert "hypothesis_id" in body
    assert "investigation_id" in body
    assert "approval_token" not in body
    assert "approval_token_expires_at" not in body
    assert "lease_token" not in body

    missing_resp = client.get(f"/api/actions/{uuid.uuid4()}")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error"]["code"] == "not_found"

    malformed_resp = client.get("/api/actions/not-a-uuid")
    assert malformed_resp.status_code == 404
    assert malformed_resp.json()["error"]["code"] == "not_found"
