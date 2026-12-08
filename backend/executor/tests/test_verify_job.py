"""The job glue on the throwaway database (needs roottrace-pg): one check per run, the
statuses, the audit rows and the chain of jobs."""

from __future__ import annotations

from sqlalchemy import select

from app.db.models import Action, AuditLog, Hypothesis, Investigation, Job
from app.ingest.alerts import AlertIn, ingest_alert
from executor.audit import DbAuditSink
from executor.settings import VerifySettings
from executor.tests.fakes import NOW, Clock
from executor.tests.test_verify import IMAGE, FakeProm, FakeReader
from executor.verify import Verifier
from executor.verify_job import enqueue_verification, platform_alerts, run_verify_job


def seed(sessions, settings, *, service="payment", execute="succeeded"):
    with sessions.begin() as session:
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
        investigation = Investigation(
            incident_id=incident.id, status="done", mode="live", trigger="manual"
        )
        session.add(investigation)
        session.flush()
        hypothesis = Hypothesis(
            investigation_id=investigation.id,
            rank=1,
            service=service,
            category="deployment_regression",
            mechanism="rollout",
            status="evidence_verified",
        )
        session.add(hypothesis)
        session.flush()
        action = Action(
            incident_id=incident.id,
            hypothesis_id=hypothesis.id,
            action_id="rollback_deployment",
            target="payment",
            params={},
            status="executed" if execute == "succeeded" else "failed",
            risk="low",
            dry_run_diff={
                "namespace": "shop",
                "expected": {"to_images": {"payment": IMAGE}},
            },
            result={"outcome": execute},
            executed_at=NOW,
        )
        session.add(action)
        session.flush()
        enqueue_verification(session, action.id)
        return action.id, hypothesis.id


def drive(sessions, **prom):
    """Run the queued verify jobs in order, 30 s apart on the fake clock."""
    clock = Clock()
    fake = FakeProm(clock)
    for name, value in prom.items():
        setattr(fake, name, value)
    verifier = Verifier(
        fake,
        FakeReader(),
        DbAuditSink(sessions),
        VerifySettings(
            _env_file=None,
            verify_interval_s=30,
            verify_stable_s=60,
            verify_timeout_s=90,
        ),
        other_alerts=platform_alerts(sessions),
        now=clock.now,
    )
    done: list[int] = []
    while True:
        with sessions() as session:
            job = session.scalars(
                select(Job)
                .where(Job.kind == "verify_action", Job.id.not_in(done))
                .order_by(Job.id)
            ).first()
        if job is None:
            return verifier, done
        run_verify_job(sessions, job.payload, verifier=verifier)
        done.append(job.id)
        clock.t += 30


def read(sessions, action_id, hypothesis_id):
    with sessions() as session:
        return session.get(Action, action_id), session.get(Hypothesis, hypothesis_id)


def verify_events(sessions) -> list[str]:
    with sessions() as session:
        return [
            e
            for e in session.scalars(select(AuditLog.event).order_by(AuditLog.id))
            if e.startswith("action.verif")
        ]


def test_verified_turns_the_hypothesis_green(sessions, settings):
    ids = seed(sessions, settings)
    verifier, jobs = drive(sessions)
    action, hypothesis = read(sessions, *ids)
    assert len(jobs) == 3  # one check each
    assert action.status == "verified" and action.verified_at is not None
    assert action.verification["outcome"] == "verified"
    assert action.verification["request"]["first_alert_at"] is not None
    assert hypothesis.status == "confirmed_by_remediation"
    assert verify_events(sessions) == [
        "action.verification_started",
        "action.verified",
    ]
    # Delivered again: nothing is checked or written twice.
    run_verify_job(sessions, {"action_id": str(ids[0]), "check": 2}, verifier=verifier)
    assert len(verify_events(sessions)) == 2


def test_a_stored_check_is_not_taken_again(sessions, settings):
    ids = seed(sessions, settings)
    clock = Clock()
    prom = FakeProm(clock)
    verifier = Verifier(
        prom,
        FakeReader(),
        DbAuditSink(sessions),
        VerifySettings(_env_file=None),
        now=clock.now,
    )
    payload = {"action_id": str(ids[0]), "check": 0}
    run_verify_job(sessions, payload, verifier=verifier)
    calls = prom.calls
    run_verify_job(sessions, payload, verifier=verifier)
    assert prom.calls == calls
    action, hypothesis = read(sessions, *ids)
    assert action.status == "executed" and len(action.verification["checks"]) == 1
    assert hypothesis.status == "evidence_verified"


def test_unknown_is_inconclusive_with_no_verified_time(sessions, settings):
    ids = seed(sessions, settings)
    drive(sessions, down=lambda t: True)
    action, hypothesis = read(sessions, *ids)
    assert action.verification["outcome"] == "unknown"
    assert (action.status, action.verified_at) == ("verification_failed", None)
    assert hypothesis.status == "remediation_inconclusive"
    assert verify_events(sessions)[-1] == "action.verification_failed"


def test_execute_failed(sessions, settings):
    ids = seed(sessions, settings, execute="timeout")
    _, jobs = drive(sessions)
    action, hypothesis = read(sessions, *ids)
    assert len(jobs) == 1
    assert action.verification["reason"] == "action did not complete"
    assert hypothesis.status == "remediation_inconclusive"


def test_a_corrected_away_hypothesis_never_turns_green(sessions, settings):
    ids = seed(sessions, settings, service="order")  # the action targets payment
    drive(sessions)
    action, hypothesis = read(sessions, *ids)
    assert action.status == "verified" and hypothesis.status == "evidence_verified"


def test_a_firing_platform_alert_blocks(sessions, settings):
    ids = seed(sessions, settings)
    with sessions.begin() as session:
        ingest_alert(
            session,
            AlertIn(
                name="CrashLoopBackOff",
                service="payment",
                severity="critical",
                source="k8s",
                starts_at=NOW,
            ),
            settings=settings,
            now=NOW,
        )
    drive(sessions)
    action, _ = read(sessions, *ids)
    assert action.status == "verification_failed"
    assert "CrashLoopBackOff" in action.verification["reason"]
