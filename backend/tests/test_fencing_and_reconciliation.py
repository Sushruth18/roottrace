"""Offline tests for database-backed lease fencing and reconciliation."""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.actions.fencing import Fenced, Observation, ObserveError, action_patch_fence
from app.actions.hashing import compute_action_hash
from app.api.deps import get_current_user
from app.db.models import Action, Hypothesis, Investigation, Job, User
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.main import create_app
from app.workers.handlers import (
    Registry,
    execute_action_handler,
    reconcile_action_handler,
)
from app.workers.jobs import enqueue
from app.workers.loop import claim_job, recover_stale_jobs, run_job
from executor.models import ExecuteResult

NOW = datetime(2026, 12, 8, 15, 0, 0, tzinfo=UTC)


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


def _seed_executing_action(sessions, make_settings):
    settings = make_settings(
        env="dev", auto_investigate=False, approval_hmac_key="c" * 64
    )
    with sessions.begin() as session:
        seed_services(session)
        approver = User(
            username=f"app-fence-{uuid.uuid4().hex[:8]}",
            role="approver",
            is_active=True,
        )
        session.add(approver)
        incident = ingest_alert(
            session,
            AlertIn(
                name="HighErrorRate",
                service="payment",
                severity="critical",
                source="prometheus",
                starts_at=NOW,
            ),
            settings=settings,
            now=NOW,
        ).incident
        inv = Investigation(
            incident_id=incident.id, status="done", mode="live", trigger="manual"
        )
        session.add(inv)
        session.flush()
        hyp = Hypothesis(
            investigation_id=inv.id,
            rank=1,
            service="payment",
            category="deployment_regression",
            mechanism="bad rollout",
            status="evidence_verified",
        )
        session.add(hyp)
        session.flush()
        action = Action(
            incident_id=incident.id,
            investigation_id=inv.id,
            hypothesis_id=hyp.id,
            action_id="rollback_deployment",
            target="payment",
            params={},
            status="dry_run_done",
            risk="low",
            dry_run_diff=_expected_diff(),
        )
        session.add(action)
        session.flush()
        action_id = str(action.id)

    app = create_app(settings)
    app.dependency_overrides[get_current_user] = lambda: approver
    with TestClient(app) as client:
        assert (
            client.post(
                f"/api/actions/{action_id}/approve", json={"typed_target": "payment"}
            ).status_code
            == 200
        )
        assert client.post(f"/api/actions/{action_id}/execute").status_code == 202
    app.dependency_overrides.clear()

    claimed = claim_job(sessions, "test:w1")
    assert claimed is not None
    assert claimed.lease_token is not None
    return settings, uuid.UUID(action_id), claimed


def test_fence_succeeds_and_records_patch_sent_at_not_held_during_wait(
    sessions, make_settings
):
    settings, action_id, claimed = _seed_executing_action(sessions, make_settings)
    assert claimed.lease_token is not None

    events_seen: list[str] = []

    class FakeExec:
        def execute(self, raw, token, *, fence=None):
            assert fence is not None
            with fence:
                events_seen.append("inside_patch")
                # Lock held during PATCH; another NOWAIT lock attempt raises Fenced
                with (
                    pytest.raises(Fenced, match="NOWAIT"),
                    action_patch_fence(sessions, action_id, claimed.lease_token),
                ):
                    pass

            # After fence exit, patch_sent_at is committed and lock is released for rollout wait
            with sessions() as session:
                row = session.get(Action, action_id)
                assert row is not None
                assert row.patch_sent_at is not None
                assert row.lease_token == claimed.lease_token
            events_seen.append("during_wait")
            return ExecuteResult(
                outcome="succeeded",
                action_id=str(raw.id),
                action_hash=compute_action_hash(raw),
            )

    registry = Registry()
    registry.add(
        "execute_action",
        execute_action_handler(settings, executor_factory=FakeExec),
    )
    run_job(sessions, claimed, settings, registry)

    assert events_seen == ["inside_patch", "during_wait"]
    with sessions() as session:
        row = session.get(Action, action_id)
        assert row is not None
        assert row.status == "executed"
        assert row.patch_sent_at is not None
        assert row.lease_token is None


