"""An action must not run once its reason is gone.

Everything goes through the API and the worker's own job loop, with the real Executor on
a fake API server: a refusal counts only if that server never saw a PATCH.
"""

from __future__ import annotations

import copy
import threading
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, text

from app.api.deps import get_current_user
from app.db.models import (
    Action,
    Alert,
    AuditLog,
    Hypothesis,
    Incident,
    Investigation,
    Job,
    User,
)
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.ingest.change_watcher import RESTARTED_AT, ChangeLog, ChangeTracker
from app.investigations.service import report_step
from app.main import create_app
from app.reviews.service import review_hypothesis
from app.workers.handlers import (
    Registry,
    dry_run_action_handler,
    execute_action_handler,
    reconcile_action_handler,
)
from app.workers.loop import claim_job, run_job
from executor.audit import DbAuditSink
from executor.service import Executor
from executor.tests.fakes import NEW, OLD, SERVICES, FakeKube, NoAnswer, template
from executor.tests.test_verify_job import drive

REJECTED = "The cause was rejected, so this action can no longer run."


@dataclass
class World:
    """One incident with a finished investigation, its cause and a dry-run rollback."""

    sessions: Any
    settings: Any
    client: TestClient
    kube: Any
    registry: Registry
    incident_id: str
    investigation_id: uuid.UUID
    hypothesis_id: uuid.UUID
    action_id: uuid.UUID

    def post(self, step: str):
        body = {"typed_target": "payment"} if step == "approve" else None
        return self.client.post(f"/api/actions/{self.action_id}/{step}", json=body)

    def review(self, verdict: str, **fields: Any) -> None:
        response = self.client.post(
            f"/api/hypotheses/{self.hypothesis_id}/review",
            json={"verdict": verdict, "note": "seen in the logs", **fields},
        )
        assert response.status_code == 200, response.text

    def run(self, kind: str) -> None:
        claimed = claim_job(self.sessions, "test:reason-gone")
        assert claimed is not None and claimed.kind == kind, claimed
        run_job(self.sessions, claimed, self.settings, self.registry)

    def action(self) -> Action:
        with self.sessions() as session:
            return session.get(Action, self.action_id)

    def jobs(self, kind: str) -> list[Job]:
        with self.sessions() as session:
            return list(session.scalars(select(Job).where(Job.kind == kind)))

    def refusals(self) -> list[AuditLog]:
        with self.sessions() as session:
            return list(
                session.scalars(
                    select(AuditLog).where(
                        AuditLog.event == "action.blocked",
                        AuditLog.entity_id == str(self.action_id),
                    )
                )
            )


@pytest.fixture
def make_world(sessions, make_settings):
    clients = []

    def build(kube: Any = None, *, dry_run: bool = True) -> World:
        settings = make_settings(auto_investigate=False)
        now = datetime.now(UTC)
        with sessions.begin() as session:
            user = User(username="approver-r", role="approver", is_active=True)
            session.add(user)
            seed_services(session)
            alert = AlertIn(
                name="HighErrorRate",
                service="payment",
                severity="critical",
                source="prometheus",
                starts_at=now,
            )
            incident = ingest_alert(session, alert, settings=settings).incident
            incident.status = "diagnosed"
            investigation = Investigation(
                incident_id=incident.id,
                status="done",
                mode="live",
                trigger="manual",
                created_at=now - timedelta(minutes=2),
                finished_at=now - timedelta(minutes=1),
            )
            session.add(investigation)
            session.flush()
            hypothesis = Hypothesis(
                investigation_id=investigation.id,
                rank=1,
                service="payment",
                category="deployment_regression",
                mechanism="bad rollout",
                status="evidence_verified",
            )
            session.add(hypothesis)
            session.flush()
            action = Action(
                incident_id=incident.id,
                investigation_id=investigation.id,
                hypothesis_id=hypothesis.id,
                action_id="rollback_deployment",
                target="payment",
                params={},
                risk="low",
            )
            session.add(action)
        kube = kube or FakeKube()
        executor = Executor(
            kube,
            DbAuditSink(sessions),
            SecretStr(settings.approval_hmac_key.get_secret_value()),
            services=SERVICES,
        )
        registry = Registry()
        registry.add(
            "dry_run_action", dry_run_action_handler(settings, lambda: executor)
        )
        registry.add(
            "execute_action", execute_action_handler(settings, lambda: executor)
        )
        registry.add(
            "reconcile_action",
            reconcile_action_handler(settings, observer_fn=executor.observe_action),
        )
        app = create_app(settings)
        app.dependency_overrides[get_current_user] = lambda: user
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        world = World(
            sessions,
            settings,
            client,
            kube,
            registry,
            incident.id,
            investigation.id,
            hypothesis.id,
            action.id,
        )
        if dry_run:
            assert world.post("dry-run").status_code == 202
            world.run("dry_run_action")
            assert world.action().status == "dry_run_done"
        return world

    yield build
    for client in clients:
        client.__exit__(None, None, None)


