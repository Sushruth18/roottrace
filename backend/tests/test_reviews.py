"""Human review endpoint, state machine, audit hash chain, and read side."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from app.core import audit, events
from app.db.models import AuditLog, Hypothesis, Investigation, Review, User
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.main import create_app
from app.reviews.service import review_hypothesis

NOW = datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC)


@pytest.fixture
def client(make_settings, sessions):
    with sessions.begin() as session:
        seed_services(session)
    settings = make_settings(auto_investigate=False)
    with TestClient(create_app(settings)) as test_client:
        yield test_client, settings


def _seed_user(sessions, *, username="sre-1", role="responder", is_active=True) -> User:
    with sessions.begin() as session:
        user = User(
            username=username,
            role=role,
            display_name="SRE Responder",
            is_active=is_active,
        )
        session.add(user)
        session.flush()
        return user


def _seed_investigation_with_hypothesis(
    sessions,
    settings,
    *,
    incident_id: str | None = None,
    inv_status: str = "done",
    hyp_status: str = "evidence_verified",
    service: str = "payment",
    category: str = "deployment_regression",
    created_at: datetime = NOW,
) -> tuple[str, str, str]:
    with sessions.begin() as session:
        if incident_id is None:
            res = ingest_alert(
                session,
                AlertIn(
                    name="HighErrorRate",
                    service=service,
                    severity="critical",
                    source="prometheus",
                    starts_at=created_at,
                ),
                settings=settings,
                now=created_at,
            )
            incident_id = res.incident.id
        inv = Investigation(
            incident_id=incident_id,
            status=inv_status,
            mode="live",
            trigger="manual",
            started_at=created_at,
            finished_at=created_at
            if inv_status in ("done", "degraded", "failed")
            else None,
            created_at=created_at,
        )
        session.add(inv)
        session.flush()
        hyp = Hypothesis(
            investigation_id=inv.id,
            rank=1,
            service=service,
            category=category,
            mechanism="payment 1.5.0 rounding error",
            causality_note="started right after rollout",
            confirm_by="check JPY checkout",
            llm_confidence="high",
            final_score=0.92,
            final_level="high",
            status=hyp_status,
        )
        session.add(hyp)
        session.flush()
        return incident_id, str(inv.id), str(hyp.id)


# ------------------------------------------------------------------ allowed transitions & events


@pytest.mark.parametrize(
    ("start_status", "payload", "expected_status"),
    [
        (
            "evidence_verified",
            {"verdict": "confirm", "note": ""},
            "human_confirmed",
        ),
        (
            "evidence_verified",
            {
                "verdict": "correct",
                "corrected_service": "order",
                "corrected_category": "config_error",
                "note": "Root cause was order timeout config",
            },
            "human_corrected",
        ),
        (
            "evidence_verified",
            {"verdict": "reject", "note": "Metrics stayed flat"},
            "human_rejected",
        ),
        (
            "proposed",
            {
                "verdict": "correct",
                "corrected_service": "catalog",
                "corrected_category": "database_slow_query",
                "note": "Catalog slow query caused cascade",
            },
            "human_corrected",
        ),
        (
            "unsupported",
            {"verdict": "reject", "note": "No supporting telemetry"},
            "human_rejected",
        ),
        (
            "unsupported",
            {
                "verdict": "correct",
                "corrected_service": "order",
                "corrected_category": "config_error",
                "note": "The order timeout was lowered",
            },
            "human_corrected",
        ),
    ],
)
def test_allowed_review_transitions_and_read_side(
    client, sessions, database_url, start_status, payload, expected_status
):
    test_client, settings = client
    user = _seed_user(sessions)
    inc_id, inv_id, hyp_id = _seed_investigation_with_hypothesis(
        sessions, settings, hyp_status=start_status
    )

    before = test_client.get(f"/api/investigations/{inv_id}").json()
    before_hyp = before["hypotheses"][0]
    assert before_hyp["review"] is None
    expected_allowed = {
        "evidence_verified": ["confirm", "correct", "reject"],
        "proposed": ["correct"],
        "unsupported": ["correct", "reject"],
    }[start_status]
    assert before_hyp["allowed_verdicts"] == expected_allowed

    dsn = (
        make_url(database_url)
        .set(drivername="postgresql")
        .render_as_string(hide_password=False)
    )
    with psycopg.connect(dsn, autocommit=True) as listener:
        listener.execute(f"LISTEN {events.CHANNEL};")

        resp = test_client.post(f"/api/hypotheses/{hyp_id}/review", json=payload)
        assert resp.status_code == 200, resp.text
        post_hyp = resp.json()["hypothesis"]

        notifies = list(listener.notifies(timeout=1.0))
        assert len(notifies) == 1
        ev = json.loads(notifies[0].payload)
        assert ev["incident_id"] == inc_id
        assert ev["event"] == "hypothesis.updated"
        assert ev["data"] == {
            "investigation_id": inv_id,
            "hypothesis_id": hyp_id,
            "rank": 1,
            "status": expected_status,
        }

    assert post_hyp["status"] == expected_status
    assert post_hyp["allowed_verdicts"] == []
    assert post_hyp["service"] == "payment"
    assert post_hyp["category"] == "deployment_regression"
    assert post_hyp["mechanism"] == "payment 1.5.0 rounding error"
    assert post_hyp["confidence"] == {"level": "high", "score": 0.92}
    assert post_hyp["review"]["verdict"] == payload["verdict"]
    assert post_hyp["review"]["user"] == {"id": str(user.id), "name": "SRE Responder"}
    assert post_hyp["review"]["corrected_service"] == payload.get("corrected_service")
    assert post_hyp["review"]["corrected_category"] == payload.get("corrected_category")

    # GET /api/investigations/{id} matches POST /review hypothesis shape identically
    after = test_client.get(f"/api/investigations/{inv_id}").json()
    assert after["hypotheses"][0] == post_hyp

    with sessions() as session:
        rev = session.scalars(select(Review)).one()
        assert rev.user_id == user.id
        assert rev.verdict == payload["verdict"]
        audit_row = session.scalars(select(AuditLog)).one()
        assert audit_row.event == "hypothesis.reviewed"
        assert audit_row.actor == "user"
        assert audit_row.actor_user_id == user.id
        assert "note" not in audit_row.payload
        assert audit_row.payload["note_len"] == len(payload["note"].strip())


def test_review_rollback_does_not_publish_event(sessions, database_url, make_settings):
    with sessions.begin() as session:
        seed_services(session)
    settings = make_settings(auto_investigate=False)
    user = _seed_user(sessions)
    _, _, hyp_id = _seed_investigation_with_hypothesis(sessions, settings)

    dsn = (
        make_url(database_url)
        .set(drivername="postgresql")
        .render_as_string(hide_password=False)
    )
    with psycopg.connect(dsn, autocommit=True) as listener:
        listener.execute(f"LISTEN {events.CHANNEL};")
        session = sessions()
        try:
            review_hypothesis(
                session,
                hyp_id,
                verdict="confirm",
                note="rolling back",
                user=user,
            )
            session.rollback()
        finally:
            session.close()
        assert list(listener.notifies(timeout=0.2)) == []


# ------------------------------------------------------------------ error cases & auth


def test_review_requires_seeded_active_responder(client, sessions):
    test_client, settings = client
    _, _, hyp_id = _seed_investigation_with_hypothesis(sessions, settings)

    # No user at all -> 503
    r1 = test_client.post(
        f"/api/hypotheses/{hyp_id}/review", json={"verdict": "confirm"}
    )
    assert r1.status_code == 503

    # Inactive responder or viewer -> still 503
    _seed_user(sessions, username="viewer-1", role="viewer", is_active=True)
    _seed_user(sessions, username="inactive-1", role="responder", is_active=False)
    r2 = test_client.post(
        f"/api/hypotheses/{hyp_id}/review", json={"verdict": "confirm"}
    )
    assert r2.status_code == 503


def test_review_404_and_422_validation_cases(client, sessions):
    test_client, settings = client
    _seed_user(sessions)
    _, _, hyp_id = _seed_investigation_with_hypothesis(sessions, settings)

    # 404 unknown / bad uuid
    assert (
        test_client.post(
            "/api/hypotheses/00000000-0000-0000-0000-000000000000/review",
            json={"verdict": "confirm"},
        ).status_code
        == 404
    )
    assert (
        test_client.post(
            "/api/hypotheses/not-a-uuid/review",
            json={"verdict": "confirm"},
        ).status_code
        == 404
    )

    invalid_bodies = [
        {"verdict": "approve"},
        {"verdict": "correct", "note": "missing both"},
        {"verdict": "correct", "corrected_service": "order", "note": "missing cat"},
        {
            "verdict": "correct",
            "corrected_category": "config_error",
            "note": "missing svc",
        },
        {
            "verdict": "correct",
            "corrected_service": "unknown_svc",
            "corrected_category": "config_error",
            "note": "bad svc",
        },
        {
            "verdict": "correct",
            "corrected_service": "payment",
            "corrected_category": "deployment_regression",
            "note": "same pair",
        },
        {
            "verdict": "confirm",
            "corrected_service": "order",
            "note": "unexpected service",
        },
        {
            "verdict": "reject",
            "corrected_category": "config_error",
            "note": "unexpected cat",
        },
        {"verdict": "reject", "note": "   "},
        {"verdict": "reject"},
        {
            "verdict": "correct",
            "corrected_service": "order",
            "corrected_category": "config_error",
            "note": "   ",
        },
        {"verdict": "confirm", "note": "x" * 2001},
    ]
    for body in invalid_bodies:
        resp = test_client.post(f"/api/hypotheses/{hyp_id}/review", json=body)
        assert resp.status_code == 422, (body, resp.text)
        assert resp.json()["error"]["code"] == "validation_error"
        if body.get("corrected_service") == "payment":
            assert "use confirm" in resp.json()["error"]["message"]


def test_review_409_not_finished_stale_and_invalid_transition(client, sessions):
    test_client, settings = client
    _seed_user(sessions)

    # Non-finished investigations -> 409 investigation_not_finished
    for idx, bad_status in enumerate(("queued", "collecting", "failed")):
        _, inv_id, hyp_id = _seed_investigation_with_hypothesis(
            sessions,
            settings,
            inv_status=bad_status,
            created_at=NOW + timedelta(minutes=10 * idx),
        )
        resp = test_client.post(
            f"/api/hypotheses/{hyp_id}/review", json={"verdict": "confirm"}
        )
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "investigation_not_finished"
        inv_detail = test_client.get(f"/api/investigations/{inv_id}").json()
        assert inv_detail["hypotheses"][0]["allowed_verdicts"] == []

    # Stale investigation (a newer one found a different cause)
    t_stale = NOW + timedelta(minutes=40)
    inc_id, old_inv_id, old_hyp_id = _seed_investigation_with_hypothesis(
        sessions, settings, inv_status="done", created_at=t_stale
    )
    _seed_investigation_with_hypothesis(
        sessions,
        settings,
        incident_id=inc_id,
        category="config_error",  # only a different answer makes the older one stale
        created_at=t_stale + timedelta(minutes=3),
    )
    stale_resp = test_client.post(
        f"/api/hypotheses/{old_hyp_id}/review", json={"verdict": "confirm"}
    )
    assert stale_resp.status_code == 409
    assert stale_resp.json()["error"]["code"] == "stale_investigation"
    old_detail = test_client.get(f"/api/investigations/{old_inv_id}").json()
    assert old_detail["hypotheses"][0]["allowed_verdicts"] == []

    # Invalid transitions with allowed_verdicts in error body
    _, _, hyp_unsup = _seed_investigation_with_hypothesis(
        sessions,
        settings,
        hyp_status="unsupported",
        created_at=NOW + timedelta(minutes=60),
    )
    r_unsup = test_client.post(
        f"/api/hypotheses/{hyp_unsup}/review", json={"verdict": "confirm"}
    )
    assert r_unsup.status_code == 409
    assert r_unsup.json()["error"] == {
        "code": "invalid_transition",
        "message": r_unsup.json()["error"]["message"],
        "allowed_verdicts": ["correct", "reject"],
    }

    _, _, hyp_prop = _seed_investigation_with_hypothesis(
        sessions,
        settings,
        hyp_status="proposed",
        created_at=NOW + timedelta(minutes=70),
    )
    r_prop = test_client.post(
        f"/api/hypotheses/{hyp_prop}/review", json={"verdict": "confirm"}
    )
    assert r_prop.status_code == 409
    assert r_prop.json()["error"]["code"] == "invalid_transition"
    assert r_prop.json()["error"]["allowed_verdicts"] == ["correct"]

    # Review twice -> second fails with allowed_verdicts: []
    _, _, hyp_ev = _seed_investigation_with_hypothesis(
        sessions,
        settings,
        hyp_status="evidence_verified",
        created_at=NOW + timedelta(minutes=80),
    )
    assert (
        test_client.post(
            f"/api/hypotheses/{hyp_ev}/review", json={"verdict": "confirm"}
        ).status_code
        == 200
    )
    r_twice = test_client.post(
        f"/api/hypotheses/{hyp_ev}/review",
        json={"verdict": "reject", "note": "changed mind"},
    )
    assert r_twice.status_code == 409
    assert r_twice.json()["error"]["code"] == "invalid_transition"
    assert r_twice.json()["error"]["allowed_verdicts"] == []


def test_an_unknown_answer_can_be_corrected_but_not_confirmed(client, sessions):
    test_client, settings = client
    _seed_user(sessions)
    _, inv_id, hyp_id = _seed_investigation_with_hypothesis(
        sessions, settings, hyp_status="unsupported", category="unknown"
    )
    url = f"/api/hypotheses/{hyp_id}/review"

    confirm = test_client.post(url, json={"verdict": "confirm"})
    assert confirm.status_code == 409
    assert confirm.json()["error"]["code"] == "invalid_transition"

    correct = {
        "verdict": "correct",
        "corrected_service": "payment",
        "corrected_category": "deployment_regression",
        "note": "The 1.5.0 rollout broke rounding",
    }
    assert test_client.post(url, json=correct).status_code == 200
    (hyp,) = test_client.get(f"/api/investigations/{inv_id}").json()["hypotheses"]
    assert hyp["status"] == "human_corrected"
    assert hyp["category"] == "unknown"  # the AI's own answer is kept
    assert hyp["review"]["corrected_category"] == "deployment_regression"


# ------------------------------------------------------------------ concurrency & audit chain


def test_concurrent_reviews_one_wins_one_conflicts(client, sessions):
    test_client, settings = client
    _seed_user(sessions)
    _, _, hyp_id = _seed_investigation_with_hypothesis(sessions, settings)

    barrier = threading.Barrier(2)
    statuses: list[int] = []
    lock = threading.Lock()

    def submit() -> None:
        barrier.wait(timeout=10)
        resp = test_client.post(
            f"/api/hypotheses/{hyp_id}/review", json={"verdict": "confirm"}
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
        assert session.scalar(select(func.count()).select_from(Review)) == 1
        assert session.scalar(select(func.count()).select_from(AuditLog)) == 1


def test_audit_hash_chain_recomputes_across_three_rows(client, sessions):
    test_client, settings = client
    _seed_user(sessions)

    for idx in range(3):
        _, _, hyp_id = _seed_investigation_with_hypothesis(
            sessions, settings, created_at=NOW + timedelta(minutes=idx)
        )
        resp = test_client.post(
            f"/api/hypotheses/{hyp_id}/review",
            json={"verdict": "confirm", "note": f"review #{idx + 1}"},
        )
        assert resp.status_code == 200

    with sessions() as session:
        rows = session.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    assert len(rows) == 3

    expected_prev = audit.GENESIS_PREV_HASH
    for row in rows:
        assert row.prev_hash == expected_prev
        recomputed = audit.compute_hash(
            row.prev_hash,
            at=row.at,
            actor=row.actor,
            event=row.event,
            entity=row.entity,
            entity_id=row.entity_id,
            payload=row.payload,
        )
        assert row.hash == recomputed
        expected_prev = row.hash