def test_fence_rejects_mismatched_lease_wrong_status_and_existing_patch_sent_at(
    sessions, make_settings
):
    _, action_id, claimed = _seed_executing_action(sessions, make_settings)
    assert claimed.lease_token is not None

    with (
        pytest.raises(Fenced, match="mismatch"),
        action_patch_fence(sessions, action_id, "wrong-lease-token"),
    ):
        pass

    # Already patched -> second fence attempt refused
    with action_patch_fence(sessions, action_id, claimed.lease_token):
        pass
    with (
        pytest.raises(Fenced, match="patch_sent_at"),
        action_patch_fence(sessions, action_id, claimed.lease_token),
    ):
        pass

    # Non-executing status -> refused
    with sessions.begin() as session:
        row = session.get(Action, action_id)
        assert row is not None
        row.patch_sent_at = None
        row.status = "failed"
    with (
        pytest.raises(Fenced, match="expected 'executing'"),
        action_patch_fence(sessions, action_id, claimed.lease_token),
    ):
        pass


def test_fence_nowait_contention_raises_fenced_and_patch_error_rolls_back(
    sessions, make_settings
):
    _, action_id, claimed = _seed_executing_action(sessions, make_settings)
    assert claimed.lease_token is not None

    # Hold FOR UPDATE in another thread -> NOWAIT fence raises Fenced immediately
    locked = threading.Event()
    release = threading.Event()

    def hold_lock() -> None:
        with sessions.begin() as session:
            session.scalars(
                select(Action).where(Action.id == action_id).with_for_update()
            ).one()
            locked.set()
            release.wait(timeout=5)

    t = threading.Thread(target=hold_lock)
    t.start()
    try:
        assert locked.wait(timeout=5)
        with (
            pytest.raises(Fenced, match="NOWAIT"),
            action_patch_fence(sessions, action_id, claimed.lease_token),
        ):
            pass
    finally:
        release.set()
        t.join(timeout=5)

    # PATCH exception rolls back and leaves patch_sent_at NULL
    class PatchBoom(RuntimeError):
        pass

    with (
        pytest.raises(PatchBoom),
        action_patch_fence(sessions, action_id, claimed.lease_token),
    ):
        raise PatchBoom("k8s api error")

    with sessions() as session:
        row = session.get(Action, action_id)
        assert row is not None
        assert row.patch_sent_at is None


def test_worker_crash_after_patch_before_commit_triggers_reconcile(
    sessions, make_settings
):
    settings, action_id, claimed = _seed_executing_action(sessions, make_settings)
    patch_calls = 0

    class CrashAfterPatchExec:
        def execute(self, raw, token, *, fence=None):
            nonlocal patch_calls
            with fence:
                patch_calls += 1
                raise RuntimeError("simulated worker crash before fence commit")

    registry = Registry()
    registry.add(
        "execute_action",
        execute_action_handler(settings, executor_factory=CrashAfterPatchExec),
    )
    run_job(sessions, claimed, settings, registry)

    assert patch_calls == 1
    with sessions() as session:
        row = session.get(Action, action_id)
        exec_job = session.get(Job, claimed.id)
        rec_jobs = list(
            session.scalars(select(Job).where(Job.kind == "reconcile_action"))
        )
        assert row is not None and exec_job is not None
        assert exec_job.status == "failed"  # max_attempts=1, zero retry
        assert row.status == "executing"
        assert row.patch_sent_at is None
        assert row.lease_token is None
        assert row.result is not None and row.result["outcome"] == "indeterminate"
        assert len(rec_jobs) == 1
        assert rec_jobs[0].dedupe_key == f"reconcile:{action_id}"