def test_a_cause_rejected_after_approval_cannot_be_executed(make_world):
    world = make_world()
    assert world.post("approve").status_code == 200
    world.review("reject")

    response = world.post("execute")

    assert response.status_code == 409, response.text
    assert response.json()["error"]["message"] == REJECTED
    row = world.action()
    assert row.status == "blocked"
    assert row.approval_token is None  # the approval cannot be used later either
    assert world.jobs("execute_action") == [] and world.kube.real_patches == []
    (refusal,) = world.refusals()
    assert refusal.payload["reason"] == REJECTED
    assert refusal.payload["attempted"] == "execute"


# ------------------------------------------------------------------ what takes a reason away


def _review(world: World, hypothesis_id: uuid.UUID, **review: Any) -> None:
    response = world.client.post(
        f"/api/hypotheses/{hypothesis_id}/review", json={"note": "checked", **review}
    )
    assert response.status_code == 200, response.text


def _reject(world: World) -> None:
    world.review("reject")


def _correct(service: str, category: str):
    def correct(world: World) -> None:
        world.review("correct", corrected_service=service, corrected_category=category)

    return correct


def _unsupported(world: World) -> None:
    with world.sessions.begin() as session:
        session.get(Hypothesis, world.hypothesis_id).status = "unsupported"


PAYMENT_RELEASE = ("payment", "deployment_regression")  # the first run's cause


def _second_run(
    world: World,
    cause: tuple[str, str] | None = None,
    hypothesis: str = "evidence_verified",
    *,
    status: str = "done",
    with_action: bool = False,
) -> SimpleNamespace:
    """A newer investigation as the investigator stores it: a degraded one has no
    hypothesis, and only a supported cause carries an action."""
    now = datetime.now(UTC)
    ids = SimpleNamespace(hypothesis=None, action=None)
    with world.sessions.begin() as session:
        run = Investigation(
            incident_id=world.incident_id,
            status=status,
            mode="live",
            trigger="auto",
            created_at=now,
            finished_at=now,
        )
        session.add(run)
        session.flush()
        if cause is not None:
            answer = Hypothesis(
                investigation_id=run.id,
                rank=1,
                service=cause[0],
                category=cause[1],
                mechanism="second look",
                status=hypothesis,
            )
            session.add(answer)
            session.flush()
            ids.hypothesis = answer.id
        if with_action:
            action = Action(
                incident_id=world.incident_id,
                investigation_id=run.id,
                hypothesis_id=ids.hypothesis,
                action_id="rollback_deployment",
                target=cause[0],
                params={},
                risk="low",
            )
            session.add(action)
            session.flush()
            ids.action = action.id
    return ids


def _newer_says(service: str, category: str):
    return lambda world: _second_run(world, (service, category)) and None


def _newer(status: str):
    def newer(world: World) -> None:
        now = datetime.now(UTC)
        with world.sessions.begin() as session:
            session.add(
                Investigation(
                    incident_id=world.incident_id,
                    status=status,
                    mode="live",
                    trigger="manual",
                    created_at=now,
                    finished_at=now if status != "collecting" else None,
                )
            )

    return newer


def _resolve(world: World) -> None:
    with world.sessions.begin() as session:
        session.get(Incident, world.incident_id).status = "resolved"


CORRECTED = (
    "The cause was corrected to something else, so this action can no longer run."
)
UNSUPPORTED = (
    "The evidence does not support the cause, so this action can no longer run."
)
SUPERSEDED = (
    "A newer investigation found a different cause, so this action can no longer run."
)
NO_FAULT = (
    "A newer investigation found no clear fault, so this action can no longer run."
)
NEWER_REVIEWED = (
    "A person rejected or corrected the answer of a newer investigation, "
    "so this action can no longer run."
)
RESOLVED = "The incident is resolved, so this action can no longer run."

GONE = [
    pytest.param(_reject, REJECTED, id="rejected"),
    pytest.param(_correct("order", "config_error"), CORRECTED, id="other-service"),
    pytest.param(_correct("payment", "config_error"), CORRECTED, id="other-category"),
    pytest.param(_unsupported, UNSUPPORTED, id="unsupported"),
    pytest.param(
        _newer_says("order", "config_error"), SUPERSEDED, id="newer-other-service"
    ),
    pytest.param(
        _newer_says("payment", "config_error"), SUPERSEDED, id="newer-other-category"
    ),
    pytest.param(
        _newer_says("payment", "no_clear_fault"), NO_FAULT, id="newer-no-clear-fault"
    ),
    pytest.param(_resolve, RESOLVED, id="incident-resolved"),
]


@pytest.mark.parametrize(("take_away", "message"), GONE)
def test_execute_is_refused_once_the_reason_is_gone(make_world, take_away, message):
    world = make_world()
    assert world.post("approve").status_code == 200
    take_away(world)

    response = world.post("execute")

    assert response.status_code == 409, response.text
    assert response.json()["error"]["message"] == message
    assert world.action().status == "blocked"
    assert world.jobs("execute_action") == [] and world.kube.real_patches == []
    (refusal,) = world.refusals()
    assert refusal.payload["reason"] == message


