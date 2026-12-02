"""Models against a migrated database."""

from __future__ import annotations

import re
from dataclasses import fields
from datetime import UTC, datetime
from typing import get_args

import pytest
from backend.app.ai import llm_calls as ai_llm_calls
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core import domain
from app.db.models import (
    Alert,
    EvidenceItem,
    Hypothesis,
    HypothesisEvidence,
    Incident,
    Investigation,
    LlmCall,
    Service,
)
from app.db.seed import SERVICE_DEPENDENCIES, seed_services

NOW = datetime(2026, 11, 30, 10, 9, 20, tzinfo=UTC)


def _investigation(session, *evidence_ids: str) -> Investigation:
    incident = Incident(title="Checkout 5xx")
    session.add(incident)
    session.flush()
    investigation = Investigation(incident_id=incident.id)
    session.add(investigation)
    session.flush()
    types = {"M": "metric", "L": "log_cluster", "C": "change"}
    session.add_all(
        EvidenceItem(
            investigation_id=investigation.id,
            id=evidence_id,
            type=types[evidence_id[2]],
            service="payment",
            summary={"text": "something happened"},
        )
        for evidence_id in evidence_ids
    )
    session.flush()
    return investigation


def _hypothesis(session, investigation: Investigation) -> Hypothesis:
    hypothesis = Hypothesis(
        investigation_id=investigation.id,
        rank=1,
        service="payment",
        category="deployment_regression",
        mechanism="The new version fails some charges.",
        llm_confidence="high",
    )
    session.add(hypothesis)
    session.flush()
    return hypothesis


def _cite(hypothesis: Hypothesis, investigation_id, evidence_id: str):
    return HypothesisEvidence(
        hypothesis_id=hypothesis.id,
        investigation_id=investigation_id,
        evidence_id=evidence_id,
        relation="supports",
        claim="shows the error",
    )


def test_incident_with_alerts(sessions):
    with sessions.begin() as session:
        incident = Incident(title="Checkout 5xx", services=["gateway", "payment"])
        incident.alerts = [
            Alert(fingerprint=name, name="HighErrorRate", service=name, starts_at=NOW)
            for name in ("gateway", "payment")
        ]
        session.add(incident)

    with sessions() as session:
        stored = session.scalars(select(Incident)).one()
        assert re.fullmatch(r"INC-\d{4,}", stored.id)
        assert stored.status == "open"
        assert all(alert.received_at for alert in stored.alerts)
        assert stored.services == ["gateway", "payment"]
        assert stored.opened_at.tzinfo is not None
        assert {alert.fingerprint for alert in stored.alerts} == {"gateway", "payment"}
        assert all(alert.status == "firing" for alert in stored.alerts)


@pytest.mark.parametrize(("last", "expected"), [(0, "INC-0001"), (9999, "INC-10000")])
def test_incident_id_format(sessions, last, expected):
    with sessions.begin() as session:
        session.execute(
            text("SELECT setval('incident_number_seq', :next, false)"),
            {"next": last + 1},
        )
        incident = Incident(title="x")
        session.add(incident)
        session.flush()
        assert incident.id == expected


def test_hypothesis_cites_two_evidence_items(sessions):
    with sessions.begin() as session:
        investigation = _investigation(session, "E-M-004", "E-L-002")
        hypothesis = _hypothesis(session, investigation)
        session.add_all(
            _cite(hypothesis, investigation.id, evidence_id)
            for evidence_id in ("E-M-004", "E-L-002")
        )

    with sessions() as session:
        rows = session.scalars(select(HypothesisEvidence)).all()
        assert sorted(row.evidence_id for row in rows) == ["E-L-002", "E-M-004"]
        assert {row.verification for row in rows} == {"unverified"}


def test_evidence_ids_are_unique_per_investigation_only(sessions):
    with sessions.begin() as session:
        _investigation(session, "E-M-001")
        _investigation(session, "E-M-001")
    with sessions() as session:
        assert len(session.scalars(select(EvidenceItem)).all()) == 2


def test_cannot_cite_evidence_of_another_investigation(sessions):
    with sessions.begin() as session:
        mine = _investigation(session, "E-M-001")
        other = _investigation(session, "E-M-002")
        hypothesis = _hypothesis(session, mine)

    # The ID exists, but only in the other investigation.
    with (
        pytest.raises(IntegrityError, match="fk_hypothesis_evidence_evidence_item"),
        sessions.begin() as session,
    ):
        session.add(_cite(hypothesis, mine.id, "E-M-002"))

    # Borrowing the other investigation's id does not work either.
    with (
        pytest.raises(IntegrityError, match="fk_hypothesis_evidence_hypothesis"),
        sessions.begin() as session,
    ):
        session.add(_cite(hypothesis, other.id, "E-M-002"))


@pytest.mark.parametrize(
    "item",
    [
        {"id": "E-X-001", "type": "metric"},
        {"id": "E-M-1", "type": "metric"},
        {"id": "E-M-001", "type": "guess"},
    ],
)
def test_bad_evidence_is_rejected(sessions, item):
    with pytest.raises(IntegrityError), sessions.begin() as session:
        investigation = _investigation(session)
        session.add(EvidenceItem(investigation_id=investigation.id, **item))


def test_llm_calls_table_accepts_what_tg_logs(sessions):
    columns = set(LlmCall.__table__.columns.keys())
    assert {field.name for field in fields(ai_llm_calls.LlmCall)} <= columns
    assert domain.LLM_PURPOSES == get_args(ai_llm_calls.Purpose)
    assert domain.LLM_CALL_STATUSES == get_args(ai_llm_calls.CallStatus)

    record = ai_llm_calls.LlmCall(
        id="3f0c8c1e-8f4e-4f55-9a43-0a5d2a3c9d11",
        investigation_id="inv-1",  # no such investigation: still accepted
        purpose="investigate",
        model="some-model",
        attempt=1,
        status="blocked_quota",
        http_code=None,
        latency_ms=None,
        input_tokens=None,
        output_tokens=None,
        thinking_tokens=None,
        est_cost_usd=None,
        pack_bytes=1234,
        created_at=NOW,
    )
    values = {field.name: getattr(record, field.name) for field in fields(record)}
    with sessions.begin() as session:
        session.add(LlmCall(**values))
    with sessions() as session:
        assert session.get(LlmCall, record.id).created_at == NOW


def test_seed_services_is_repeatable(sessions):
    for _ in range(2):
        with sessions.begin() as session:
            assert seed_services(session) == 7
    with sessions() as session:
        stored = {s.name: s.depends_on for s in session.scalars(select(Service))}
    assert stored == SERVICE_DEPENDENCIES
    assert set(stored) == set(domain.SERVICES)