def test_indeterminate_enqueues_reconcile_without_retry(sessions, make_settings):
    settings, action_id, claimed = _seed_executing_action(sessions, make_settings)

    class IndeterminateExec:
        def execute(self, raw, token, *, fence=None):
            with fence:
                pass
            return ExecuteResult(
                outcome="indeterminate",
                action_id=str(raw.id),
                code="outcome_unknown",
                reason="connection dropped",
                action_hash=compute_action_hash(raw),
            )

    registry = Registry()
    registry.add(
        "execute_action",
        execute_action_handler(settings, executor_factory=IndeterminateExec),
    )
    run_job(sessions, claimed, settings, registry)

    with sessions() as session:
        row = session.get(Action, action_id)
        exec_jobs = list(
            session.scalars(select(Job).where(Job.dedupe_key == f"execute:{action_id}"))
        )
        rec_jobs = list(
            session.scalars(select(Job).where(Job.kind == "reconcile_action"))
        )
        assert row is not None
        assert row.status == "executing"
        assert row.lease_token is None
        assert row.result is not None and row.result["outcome"] == "indeterminate"
        assert len(exec_jobs) == 1 and exec_jobs[0].attempts == 1
        assert len(rec_jobs) == 1


def test_late_worker_after_lock_loss_never_overwrites_or_retries(
    sessions, make_settings
):
    settings, action_id, claimed = _seed_executing_action(sessions, make_settings)

    # Simulate worker passing fence before losing lock, then returning succeeded late
    class SlowPostPatchExec:
        def execute(self, raw, token, *, fence=None):
            with fence:
                pass
            with sessions.begin() as session:
                job_row = session.get(Job, claimed.id)
                assert job_row is not None
                job_row.locked_at = datetime.now(UTC) - timedelta(seconds=600)
            assert recover_stale_jobs(sessions, lock_timeout_s=300) == 1
            return ExecuteResult(
                outcome="succeeded",
                action_id=str(raw.id),
                action_hash=compute_action_hash(raw),
            )

    reg = Registry()
    reg.add(
        "execute_action",
        execute_action_handler(settings, executor_factory=SlowPostPatchExec),
    )
    run_job(sessions, claimed, settings, reg)

    with sessions() as session:
        row = session.get(Action, action_id)
        exec_jobs = list(
            session.scalars(select(Job).where(Job.dedupe_key == f"execute:{action_id}"))
        )
        ver_jobs = list(session.scalars(select(Job).where(Job.kind == "verify_action")))
        assert row is not None
        assert row.status == "failed"
        assert row.lease_token is None
        assert row.result is not None and row.result["code"] == "worker_lost_lock"
        assert row.executed_at is None
        assert len(exec_jobs) == 1 and exec_jobs[0].status == "failed"
        assert ver_jobs == []