KEEPS = [
    pytest.param(lambda w: _newer("collecting")(w), id="still-running"),
    pytest.param(lambda w: _second_run(w, status="failed"), id="failed"),
    pytest.param(lambda w: _second_run(w, status="degraded"), id="degraded"),
    pytest.param(
        lambda w: _second_run(w, ("order", "config_error"), "unsupported"),
        id="unsupported",
    ),
    pytest.param(
        lambda w: _second_run(w, ("payment", "unknown"), "unsupported"), id="unknown"
    ),
    pytest.param(lambda w: _second_run(w, PAYMENT_RELEASE), id="same-cause"),
]


@pytest.mark.parametrize("newer", KEEPS)
def test_a_newer_run_that_says_nothing_different_changes_nothing(make_world, newer):
    """The action can be approved before or after it, and the approval stays valid."""
    world = make_world()
    newer(world)
    assert world.post("approve").status_code == 200
    newer(world)
    assert world.post("execute").status_code == 202
    newer(world)
    world.run("execute_action")
    assert world.action().status == "executed" and world.refusals() == []


@pytest.mark.parametrize("newer", KEEPS)
def test_the_older_cause_can_be_rejected_while_its_action_can_run(make_world, newer):
    world = make_world()
    newer(world)
    shown = world.client.get(f"/api/investigations/{world.investigation_id}").json()
    assert shown["hypotheses"][0]["allowed_verdicts"] == [
        "confirm",
        "correct",
        "reject",
    ]
    world.review("reject")
    assert world.post("approve").json()["error"]["message"] == REJECTED


def test_a_replaced_cause_can_no_longer_be_reviewed(make_world):
    world = make_world()
    _second_run(world, ("order", "config_error"))
    shown = world.client.get(f"/api/investigations/{world.investigation_id}").json()
    assert shown["hypotheses"][0]["allowed_verdicts"] == []
    response = world.client.post(
        f"/api/hypotheses/{world.hypothesis_id}/review",
        json={"verdict": "reject", "note": "x"},
    )
    assert response.json()["error"]["code"] == "stale_investigation"


@pytest.mark.parametrize(
    "review",
    [
        {"verdict": "reject"},
        {
            "verdict": "correct",
            "corrected_service": "order",
            "corrected_category": "config_error",
        },
    ],
)
@pytest.mark.parametrize("status", ["evidence_verified", "unsupported"])
def test_a_person_turning_down_the_newer_answer_stops_the_older_action(
    make_world, review, status
):
    world = make_world()
    assert world.post("approve").status_code == 200
    newer = _second_run(world, PAYMENT_RELEASE, status)
    _review(world, newer.hypothesis, **review)
    response = world.post("execute")
    assert response.status_code == 409
    assert response.json()["error"]["message"] == NEWER_REVIEWED


def test_an_answer_that_says_nothing_does_not_hide_a_different_one(make_world):
    world = make_world()
    _second_run(world, ("order", "config_error"))
    _second_run(world, status="degraded")
    assert world.post("approve").json()["error"]["message"] == SUPERSEDED


@pytest.mark.parametrize(("take_away", "message"), GONE)
def test_approve_is_refused_once_the_reason_is_gone(make_world, take_away, message):
    world = make_world()
    take_away(world)

    response = world.post("approve")

    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert (error["code"], error["message"]) == ("action_reason_gone", message)
    row = world.action()
    assert row.status == "blocked" and row.approval_token is None
    (refusal,) = world.refusals()
    assert refusal.payload["reason"] == message
    assert refusal.payload["attempted"] == "approve"
    assert world.post("execute").status_code == 409  # and it stays blocked
    assert len(world.refusals()) == 1


def test_an_unfinished_investigation_backs_no_action(make_world):
    world = make_world()
    with world.sessions.begin() as session:
        session.get(Investigation, world.investigation_id).status = "failed"
    response = world.post("approve")
    assert response.status_code == 409
    assert response.json()["error"]["message"] == (
        "The investigation did not finish, so this action cannot run."
    )


# ------------------------------------------------------------------ in the worker, before the send


def _assert_refused_unsent(world: World, message: str) -> None:
    row = world.action()
    assert row.status == "failed"  # what the worker calls every refusal
    assert row.result == {
        "outcome": "refused",
        "code": "action_reason_gone",
        "reason": message,
    }
    assert row.patch_sent_at is None and row.executed_at is None
    assert row.approval_token is None and row.lease_token is None
    assert world.kube.real_patches == []
    assert world.jobs("reconcile_action") == [] and world.jobs("verify_action") == []
    (refusal,) = world.refusals()
    assert refusal.actor == "executor" and refusal.payload["reason"] == message


@pytest.mark.parametrize(("take_away", "message"), GONE)
def test_the_worker_sends_nothing_when_the_reason_goes_while_the_job_is_queued(
    make_world, take_away, message
):
    world = make_world()
    assert world.post("approve").status_code == 200
    assert world.post("execute").status_code == 202
    take_away(world)

    world.run("execute_action")

    _assert_refused_unsent(world, message)


