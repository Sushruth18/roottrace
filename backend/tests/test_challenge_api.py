"""GET /api/investigations/{id}/challenge, on the throwaway database."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.challenge.schemas import ChallengeOut
from app.core import domain
from app.db.models import (
    AuditLog,
    Base,
    EvidenceItem,
    Hypothesis,
    Incident,
    Investigation,
)
from app.db.seed import seed_services
from app.main import create_app

COVERAGE = {
    s: dict.fromkeys(("metrics", "logs", "traces", "events"), "available")
    for s in domain.SERVICES
}
GAP_TEXT = (
    "order calls payment: median time lost between caller and service per call 2.0 ms "
    "before, 900.0 ms during the incident; payment's own work 9.0 ms before, 9.0 ms "
    "during"
)
GAP = {
    "text": GAP_TEXT,
    "data": {
        "baseline": {"median": 2.0, "samples": 30},
        "window": {"median": 900.0, "samples": 30},
    },
}


@pytest.fixture
def client(sessions, make_settings):
    with TestClient(create_app(make_settings(auto_investigate=False))) as test_client:
        yield test_client


def store(
    sessions, *, answer=("payment", "network_latency"), items=(), status="done", **inv
) -> str:
    with sessions.begin() as session:
        seed_services(session)
        incident = Incident(id="INC-0001", title="t", severity="critical")
        session.add(incident)
        session.flush()
        row = Investigation(incident_id=incident.id, status=status, **inv)
        session.add(row)
        session.flush()
        for eid, kind, service, summary in items:
            session.add(
                EvidenceItem(
                    investigation_id=row.id,
                    id=eid,
                    type=kind,
                    service=service,
                    summary=summary,
                )
            )
        if answer:
            session.add(
                Hypothesis(
                    investigation_id=row.id,
                    rank=1,
                    service=answer[0],
                    category=answer[1],
                    mechanism="m",
                    status="human_rejected",
                )
            )
        return str(row.id)


def ask(client, investigation_id, service="order", category="cpu_saturation"):
    return client.get(
        f"/api/investigations/{investigation_id}/challenge",
        params={"service": service, "category": category},
    )


def test_compares_the_stored_answer_with_the_suspect(client, sessions):
    inv = store(
        sessions, items=[("E-M-001", "metric", "payment", GAP)], coverage=COVERAGE
    )
    got = ask(client, inv, "payment", "cpu_saturation")
    assert got.status_code == 200
    body = ChallengeOut.model_validate(got.json())
    assert body.investigation_id == inv
    # A review does not change the AI's answer; it shows in the status only.
    assert (body.answer.service, body.answer.category) == ("payment", "network_latency")
    assert body.answer.status == "human_rejected"
    assert body.answer.found == 2
    assert body.answer.signs[0].evidence_ids == ["E-M-001"]
    assert body.challenger.speaks_against == 1
    assert body.comparison.outcome == "answer_better"


def test_reads_only(client, sessions):
    inv = store(sessions, items=[("E-M-001", "metric", "payment", GAP)])

    def rows():
        with sessions() as session:
            return {
                t.name: session.scalar(select(func.count()).select_from(t))
                for t in Base.metadata.sorted_tables
            }

    before = rows()
    assert AuditLog.__tablename__ in before
    assert ask(client, inv).status_code == 200
    assert rows() == before


@pytest.mark.parametrize("bad", ["nope", str(uuid.uuid4())])
def test_unknown_investigation_is_404(client, bad):
    got = ask(client, bad)
    assert got.status_code == 404
    assert got.json() == {
        "error": {"code": "not_found", "message": "investigation not found"}
    }


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"service": "order"},
        {"service": "nope", "category": "cpu_saturation"},
        {"service": "order", "category": "nope"},
    ],
)
def test_unknown_suspect_is_422(client, sessions, params):
    inv = store(sessions)
    got = client.get(f"/api/investigations/{inv}/challenge", params=params)
    assert got.status_code == 422
    assert got.json()["error"]["code"] == "validation_error"


def test_the_answer_itself_is_422(client, sessions):
    got = ask(client, store(sessions), "payment", "network_latency")
    assert got.status_code == 422
    assert "already the AI's answer" in got.json()["error"]["message"]


@pytest.mark.parametrize("status", ["degraded", "failed", "queued"])
def test_without_an_ai_answer(client, sessions, status):
    items = [("E-M-001", "metric", "payment", GAP)]
    inv = store(sessions, answer=None, status=status, items=items, coverage=COVERAGE)
    body = ask(client, inv, "payment", "network_latency").json()
    assert body["answer"] is None
    assert body["challenger"]["found"] == 2
    assert body["comparison"]["outcome"] == "cannot_compare"


def test_old_investigation_without_evidence_or_coverage(client, sessions):
    inv = store(sessions)
    for service in domain.SERVICES:
        for category in domain.FAULT_CATEGORIES:
            if (service, category) == ("payment", "network_latency"):
                continue
            body = ask(client, inv, service, category).json()
            assert body["comparison"]["outcome"] == "cannot_compare"
            for side in (body["answer"], body["challenger"]):
                assert {s["state"] for s in side["signs"]} <= {"no_data"}