@pytest.mark.parametrize(
    ("obs", "expected_status", "expected_outcome", "expect_verify"),
    [
        (
            Observation(
                applied=True,
                current=True,
                revision=3,
                images={"payment": "shoplite:payment-1.4.0"},
                rollout_complete=True,
                observed_at=NOW + timedelta(seconds=20),
            ),
            "executed",
            "succeeded",
            True,
        ),
        (
            Observation(
                applied=False,
                current=False,
                revision=2,
                images={"payment": "shoplite:payment-1.5.0"},
                rollout_complete=True,
                observed_at=NOW + timedelta(seconds=20),
            ),
            "failed",
            "failed",
            False,
        ),
        (
            Observation(
                applied=True,
                current=True,
                revision=3,
                images={"payment": "shoplite:payment-1.5.0"},  # mismatch
                rollout_complete=True,
                observed_at=NOW + timedelta(seconds=20),
            ),
            "failed",
            "needs_inspection",
            False,
        ),
        (
            Observation(
                applied=True,
                current=False,  # superseded
                revision=4,
                images={"payment": "shoplite:payment-1.4.0"},
                rollout_complete=True,
                observed_at=NOW + timedelta(seconds=20),
            ),
            "failed",
            "needs_inspection",
            False,
        ),
        (
            Observation(
                applied=True,
                current=True,
                revision=3,
                images={"payment": "shoplite:payment-1.4.0"},
                rollout_complete=False,  # incomplete
                observed_at=NOW + timedelta(seconds=20),
            ),
            "failed",
            "needs_inspection",
            False,
        ),
    ],
)
def test_reconcile_action_outcomes_and_deduplication(
    sessions, make_settings, obs, expected_status, expected_outcome, expect_verify
):
    settings, action_id, claimed = _seed_executing_action(sessions, make_settings)
    with sessions.begin() as session:
        job_row = session.get(Job, claimed.id)
        assert job_row is not None
        job_row.locked_at = datetime.now(UTC) - timedelta(seconds=600)

    recover_stale_jobs(
        sessions, lock_timeout_s=300, max_reconcile_attempts=settings.job_max_attempts
    )
    # Duplicate reconcile enqueue returns existing job
    with sessions.begin() as session:
        j_dup = enqueue(
            session,
            "reconcile_action",
            {"action_id": str(action_id)},
            dedupe_key=f"reconcile:{action_id}",
        )
        all_rec = list(
            session.scalars(select(Job).where(Job.kind == "reconcile_action"))
        )
        assert len(all_rec) == 1 and all_rec[0].id == j_dup.id

    reg = Registry()
    reg.add(
        "reconcile_action",
        reconcile_action_handler(settings, observer_fn=lambda _action: obs),
    )
    rec_claimed = claim_job(sessions, "test:w1")
    assert rec_claimed is not None and rec_claimed.kind == "reconcile_action"
    run_job(sessions, rec_claimed, settings, reg)

    with sessions() as session:
        row = session.get(Action, action_id)
        ver_jobs = list(session.scalars(select(Job).where(Job.kind == "verify_action")))
        exec_jobs = list(
            session.scalars(select(Job).where(Job.kind == "execute_action"))
        )
        assert row is not None
        assert row.status == expected_status
        assert row.result is not None
        assert row.result["outcome"] == expected_outcome
        if expect_verify:
            assert row.executed_at == obs.observed_at
            assert row.result.get("prior_code") == "worker_lost_lock"
            assert len(ver_jobs) == 1
        else:
            assert row.result.get("needs_inspection") is True
            assert row.result["code"] == "worker_lost_lock"
            assert ver_jobs == []
        # Never retry execute_action
        assert len(exec_jobs) == 1 and exec_jobs[0].attempts == 1


def test_reconcile_observe_error_preserves_state_and_retries_reconcile_only(
    sessions, make_settings
):
    settings, action_id, claimed = _seed_executing_action(sessions, make_settings)
    # Use small backoff so retry runs immediately
    settings = make_settings(
        env="dev",
        auto_investigate=False,
        approval_hmac_key="c" * 64,
        job_backoff_base_s=0.0,
        job_backoff_max_s=0.0,
        job_max_attempts=3,
    )
    with sessions.begin() as session:
        job_row = session.get(Job, claimed.id)
        assert job_row is not None
        job_row.locked_at = datetime.now(UTC) - timedelta(seconds=600)

    recover_stale_jobs(
        sessions, lock_timeout_s=300, max_reconcile_attempts=settings.job_max_attempts
    )

    def broken_observer(_action) -> Observation:
        raise ObserveError("k8s unreachable")

    reg = Registry()
    reg.add(
        "reconcile_action",
        reconcile_action_handler(settings, observer_fn=broken_observer),
    )

    # Attempt 1 raises ObserveError -> retries with backoff, preserves worker_lost_lock
    c1 = claim_job(sessions, "test:w1")
    assert c1 is not None and c1.kind == "reconcile_action"
    run_job(sessions, c1, settings, reg)

    with sessions() as session:
        row = session.get(Action, action_id)
        rec_job = session.get(Job, c1.id)
        exec_jobs = list(
            session.scalars(select(Job).where(Job.kind == "execute_action"))
        )
        assert row is not None and rec_job is not None
        assert row.status == "failed"
        assert row.result is not None
        assert row.result["outcome"] == "unknown"
        assert row.result["code"] == "worker_lost_lock"
        assert rec_job.status == "queued"
        assert rec_job.attempts == 1
        assert len(exec_jobs) == 1 and exec_jobs[0].attempts == 1

    # Exhaust attempts 2 & 3 -> job ends failed, action remains unresolved (not executed)
    run_job(sessions, claim_job(sessions, "test:w1"), settings, reg)
    run_job(sessions, claim_job(sessions, "test:w1"), settings, reg)
    with sessions() as session:
        rec_job = session.get(Job, c1.id)
        row = session.get(Action, action_id)
        ver_jobs = list(session.scalars(select(Job).where(Job.kind == "verify_action")))
        assert rec_job is not None and row is not None
        assert rec_job.status == "failed" and rec_job.attempts == 3
        assert row.status == "failed"
        assert row.result is not None and row.result["outcome"] == "unknown"
        assert ver_jobs == []