def _saving_rejection(session, world: World) -> None:
    user = session.scalars(select(User)).one()
    review_hypothesis(
        session, world.hypothesis_id, verdict="reject", note="no", user=user
    )


def _saving_newer_rejection(session, world: World) -> None:
    user = session.scalars(select(User)).one()
    newer = session.scalars(
        select(Hypothesis).where(Hypothesis.id != world.hypothesis_id)
    ).one()
    review_hypothesis(session, newer.id, verdict="reject", note="no", user=user)


def _saving_newer_answer(session, world: World) -> None:
    running = session.scalars(
        select(Investigation).where(Investigation.status == "collecting")
    ).one()
    session.add(
        Hypothesis(
            investigation_id=running.id,
            rank=1,
            service="order",
            category="config_error",
            mechanism="second look",
            status="evidence_verified",
        )
    )
    report_step(session, running.id, "done")


def _saving_resolve(session, world: World) -> None:
    session.get(Incident, world.incident_id).status = "resolved"
    session.flush()


@pytest.mark.parametrize(
    ("save", "message"),
    [
        (_saving_rejection, REJECTED),
        (_saving_newer_rejection, NEWER_REVIEWED),
        (_saving_newer_answer, SUPERSEDED),
        (_saving_resolve, RESOLVED),
    ],
)
def test_the_worker_waits_for_a_change_that_is_being_saved(make_world, save, message):
    world = make_world()
    assert world.post("approve").status_code == 200
    assert world.post("execute").status_code == 202
    if save is _saving_newer_rejection:
        _second_run(world, PAYMENT_RELEASE)
    else:
        _newer("collecting")(world)

    with world.sessions() as session:
        save(session, world)
        worker = threading.Thread(target=world.run, args=("execute_action",))
        worker.start()
        worker.join(timeout=1)
        assert worker.is_alive() and world.kube.real_patches == []
        session.commit()
    worker.join(timeout=10)

    assert not worker.is_alive()
    _assert_refused_unsent(world, message)


# ------------------------------------------------------------------ after the send


def test_a_rejection_during_the_send_waits_and_the_action_finishes(make_world):
    """The rejection cannot get in beside the PATCH; once in, it stops nothing."""
    world = make_world()
    assert world.post("approve").status_code == 200
    assert world.post("execute").status_code == 202
    order: list[str] = []
    send = world.kube.patch_deployment

    def reject() -> None:
        world.review("reject")
        order.append("rejected")

    reviewer = threading.Thread(target=reject)

    def patch(*args: Any, **kwargs: Any):
        if not kwargs["dry_run"]:
            reviewer.start()
            reviewer.join(timeout=1)
            order.append("sent")
        return send(*args, **kwargs)

    world.kube.patch_deployment = patch
    world.run("execute_action")
    reviewer.join(timeout=10)

    assert order == ["sent", "rejected"]
    assert world.action().status == "executed"
    assert len(world.kube.real_patches) == 1
    assert len(world.jobs("verify_action")) == 1


@pytest.mark.parametrize(("take_away", "message"), GONE)
def test_a_sent_change_is_still_reconciled_and_checked(make_world, take_away, message):
    del message
    world = make_world(NoAnswer(lands=True, reads_fail=True))
    assert world.post("approve").status_code == 200
    assert world.post("execute").status_code == 202
    world.run("execute_action")
    assert world.action().status == "executing"  # sent, no answer
    take_away(world)

    del world.kube.get_deployment  # the API server answers again
    world.run("reconcile_action")

    row = world.action()
    assert row.status == "executed" and row.result["reconciled"] is True
    assert world.kube.sent == 1 and world.refusals() == []

    drive(world.sessions)  # the recovery check, to its end
    row = world.action()
    assert row.status == "verified" and row.verification["outcome"] == "verified"


def test_the_normal_path_still_runs(make_world):
    world = make_world()
    world.review("confirm")
    assert world.post("approve").status_code == 200
    assert world.post("execute").status_code == 202
    world.run("execute_action")
    assert world.action().status == "executed"
    assert len(world.kube.real_patches) == 1 and world.refusals() == []
    drive(world.sessions)
    assert world.action().status == "verified"


# ------------------------------------------------------------------ confirming another cause


CONFIRMED_OTHER = "A person confirmed another cause, so this action can no longer run."


def _second_ranked(world: World, run: uuid.UUID) -> uuid.UUID:
    with world.sessions.begin() as session:
        other = Hypothesis(
            investigation_id=run,
            rank=2,
            service="order",
            category="config_error",
            mechanism="timeout lowered",
            status="evidence_verified",
        )
        session.add(other)
        session.flush()
        return other.id


def test_confirming_another_cause_stops_the_action(make_world):
    world = make_world()
    other = _second_ranked(world, world.investigation_id)
    _review(world, other, verdict="confirm")
    response = world.post("approve")
    assert response.status_code == 409
    assert response.json()["error"]["message"] == CONFIRMED_OTHER
    assert world.action().status == "blocked" and len(world.refusals()) == 1


