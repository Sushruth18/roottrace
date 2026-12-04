"""GET /api/evidence, GET /api/evidence/{id}, and GET /api/llm-calls."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.db.models import (
    EvidenceItem,
    Hypothesis,
    HypothesisEvidence,
    LlmCall,
)
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.investigations.service import start_investigation
from app.main import create_app

NOW = datetime(2026, 12, 4, 14, 0, 0, tzinfo=UTC)


@pytest.fixture
def api_client(make_settings, sessions):
    with sessions.begin() as session:
        seed_services(session)
    settings = make_settings(auto_investigate=False)
    with TestClient(create_app(settings)) as client:
        yield client, settings


def _seed_two_investigations(sessions, settings) -> tuple[str, str]:
    with sessions.begin() as session:
        res = ingest_alert(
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
        )
        inc_id = res.incident.id
        inv_a, _ = start_investigation(session, inc_id, settings=settings, now=NOW)
        inv_a.status = "done"
        inv_b, _ = start_investigation(
            session, inc_id, settings=settings, now=NOW + timedelta(minutes=3)
        )
        inv_b.status = "done"

        session.add_all(
            [
                EvidenceItem(
                    investigation_id=inv_a.id,
                    id="E-M-001",
                    type="metric",
                    service="payment",
                    ts_start=NOW,
                    ts_end=NOW + timedelta(minutes=5),
                    summary={"text": "inv A payment 5xx"},
                    query="rate(http_5xx[1m])",
                    source_url="http://localhost:9090/graph",
                ),
                EvidenceItem(
                    investigation_id=inv_a.id,
                    id="E-L-001",
                    type="log_cluster",
                    service="order",
                    summary={"text": "inv A order logs"},
                    query='{service_name="order"}',
                ),
                EvidenceItem(
                    investigation_id=inv_b.id,
                    id="E-M-001",
                    type="metric",
                    service="order",
                    ts_start=NOW,
                    ts_end=NOW + timedelta(minutes=5),
                    summary={"text": "inv B order 5xx"},
                    query="rate(order_5xx[1m])",
                ),
            ]
        )
        session.flush()

        hyp_a = Hypothesis(
            investigation_id=inv_a.id,
            rank=1,
            service="payment",
            category="deployment_regression",
            mechanism="m",
        )
        hyp_b = Hypothesis(
            investigation_id=inv_b.id,
            rank=1,
            service="order",
            category="dependency_unavailable",
            mechanism="m",
        )
        session.add_all([hyp_a, hyp_b])
        session.flush()

        session.add_all(
            [
                HypothesisEvidence(
                    hypothesis_id=hyp_a.id,
                    investigation_id=inv_a.id,
                    evidence_id="E-M-001",
                    relation="supports",
                    claim="payment 5xx",
                    verification="verified",
                ),
                HypothesisEvidence(
                    hypothesis_id=hyp_b.id,
                    investigation_id=inv_b.id,
                    evidence_id="E-M-001",
                    relation="contradicts",
                    claim="order 5xx",
                    verification="contradicted",
                ),
            ]
        )

        session.add_all(
            [
                LlmCall(
                    id="call-a1",
                    investigation_id=str(inv_a.id),
                    purpose="investigate",
                    model="gemini-3.5-flash-lite",
                    attempt=1,
                    status="http_error",
                    http_code=503,
                    latency_ms=400,
                    input_tokens=1000,
                    output_tokens=0,
                    thinking_tokens=0,
                    est_cost_usd=0.0001,
                    pack_bytes=4096,
                    created_at=NOW,
                ),
                LlmCall(
                    id="call-a2",
                    investigation_id=str(inv_a.id),
                    purpose="investigate",
                    model="gemini-3.5-flash-lite",
                    attempt=2,
                    status="ok",
                    http_code=200,
                    latency_ms=1100,
                    input_tokens=1200,
                    output_tokens=300,
                    thinking_tokens=50,
                    est_cost_usd=0.0004,
                    pack_bytes=4096,
                    created_at=NOW + timedelta(seconds=2),
                ),
                LlmCall(
                    id="call-b1",
                    investigation_id=str(inv_b.id),
                    purpose="followup",
                    model="gemini-3.5-flash-lite",
                    attempt=1,
                    status="ok",
                    http_code=200,
                    latency_ms=900,
                    input_tokens=500,
                    output_tokens=100,
                    thinking_tokens=None,
                    est_cost_usd=None,
                    pack_bytes=1024,
                    created_at=NOW + timedelta(minutes=3),
                ),
            ]
        )
        return str(inv_a.id), str(inv_b.id)


def test_evidence_list_detail_and_isolation(api_client, sessions):
    client, settings = api_client
    inv_a, inv_b = _seed_two_investigations(sessions, settings)

    # Missing investigation_id on /api/evidence/{id} -> 400
    missing = client.get("/api/evidence/E-M-001")
    assert missing.status_code == 400
    assert missing.json()["error"]["code"] == "bad_request"

    # Bad UUID -> 400
    assert (
        client.get("/api/evidence/E-M-001?investigation_id=not-uuid").status_code == 400
    )

    # Isolation: E-M-001 in inv A vs inv B
    item_a = client.get(f"/api/evidence/E-M-001?investigation_id={inv_a}")
    assert item_a.status_code == 200
    assert item_a.json() == {
        "id": "E-M-001",
        "investigation_id": inv_a,
        "type": "metric",
        "service": "payment",
        "ts_start": "2026-12-04T14:00:00Z",
        "ts_end": "2026-12-04T14:05:00Z",
        "summary": {"text": "inv A payment 5xx"},
        "query": "rate(http_5xx[1m])",
        "source_url": "http://localhost:9090/graph",
        "verification": "verified",
    }

    item_b = client.get(f"/api/evidence/E-M-001?investigation_id={inv_b}")
    assert item_b.status_code == 200
    assert item_b.json()["investigation_id"] == inv_b
    assert item_b.json()["service"] == "order"
    assert item_b.json()["summary"] == {"text": "inv B order 5xx"}
    assert item_b.json()["verification"] == "contradicted"

    # E-L-001 exists in A only, never shows up for B
    assert (
        client.get(f"/api/evidence/E-L-001?investigation_id={inv_b}").status_code == 404
    )
    list_b = client.get(f"/api/evidence?investigation_id={inv_b}").json()
    assert [(i["id"], i["investigation_id"]) for i in list_b] == [("E-M-001", inv_b)]

    # Uncited item in A has verification=None and keeps its query
    uncited = client.get(f"/api/evidence/E-L-001?investigation_id={inv_a}").json()
    assert uncited["verification"] is None
    assert uncited["query"] == '{service_name="order"}'

    # Filtering on /api/evidence
    filtered = client.get(
        f"/api/evidence?investigation_id={inv_a}&type=log_cluster&service=order"
    ).json()
    assert [i["id"] for i in filtered] == ["E-L-001"]


def test_llm_calls_list_and_totals(api_client, sessions):
    client, settings = api_client
    inv_a, inv_b = _seed_two_investigations(sessions, settings)

    resp_a = client.get(f"/api/llm-calls?investigation_id={inv_a}")
    assert resp_a.status_code == 200
    data_a = resp_a.json()
    assert [c["id"] for c in data_a["llm_calls"]] == ["call-a1", "call-a2"]
    assert data_a["totals"] == {
        "calls": 2,
        "input_tokens": 2200,
        "output_tokens": 300,
        "thinking_tokens": 50,
        "est_cost_usd": 0.0005,
    }

    resp_b = client.get(f"/api/llm-calls?investigation_id={inv_b}")
    assert resp_b.status_code == 200
    data_b = resp_b.json()
    assert [c["id"] for c in data_b["llm_calls"]] == ["call-b1"]
    assert data_b["totals"] == {
        "calls": 1,
        "input_tokens": 500,
        "output_tokens": 100,
        "thinking_tokens": 0,
        "est_cost_usd": None,
    }

    assert client.get("/api/llm-calls?investigation_id=").status_code == 400
    all_resp = client.get("/api/llm-calls").json()
    assert all_resp["totals"]["calls"] == 3
