"""The real Executor behind MS's API and worker: POST dry-run -> dry_run_action job,
approve (the token is stored on the row, never returned), POST execute ->
execute_action job (the worker consumes the token and holds the fence around the
PATCH), indeterminate -> reconcile_action -> observe_action, succeeded ->
verify_action queued. The cluster is the fake API server. Needs roottrace-pg.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.api.deps import get_current_user
from app.db.models import Action, AuditLog, Job, User
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.main import create_app
from app.workers.handlers import (
    Registry,
    dry_run_action_handler,
    execute_action_handler,
    reconcile_action_handler,
)
from app.workers.loop import claim_job, run_job
from executor.audit import DbAuditSink
from executor.service import Executor
from executor.tests.fakes import SERVICES, FakeKube, NoAnswer

WORKER = "test:executor-e2e"


def _registry(settings, executor: Executor) -> Registry:
    registry = Registry()
    registry.add("dry_run_action", dry_run_action_handler(settings, lambda: executor))
    registry.add("execute_action", execute_action_handler(settings, lambda: executor))
    registry.add(
        "reconcile_action",
        reconcile_action_handler(settings, observer_fn=executor.observe_action),
    )
    return registry


def _run_next(sessions, settings, registry, kind: str) -> None:
    claimed = claim_job(sessions, WORKER)
    assert claimed is not None and claimed.kind == kind, claimed
    run_job(sessions, claimed, settings, registry)


def _approved_and_queued(sessions, make_settings, kube: FakeKube):
    """An action dry-run, approved and queued for execution through the API."""
    settings = make_settings(auto_investigate=False)
    with sessions.begin() as session:
        user = User(username="approver-x", role="approver", is_active=True)
        session.add(user)
        seed_services(session)
        alert = AlertIn(
            name="HighErrorRate",
            service="payment",
            severity="critical",
            source="prometheus",
            starts_at=datetime.now(UTC),
        )
        incident = ingest_alert(session, alert, settings=settings).incident
        action = Action(
            incident_id=incident.id,
            action_id="rollback_deployment",
            target="payment",
            params={},
            risk="low",
        )
        session.add(action)
    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(settings.approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    registry = _registry(settings, executor)

    app = create_app(settings)
    app.dependency_overrides[get_current_user] = lambda: user
    with TestClient(app) as client:
        assert client.post(f"/api/actions/{action.id}/dry-run").status_code == 202
        _run_next(sessions, settings, registry, "dry_run_action")
        response = client.post(
            f"/api/actions/{action.id}/approve", json={"typed_target": "payment"}
        )
        assert response.status_code == 200, response.text
        assert "approval_token" not in response.text  # stored, never returned
        with sessions() as session:
            row = session.get(Action, action.id)
            assert row.status == "approved" and row.approval_token
        assert client.post(f"/api/actions/{action.id}/execute").status_code == 202
    return settings, registry, action.id, user.id


def _row(sessions, action_id: uuid.UUID) -> Action:
    with sessions() as session:
        return session.get(Action, action_id)


def _jobs(sessions, kind: str) -> list[Job]:
    with sessions() as session:
        return list(session.scalars(select(Job).where(Job.kind == kind)))


def test_an_api_approval_executes_in_the_worker(sessions, make_settings):
    kube = FakeKube()
    settings, registry, action_id, user_id = _approved_and_queued(
        sessions, make_settings, kube
    )
    _run_next(sessions, settings, registry, "execute_action")

    row = _row(sessions, action_id)
    assert row.status == "executed" and row.result["outcome"] == "succeeded"
    assert row.patch_sent_at is not None  # the fence committed around the PATCH
    assert row.approval_token is None and row.lease_token is None
    assert row.result["action_hash"] == row.action_hash
    assert len(kube.real_patches) == 1
    (verify,) = _jobs(sessions, "verify_action")
    assert verify.payload == {"action_id": str(action_id), "check": 0}
    assert _jobs(sessions, "reconcile_action") == []
    with sessions() as session:
        executed = session.scalars(
            select(AuditLog).where(AuditLog.event == "action.executed")
        ).one()
    assert executed.entity_id == str(action_id)
    assert executed.payload["approver"] == str(user_id)


@pytest.mark.parametrize(
    ("lands", "status", "outcome", "verified"),
    [
        (True, "executed", "succeeded", True),  # it landed: reconcile confirms it
        (False, "failed", "failed", False),  # it did not: reconcile says so
    ],
)
def test_no_answer_is_reconciled_to_a_terminal_status(
    lands, status, outcome, verified, sessions, make_settings
):
    kube = NoAnswer(lands=lands, reads_fail=True)
    settings, registry, action_id, _ = _approved_and_queued(
        sessions, make_settings, kube
    )
    _run_next(sessions, settings, registry, "execute_action")

    row = _row(sessions, action_id)
    assert row.status == "executing" and row.lease_token is None
    assert row.result["outcome"] == "indeterminate"
    assert row.patch_sent_at is not None  # recorded: it may have been sent
    assert kube.sent == 1
    assert len(_jobs(sessions, "reconcile_action")) == 1

    del kube.get_deployment  # the API server answers again
    _run_next(sessions, settings, registry, "reconcile_action")

    row = _row(sessions, action_id)
    assert (row.status, row.result["outcome"]) == (status, outcome)
    assert row.result["reconciled"] is True and kube.sent == 1
    assert len(_jobs(sessions, "verify_action")) == (1 if verified else 0)
    with sessions() as session:
        observed = session.scalars(
            select(AuditLog).where(AuditLog.event == "action.observed")
        ).one()
    assert observed.payload["outcome"] == "observed"


def test_an_unreadable_cluster_leaves_reconcile_unknown_and_retried(
    sessions, make_settings
):
    kube = NoAnswer(lands=True, reads_fail=True)
    settings, registry, action_id, _ = _approved_and_queued(
        sessions, make_settings, kube
    )
    _run_next(sessions, settings, registry, "execute_action")
    _run_next(sessions, settings, registry, "reconcile_action")  # still down

    row = _row(sessions, action_id)
    assert row.result["outcome"] == "unknown" and "observe_error" in row.result
    (job,) = _jobs(sessions, "reconcile_action")
    assert job.status == "queued" and job.attempts == 1  # retried with backoff
    assert kube.sent == 1