def test_confirming_another_cause_stops_a_queued_action(make_world):
    world = make_world()
    other = _second_ranked(world, world.investigation_id)
    assert world.post("approve").status_code == 200
    assert world.post("execute").status_code == 202
    _review(world, other, verdict="confirm")
    world.run("execute_action")
    _assert_refused_unsent(world, CONFIRMED_OTHER)


def test_confirming_the_same_cause_in_a_newer_run_stops_nothing(make_world):
    world = make_world()
    newer = _second_run(world, PAYMENT_RELEASE)
    _review(world, newer.hypothesis, verdict="confirm")
    assert world.post("approve").status_code == 200


def test_rejecting_the_same_cause_in_the_older_run_stops_the_newer_action(make_world):
    world = make_world()
    newer = _second_run(world, PAYMENT_RELEASE, with_action=True)
    second = replace(world, action_id=newer.action)
    assert second.post("dry-run").status_code == 202
    second.run("dry_run_action")
    world.review("reject")
    response = second.post("approve")
    assert response.status_code == 409
    assert response.json()["error"]["message"] == REJECTED


# ------------------------------------------------------------------ versions already removed


REMOVED = (
    "An earlier rollback already removed the version of payment that this action "
    "would bring back, so it cannot run."
)


def _images(world: World) -> list[str]:
    spec = world.kube.deployment["spec"]["template"]["spec"]
    return [container["image"] for container in spec["containers"]]


def _finish(world: World) -> None:
    """Approve, execute and verify."""
    assert world.post("approve").status_code == 200
    assert world.post("execute").status_code == 202
    world.run("execute_action")
    drive(world.sessions)
    assert world.action().status == "verified"
    with world.sessions.begin() as session:  # drive() ran them outside the job loop
        for job in session.scalars(select(Job).where(Job.kind == "verify_action")):
            job.status = "done"


def _deploy(world: World, release: dict) -> None:
    """Someone releases this version with kubectl."""
    _release(world.kube, release)


def _release(kube: Any, release: dict) -> None:
    deployment = copy.deepcopy(kube.deployment)
    deployment["spec"]["template"] = copy.deepcopy(release)
    deployment["metadata"]["generation"] += 1
    kube._roll(deployment)


def _new_incident(world: World) -> World:
    """The first incident closes and a new one gets its own answer and action."""
    now = datetime.now(UTC)
    _resolve(world)
    with world.sessions.begin() as session:
        for alert in session.scalars(select(Alert)):
            alert.status = "resolved"
        alert = AlertIn(
            name="HighErrorRate",
            service="payment",
            severity="critical",
            source="prometheus",
            starts_at=now,
        )
        incident_id = ingest_alert(session, alert, settings=world.settings).incident.id
    assert incident_id != world.incident_id
    later = replace(world, incident_id=incident_id)
    answer = _second_run(later, PAYMENT_RELEASE, with_action=True)
    return replace(later, hypothesis_id=answer.hypothesis, action_id=answer.action)


def _dry_run(world: World) -> Action:
    assert world.post("dry-run").status_code == 202
    world.run("dry_run_action")
    return world.action()


def test_demo_a_a_degraded_second_run_does_not_stop_the_rollback(make_world):
    world = make_world()
    assert world.post("approve").status_code == 200
    _second_run(world, status="degraded")
    assert world.post("execute").status_code == 202
    world.run("execute_action")
    assert world.action().status == "executed"
    assert _images(world) == ["shoplite:payment-1.4.0"]


def test_demo_b_the_same_answer_twice_rolls_back_once(make_world):
    world = make_world()
    assert world.post("approve").status_code == 200
    answer = _second_run(world, PAYMENT_RELEASE, with_action=True)
    second = replace(world, action_id=answer.action)
    assert world.post("execute").status_code == 202
    world.run("execute_action")
    assert _images(world) == ["shoplite:payment-1.4.0"]

    with world.sessions.begin() as session:  # not due yet in the job loop
        for job in session.scalars(select(Job).where(Job.kind == "verify_action")):
            job.status = "done"
    row = _dry_run(second)

    # "The previous version" is now the bad one: refused, and nobody can approve it.
    assert row.status == "proposed" and row.action_hash is None
    assert row.dry_run_diff == {"refused": "version_already_removed", "reason": REMOVED}
    assert second.post("approve").status_code == 409
    (refusal,) = second.refusals()
    assert refusal.payload["attempted"] == "dry_run"
    assert refusal.payload["reason"] == REMOVED
    assert _images(world) == ["shoplite:payment-1.4.0"]
    assert len(world.kube.real_patches) == 1


def test_demo_b_a_second_rollback_dry_run_before_the_first_ran_is_refused(make_world):
    world = make_world()
    answer = _second_run(world, PAYMENT_RELEASE, with_action=True)
    second = replace(world, action_id=answer.action)
    assert _dry_run(second).status == "dry_run_done"
    _finish(world)

    assert second.post("approve").status_code == 200
    assert second.post("execute").status_code == 202
    second.run("execute_action")

    assert second.action().status == "failed"
    assert second.action().result["code"] == "stale_approval"
    assert _images(world) == ["shoplite:payment-1.4.0"]