def test_execute_fenced_nowait_contention_marks_refused_and_not_stranded(
    sessions, make_settings
):
    settings, action_id, claimed = _seed_executing_action(sessions, make_settings)
    assert claimed.lease_token is not None

    locked = threading.Event()
    release = threading.Event()

    def hold_row_lock() -> None:
        with sessions.begin() as session:
            session.scalars(
                select(Action).where(Action.id == action_id).with_for_update()
            ).one()
            locked.set()
            release.wait(timeout=5)

    t = threading.Thread(target=hold_row_lock)
    t.start()

    class ContendedExec:
        def execute(self, raw, token, *, fence=None):
            assert fence is not None
            assert locked.wait(timeout=5)
            try:
                with fence:
                    raise AssertionError("NOWAIT contention should raise Fenced")
            finally:
                release.set()
                t.join(timeout=5)

    try:
        reg = Registry()
        reg.add(
            "execute_action",
            execute_action_handler(settings, executor_factory=ContendedExec),
        )
        run_job(sessions, claimed, settings, reg)
    finally:
        release.set()
        t.join(timeout=5)

    with sessions() as session:
        row = session.get(Action, action_id)
        exec_job = session.get(Job, claimed.id)
        rec_jobs = list(
            session.scalars(select(Job).where(Job.kind == "reconcile_action"))
        )
        ver_jobs = list(session.scalars(select(Job).where(Job.kind == "verify_action")))
        assert row is not None and exec_job is not None
        assert exec_job.status == "done"
        assert exec_job.attempts == 1
        assert row.status == "failed"
        assert row.lease_token is None
        assert row.patch_sent_at is None
        assert row.executed_at is None
        assert row.result is not None
        assert row.result["outcome"] == "refused"
        assert row.result["code"] == "fenced_lock_contention"
        assert rec_jobs == []
        assert ver_jobs == []