def test_demo_c_the_same_bad_release_again_can_be_rolled_back_again(make_world):
    world = make_world()
    _finish(world)
    _deploy(world, NEW)
    assert _images(world) == ["shoplite:payment-1.5.0"]
    later = _new_incident(world)

    assert _dry_run(later).status == "dry_run_done"
    _finish(later)

    assert _images(world) == ["shoplite:payment-1.4.0"]
    assert len(world.kube.real_patches) == 2


def _another_rollback_removes(
    world: World, version: str, *, same_incident: bool = False, **fields: Any
) -> None:
    """A rollback took this version of payment off: a verified one in an earlier
    incident, unless the caller says otherwise."""
    images = {"payment": f"shoplite:payment-{version}"}
    now = datetime.now(UTC)
    with world.sessions.begin() as session:
        incident = Incident(
            id="INC-0900",
            title="earlier",
            status="resolved",
            severity="critical",
            window_start=now,
            opened_at=now,
        )
        session.add(incident)
        session.flush()
        row = {
            "action_id": "rollback_deployment",
            "target": "payment",
            "status": "verified",
            "patch_sent_at": now,
            "executed_at": now,
            "result": {"outcome": "succeeded"},
            **fields,
        }
        session.add(
            Action(
                incident_id=world.incident_id if same_incident else incident.id,
                params={},
                risk="low",
                dry_run_diff={
                    "expected": {
                        "from_revision": 8,
                        "from_images": images,
                        "to_revision": 7,
                        "to_images": {"payment": "shoplite:payment-1.3.0"},
                    }
                },
                **row,
            )
        )


def test_a_version_removed_in_an_earlier_incident_is_refused_everywhere(make_world):
    """At approve; at execute and in the worker: the two tests below."""
    world = make_world()
    _another_rollback_removes(world, "1.4.0")
    response = world.post("approve")
    assert response.status_code == 409
    assert response.json()["error"]["message"] == REMOVED
    assert response.json()["error"]["rule"] == "version_already_removed"


def test_a_version_removed_after_approval_is_refused_at_execute(make_world):
    world = make_world()
    assert world.post("approve").status_code == 200
    _another_rollback_removes(world, "1.4.0")
    response = world.post("execute")
    assert response.status_code == 409
    assert response.json()["error"]["message"] == REMOVED


def test_a_version_removed_while_the_job_is_queued_is_refused_in_the_worker(make_world):
    world = make_world()
    assert world.post("approve").status_code == 200
    assert world.post("execute").status_code == 202
    _another_rollback_removes(world, "1.4.0")
    world.run("execute_action")
    _assert_refused_unsent(world, REMOVED)


@pytest.mark.parametrize(
    ("version", "fields"),
    [
        pytest.param("1.4.0", {"target": "order"}, id="another-service"),
        pytest.param("1.5.0", {}, id="the-version-being-removed-now"),
        pytest.param(
            "1.4.0",
            {
                "status": "failed",
                "patch_sent_at": None,
                "executed_at": None,
                "result": {"outcome": "refused"},
                "same_incident": True,
            },
            id="never-sent",
        ),
        pytest.param(
            "1.4.0",
            {
                "status": "failed",
                "executed_at": None,
                "result": {"applied": False},
                "same_incident": True,
            },
            id="sent-but-never-landed",
        ),
    ],
)
def test_other_rollbacks_do_not_stop_this_one(make_world, version, fields):
    world = make_world()
    _another_rollback_removes(world, version, **fields)
    assert world.post("approve").status_code == 200


@pytest.mark.parametrize(("same_incident", "status"), [(True, 409), (False, 200)])
def test_a_landed_but_unverified_rollback_counts_only_in_its_own_incident(
    make_world, same_incident, status
):
    world = make_world()
    _another_rollback_removes(
        world,
        "1.4.0",
        same_incident=same_incident,
        status="failed",
        patch_sent_at=None,
        executed_at=None,
        result={"applied": True, "outcome": "needs_inspection"},
    )
    assert world.post("approve").status_code == status


def test_a_bad_setting_on_the_same_image_does_not_condemn_the_image(make_world):
    """Both revisions run 1.4.0, so the images cannot tell them apart: the revision
    that was removed is refused, the image itself is not."""
    bad_setting = template("shoplite:payment-1.4.0", "b0b0b0b payment: env", MODE="b")
    world = make_world(FakeKube(old=OLD, new=bad_setting))
    _finish(world)
    answer = _second_run(world, PAYMENT_RELEASE, with_action=True)
    back = _dry_run(replace(world, action_id=answer.action))
    assert back.dry_run_diff["refused"] == "version_already_removed"

    _deploy(world, NEW)
    later = _new_incident(world)
    assert _dry_run(later).status == "dry_run_done"
    _finish(later)
    assert _images(world) == ["shoplite:payment-1.4.0"]


# ------------------------------------------------------------------ the demo, end to end

CHANGED = "The service changed after this investigation. Run it again."
RELEASE_130 = template("shoplite:payment-1.3.0", "d00d00d payment: release 1.3.0")


class Watching:
    """The real change watcher, shown the fake cluster whenever something was done."""

    def __init__(self, sessions: Any, kube: Any) -> None:
        self.kube = kube
        self.tracker = ChangeTracker("shop", ChangeLog(sessions))
        self.tracker.baseline(
            [copy.deepcopy(kube.deployment)],
            kube.list_replicasets("shop"),
            [],
            datetime.now(UTC),
        )

    def see(self, at: datetime | None = None) -> None:
        self.tracker.observe_deployment(
            copy.deepcopy(self.kube.deployment), at or datetime.now(UTC)
        )


def _injected(make_world, sessions) -> tuple[World, Watching]:
    """payment 1.4.0 -> 1.5.0 five minutes ago, then an investigation of it."""
    kube = FakeKube(old=RELEASE_130, new=OLD)
    watching = Watching(sessions, kube)
    _release(kube, NEW)
    watching.see(at=datetime.now(UTC) - timedelta(minutes=5))
    return make_world(kube, dry_run=False), watching


def _clear(world: World, watching: Watching) -> None:
    """The console's Clear: the good release goes back, not through Hypocenter."""
    _deploy(world, OLD)
    watching.see()


@pytest.mark.parametrize(
    "moment", ["before-dry-run", "before-approve", "before-execute", "queued"]
)
def test_case_a_after_clear_the_rollback_is_refused(make_world, sessions, moment):
    world, watching = _injected(make_world, sessions)

    if moment == "before-dry-run":
        _clear(world, watching)
        row = _dry_run(world)
        assert row.status == "proposed" and row.action_hash is None
        assert row.dry_run_diff == {"refused": "service_changed", "reason": CHANGED}
        assert world.post("approve").status_code == 409
    else:
        assert _dry_run(world).status == "dry_run_done"
        if moment == "before-approve":
            _clear(world, watching)
            assert world.post("approve").json()["error"]["message"] == CHANGED
        else:
            assert world.post("approve").status_code == 200
            if moment == "before-execute":
                _clear(world, watching)
                assert world.post("execute").json()["error"]["message"] == CHANGED
            else:
                assert world.post("execute").status_code == 202
                _clear(world, watching)
                world.run("execute_action")
                assert world.action().result["reason"] == CHANGED

    assert _images(world) == ["shoplite:payment-1.4.0"]
    assert world.kube.real_patches == []
    assert _told(world)[:2] == (False, CHANGED)


def _scale(world: World) -> None:
    world.kube.deployment["spec"]["replicas"] = 3
    world.kube.deployment["metadata"]["generation"] += 1
    world.kube._settle()


def _crash_loop(world: World) -> None:
    world.kube.deployment["status"]["availableReplicas"] = 0


@pytest.mark.parametrize("change", [_scale, _crash_loop])
def test_scaling_and_crashing_pods_are_no_change(make_world, sessions, change):
    world, watching = _injected(make_world, sessions)
    change(world)
    watching.see()
    row = _dry_run(world)
    assert row.status == "dry_run_done", row.dry_run_diff
    assert world.post("approve").status_code == 200


def test_a_rollout_restart_changes_the_pod_template(make_world, sessions):
    """Unlike a crashed pod's restart: "the previous version" is now the same release."""
    world, watching = _injected(make_world, sessions)
    restarted = copy.deepcopy(NEW)
    restarted["metadata"]["annotations"][RESTARTED_AT] = "2026-12-25T10:00:00Z"
    _deploy(world, restarted)
    watching.see()
    assert _dry_run(world).dry_run_diff["reason"] == CHANGED


def test_case_b_the_normal_path_runs_with_the_watcher_on(make_world, sessions):
    world, watching = _injected(make_world, sessions)
    assert _dry_run(world).status == "dry_run_done"
    _finish(world)
    watching.see()
    assert _images(world) == ["shoplite:payment-1.4.0"]


def test_case_c_five_incidents_in_a_row_all_run(make_world, sessions):
    world, watching = _injected(make_world, sessions)
    for round_ in range(5):
        if round_:
            _deploy(world, NEW)
            watching.see()
            world = _new_incident(world)
        row = _dry_run(world)
        assert row.status == "dry_run_done", (round_, row.dry_run_diff)
        _finish(world)
        watching.see()
        assert _images(world) == ["shoplite:payment-1.4.0"]
    assert len(world.kube.real_patches) == 5