def test_execute_fenced_after_ownership_changed_preserves_newer_state_and_lease(
    sessions, make_settings
):
    # Case 1: another worker replaced lease_token while action remains executing
    settings, action_id, claimed = _seed_executing_action(sessions, make_settings)

    class OtherLeaseExec:
        def execute(self, raw, token, *, fence=None):
            with sessions.begin() as session:
                row = session.get(Action, action_id)
                assert row is not None
                row.lease_token = "other-worker-lease"
            with fence:
                raise AssertionError("changed lease_token should raise Fenced")

    reg = Registry()
    reg.add(
        "execute_action",
        execute_action_handler(settings, executor_factory=OtherLeaseExec),
    )
    run_job(sessions, claimed, settings, reg)

    with sessions() as session:
        row = session.get(Action, action_id)
        rec_jobs = list(
            session.scalars(select(Job).where(Job.kind == "reconcile_action"))
        )
        assert row is not None
        assert row.status == "executing"
        assert row.lease_token == "other-worker-lease"
        assert row.result is None
        assert rec_jobs == []

    # Case 2: status already moved to cancelled
    settings2, action_id2, claimed2 = _seed_executing_action(sessions, make_settings)

    class CancelledExec:
        def execute(self, raw, token, *, fence=None):
            with sessions.begin() as session:
                row = session.get(Action, action_id2)
                assert row is not None
                row.status = "cancelled"
                row.lease_token = None
                row.result = {"outcome": "refused", "code": "cancelled_externally"}
            with fence:
                raise AssertionError("non-executing status should raise Fenced")

    reg2 = Registry()
    reg2.add(
        "execute_action",
        execute_action_handler(settings2, executor_factory=CancelledExec),
    )
    run_job(sessions, claimed2, settings2, reg2)

    with sessions() as session:
        row2 = session.get(Action, action_id2)
        assert row2 is not None
        assert row2.status == "cancelled"
        assert row2.lease_token is None
        assert row2.result == {"outcome": "refused", "code": "cancelled_externally"}


def test_execute_fenced_with_patch_sent_at_queues_reconcile_not_refused(
    sessions, make_settings
):
    settings, action_id, claimed = _seed_executing_action(sessions, make_settings)
    stamped_at = NOW + timedelta(seconds=12)

    class AlreadyPatchedExec:
        def execute(self, raw, token, *, fence=None):
            # Simulate patch_sent_at already populated while this worker still holds lease
            with sessions.begin() as session:
                row = session.get(Action, action_id)
                assert row is not None
                row.patch_sent_at = stamped_at
            with fence:
                raise AssertionError("existing patch_sent_at should raise Fenced")

    reg = Registry()
    reg.add(
        "execute_action",
        execute_action_handler(settings, executor_factory=AlreadyPatchedExec),
    )
    run_job(sessions, claimed, settings, reg)

    with sessions() as session:
        row = session.get(Action, action_id)
        rec_jobs = list(
            session.scalars(select(Job).where(Job.kind == "reconcile_action"))
        )
        assert row is not None
        assert row.status == "executing"
        assert row.patch_sent_at == stamped_at
        assert row.lease_token is None
        assert row.result is not None
        assert row.result["outcome"] == "indeterminate"
        assert row.result["code"] == "fenced_after_patch"
        assert len(rec_jobs) == 1
        assert rec_jobs[0].dedupe_key == f"reconcile:{action_id}"