@pytest.mark.parametrize("approved", ["before-the-second-run", "after-the-review"])
@pytest.mark.parametrize(
    "review",
    [
        pytest.param({"verdict": "reject"}, id="rejected"),
        pytest.param(
            {
                "verdict": "correct",
                "corrected_service": "payment",
                "corrected_category": "deployment_regression",
            },
            id="corrected-to-the-first-cause",
        ),
    ],
)
def test_case_d_a_wrong_second_answer_turned_down_keeps_the_first_rollback(
    make_world, sessions, review, approved
):
    world, _watching = _injected(make_world, sessions)
    assert _dry_run(world).status == "dry_run_done"
    if approved == "before-the-second-run":
        assert world.post("approve").status_code == 200
    wrong = _second_run(world, ("order", "config_error"))
    _review(world, wrong.hypothesis, **review)
    assert _told(world)[:2] == (True, None)
    if approved == "after-the-review":
        assert world.post("approve").status_code == 200
    assert world.post("execute").status_code == 202
    world.run("execute_action")
    assert world.action().status == "executed"
    assert _images(world) == ["shoplite:payment-1.4.0"]


def test_case_e_a_mistaken_rollback_restored_by_hand_does_not_block_later(
    make_world, sessions
):
    kube = FakeKube(old=RELEASE_130, new=OLD)  # a healthy 1.4.0, blamed by mistake
    watching = Watching(sessions, kube)
    world = make_world(kube)
    assert world.post("approve").status_code == 200
    assert world.post("execute").status_code == 202
    world.run("execute_action")
    drive(sessions, error=lambda service, t: 0.5)
    assert world.action().status == "verification_failed"
    with sessions.begin() as session:
        for job in session.scalars(select(Job).where(Job.kind == "verify_action")):
            job.status = "done"
    watching.see()

    _deploy(world, OLD)  # restored by hand
    watching.see()
    _deploy(world, NEW)  # later, the bad release
    watching.see()
    later = _new_incident(world)

    row = _dry_run(later)
    assert row.status == "dry_run_done", row.dry_run_diff
    _finish(later)
    assert _images(world) == ["shoplite:payment-1.4.0"]


# ------------------------------------------------------------------ what the UI is told


NEWER_WITHOUT_ANSWER = "A newer investigation ended without a supported answer."


def _told(world: World) -> tuple[bool, str | None, str | None]:
    """The read-only fields, the same from the action and from the incident's list."""
    one = world.client.get(f"/api/actions/{world.action_id}").json()
    listed = world.client.get(f"/api/incidents/{world.incident_id}/actions").json()
    assert one in listed
    return one["still_allowed"], one["not_allowed_reason"], one["newer_run_note"]


@pytest.mark.parametrize(("take_away", "message"), GONE)
@pytest.mark.parametrize("step", ["approve", "execute"])
def test_the_response_says_what_the_server_would_answer(
    make_world, take_away, message, step
):
    world = make_world()
    if step == "execute":
        assert world.post("approve").status_code == 200
    assert _told(world) == (True, None, None)
    take_away(world)
    assert _told(world) == (False, message, None)
    assert world.post(step).json()["error"]["message"] == message
    assert _told(world) == (False, message, None)  # and after it was blocked


@pytest.mark.parametrize(
    ("newer", "note"),
    [
        pytest.param(
            param.values[0],
            None
            if param.id in ("still-running", "same-cause")
            else NEWER_WITHOUT_ANSWER,
            id=param.id,
        )
        for param in KEEPS
    ],
)
def test_the_response_notes_a_newer_run_without_a_supported_answer(
    make_world, newer, note
):
    world = make_world()
    newer(world)
    assert _told(world) == (True, None, note)
    assert world.post("approve").json()["action"]["newer_run_note"] == note


def test_the_response_says_when_an_action_is_over(make_world):
    world = make_world()
    assert world.post("approve").status_code == 200
    assert world.post("execute").status_code == 202
    assert _told(world) == (False, "This action is already running.", None)
    world.run("execute_action")
    assert _told(world) == (False, "This action has already run.", None)
    _second_run(world, status="degraded")
    assert _told(world) == (False, "This action has already run.", None)


def test_the_response_says_when_the_approval_ran_out(make_world):
    world = make_world()
    assert world.post("approve").status_code == 200
    with world.sessions.begin() as session:
        action = session.get(Action, world.action_id)
        action.approval_token_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert _told(world) == (
        False,
        "The approval is no longer valid, so this action cannot run.",
        None,
    )


def test_the_response_says_what_the_policy_refuses(make_world):
    world = make_world()
    with world.sessions.begin() as session:
        session.get(Hypothesis, world.hypothesis_id).status = "proposed"
    allowed, reason, _ = _told(world)
    assert not allowed and "hypothesis with status 'proposed'" in reason


def test_a_refused_dry_run_is_told_as_the_reason(make_world):
    world = make_world()
    _finish(world)
    answer = _second_run(world, PAYMENT_RELEASE, with_action=True)
    second = replace(world, action_id=answer.action)
    _dry_run(second)
    assert _told(second) == (False, REMOVED, None)


def test_reading_an_action_waits_for_nobody(make_world):
    world = make_world()
    with world.sessions() as session:
        for table in (Action, Hypothesis, Investigation, Incident):
            session.scalars(select(table).with_for_update()).all()
        session.execute(text("SET LOCAL idle_in_transaction_session_timeout = '5s'"))
        assert _told(world) == (True, None, None)