def test_reconcile_concurrency_guard_preserves_changed_status_and_lease(
    sessions, make_settings
):
    # Case 1: another worker transitions Action status while observe_action runs.
    # The handler detects the concurrent transition, skips overwriting, and
    # intentionally completes the reconcile job fail-closed leaving the newer
    # state preserved for inspection/recovery without retrying execution.
    settings, action_id, claimed = _seed_executing_action(sessions, make_settings)
    with sessions.begin() as session:
        job_row = session.get(Job, claimed.id)
        assert job_row is not None
        job_row.locked_at = datetime.now(UTC) - timedelta(seconds=600)
    recover_stale_jobs(
        sessions, lock_timeout_s=300, max_reconcile_attempts=settings.job_max_attempts
    )

    def racing_status_observer(_action) -> Observation:
        with sessions.begin() as session:
            row = session.get(Action, action_id)
            assert row is not None
            row.status = "cancelled"
            row.result = {"outcome": "refused", "code": "manual_cancel"}
        return Observation(
            applied=True,
            current=True,
            revision=3,
            images={"payment": "shoplite:payment-1.4.0"},
            rollout_complete=True,
            observed_at=NOW + timedelta(seconds=30),
        )

    reg = Registry()
    reg.add(
        "reconcile_action",
        reconcile_action_handler(settings, observer_fn=racing_status_observer),
    )
    rec_claimed = claim_job(sessions, "test:w1")
    assert rec_claimed is not None and rec_claimed.kind == "reconcile_action"
    run_job(sessions, rec_claimed, settings, reg)

    with sessions() as session:
        row = session.get(Action, action_id)
        rec_job = session.get(Job, rec_claimed.id)
        ver_jobs = list(session.scalars(select(Job).where(Job.kind == "verify_action")))
        exec_jobs = list(
            session.scalars(select(Job).where(Job.kind == "execute_action"))
        )
        assert row is not None and rec_job is not None
        assert row.status == "cancelled"
        assert row.result == {"outcome": "refused", "code": "manual_cancel"}
        assert rec_job.status == "done"
        assert ver_jobs == []
        assert len(exec_jobs) == 1 and exec_jobs[0].attempts == 1

    # Case 2: another worker acquires a new lease_token while observe_action runs
    settings2, action_id2, claimed2 = _seed_executing_action(sessions, make_settings)
    with sessions.begin() as session:
        row2 = session.get(Action, action_id2)
        assert row2 is not None
        row2.lease_token = None
        row2.result = {"outcome": "indeterminate", "code": "execution_error"}
        enqueue(
            session,
            "reconcile_action",
            {"action_id": str(action_id2)},
            dedupe_key=f"reconcile:{action_id2}",
            max_attempts=settings2.job_max_attempts,
        )

    def racing_lease_observer(_action) -> Observation:
        with sessions.begin() as session:
            row = session.get(Action, action_id2)
            assert row is not None
            row.lease_token = "newer-owner-lease"
        return Observation(
            applied=True,
            current=True,
            revision=3,
            images={"payment": "shoplite:payment-1.4.0"},
            rollout_complete=True,
            observed_at=NOW + timedelta(seconds=30),
        )

    reg2 = Registry()
    reg2.add(
        "reconcile_action",
        reconcile_action_handler(settings2, observer_fn=racing_lease_observer),
    )
    # Claim both queued jobs cleanly (claimed2 execute_action isn't run; claim reconcile_action)
    with sessions.begin() as session:
        exec_job2 = session.get(Job, claimed2.id)
        assert exec_job2 is not None
        exec_job2.status = "failed"
    rec2 = claim_job(sessions, "test:w1")
    assert rec2 is not None and rec2.kind == "reconcile_action"
    run_job(sessions, rec2, settings2, reg2)

    with sessions() as session:
        row2 = session.get(Action, action_id2)
        rec_job2 = session.get(Job, rec2.id)
        ver_jobs2 = list(
            session.scalars(select(Job).where(Job.kind == "verify_action"))
        )
        assert row2 is not None and rec_job2 is not None
        assert row2.status == "executing"
        assert row2.lease_token == "newer-owner-lease"
        assert row2.result == {"outcome": "indeterminate", "code": "execution_error"}
        assert rec_job2.status == "done"
        assert ver_jobs2 == []


@pytest.mark.parametrize("patch_ts", [None, NOW + timedelta(seconds=10)])
def test_reconcile_from_executing_calls_observe_regardless_of_patch_sent_at(
    sessions, make_settings, patch_ts
):
    settings, action_id, claimed = _seed_executing_action(sessions, make_settings)
    with sessions.begin() as session:
        exec_job = session.get(Job, claimed.id)
        row = session.get(Action, action_id)
        assert exec_job is not None and row is not None
        exec_job.status = "done"
        row.lease_token = None
        row.patch_sent_at = patch_ts
        row.result = {"outcome": "indeterminate", "code": "outcome_unknown"}
        enqueue(
            session,
            "reconcile_action",
            {"action_id": str(action_id)},
            dedupe_key=f"reconcile:{action_id}",
            max_attempts=settings.job_max_attempts,
        )

    observed_calls: list[uuid.UUID] = []
    obs_time = NOW + timedelta(seconds=25)

    def observer(act: Action) -> Observation:
        observed_calls.append(act.id)
        return Observation(
            applied=True,
            current=True,
            revision=3,
            images={"payment": "shoplite:payment-1.4.0"},
            rollout_complete=True,
            observed_at=obs_time,
        )

    reg = Registry()
    reg.add(
        "reconcile_action", reconcile_action_handler(settings, observer_fn=observer)
    )
    rec = claim_job(sessions, "test:w1")
    assert rec is not None and rec.kind == "reconcile_action"
    run_job(sessions, rec, settings, reg)

    assert observed_calls == [action_id]
    with sessions() as session:
        row = session.get(Action, action_id)
        exec_jobs = list(
            session.scalars(select(Job).where(Job.kind == "execute_action"))
        )
        ver_jobs = list(session.scalars(select(Job).where(Job.kind == "verify_action")))
        assert row is not None
        assert row.status == "executed"
        assert row.executed_at == obs_time
        assert row.result is not None and row.result["outcome"] == "succeeded"
        assert len(exec_jobs) == 1 and exec_jobs[0].attempts == 1
        assert len(ver_jobs) == 1


def test_reconcile_observe_error_while_executing_preserves_status_and_retries(
    sessions, make_settings
):
    _, action_id, claimed = _seed_executing_action(sessions, make_settings)
    settings = make_settings(
        env="dev",
        auto_investigate=False,
        approval_hmac_key="c" * 64,
        job_backoff_base_s=0.0,
        job_backoff_max_s=0.0,
        job_max_attempts=3,
    )
    with sessions.begin() as session:
        exec_job = session.get(Job, claimed.id)
        row = session.get(Action, action_id)
        assert exec_job is not None and row is not None
        exec_job.status = "done"
        row.lease_token = None
        row.result = {"outcome": "indeterminate", "code": "execution_error"}
        rec_job = enqueue(
            session,
            "reconcile_action",
            {"action_id": str(action_id)},
            dedupe_key=f"reconcile:{action_id}",
            max_attempts=settings.job_max_attempts,
        )
        rec_job_id = rec_job.id

    def broken_observer(_act: Action) -> Observation:
        raise ObserveError("cluster api timeout")

    reg = Registry()
    reg.add(
        "reconcile_action",
        reconcile_action_handler(settings, observer_fn=broken_observer),
    )

    c1 = claim_job(sessions, "test:w1")
    assert c1 is not None and c1.id == rec_job_id
    run_job(sessions, c1, settings, reg)

    with sessions() as session:
        row = session.get(Action, action_id)
        rec_job = session.get(Job, rec_job_id)
        exec_jobs = list(
            session.scalars(select(Job).where(Job.kind == "execute_action"))
        )
        ver_jobs = list(session.scalars(select(Job).where(Job.kind == "verify_action")))
        assert row is not None and rec_job is not None
        assert row.status == "executing"
        assert row.result is not None
        assert row.result["outcome"] == "unknown"
        assert rec_job.status == "queued"
        assert rec_job.attempts == 1
        assert len(exec_jobs) == 1 and exec_jobs[0].attempts == 1
        assert ver_jobs == []

    # Attempt 2 of 3 still retries; the last one gives up and asks for inspection
    run_job(sessions, claim_job(sessions, "test:w1"), settings, reg)
    with sessions() as session:
        row = session.get(Action, action_id)
        rec_job = session.get(Job, rec_job_id)
        assert row.status == "executing" and "needs_inspection" not in row.result
        assert rec_job.status == "queued" and rec_job.attempts == 2

    run_job(sessions, claim_job(sessions, "test:w1"), settings, reg)
    with sessions() as session:
        row = session.get(Action, action_id)
        rec_job = session.get(Job, rec_job_id)
        assert rec_job.status == "failed" and rec_job.attempts == 3
        assert row.status == "failed"
        assert row.result["outcome"] == "unknown"
        assert row.result["needs_inspection"] is True
        assert row.result["code"] == "execution_error"
        assert (
            list(session.scalars(select(Action).where(Action.status == "executing")))
            == []
        )
        assert (
            list(session.scalars(select(Job).where(Job.kind == "verify_action"))) == []
        )
