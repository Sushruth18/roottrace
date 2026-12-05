"""Investigations lifecycle, events, worker handler, dev loader, and API."""

from __future__ import annotations

import json
import sys
import threading
from datetime import UTC, datetime, timedelta
from types import ModuleType

import psycopg
import pytest
from conftest import BACKEND_DIR, REPO_ROOT
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from app.api.incidents import _latest_step_snapshot
from app.core import events
from app.db.models import (
    ChangeEvent,
    ConsideredChange,
    EvidenceItem,
    Hypothesis,
    HypothesisEvidence,
    Incident,
    Investigation,
    Job,
    LlmCall,
)
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.investigations.dev_load import FIXTURE_DATA_GAP, load_fixture_investigation
from app.investigations.service import (
    IncidentNotFoundError,
    InvalidTransitionError,
    report_step,
    start_investigation,
)
from app.main import create_app
from app.workers.handlers import register_handlers
from app.workers.loop import claim_job, run_job

NOW = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)


def _create_incident(sessions, settings, *, ago_minutes: float = 0) -> str:
    at = NOW - timedelta(minutes=ago_minutes)
    with sessions.begin() as session:
        seed_services(session)
        res = ingest_alert(
            session,
            AlertIn(
                name="HighErrorRate",
                service="payment",
                severity="critical",
                source="prometheus",
                starts_at=at,
            ),
            settings=settings,
            now=at,
        )
        return res.incident.id


# ------------------------------------------------------------------ lifecycle


def test_start_investigation_dedup_and_retrigger(sessions, make_settings):
    settings = make_settings(auto_investigate=False, telemetry_source="bundle:r-001")
    incident_id = _create_incident(sessions, settings)

    with sessions.begin() as session:
        first, created = start_investigation(
            session, incident_id, reason="initial", trigger="manual", settings=settings
        )
        assert created is True
        assert first.status == "queued"
        assert first.mode == "bundle"
        assert first.reason == "initial"
        assert first.trigger == "manual"
        assert first.started_at is None

    # Second call while queued returns same investigation
    with sessions.begin() as session:
        again, created_again = start_investigation(
            session, incident_id, reason="dup", trigger="manual", settings=settings
        )
        assert created_again is False
        assert again.id == first.id

    # Advance to running step; still returns same investigation
    with sessions.begin() as session:
        report_step(session, first.id, "collecting")
    with sessions.begin() as session:
        running_again, created_running = start_investigation(
            session, incident_id, reason="dup2", trigger="manual", settings=settings
        )
        assert created_running is False
        assert running_again.id == first.id

    # Finish investigation; next call creates a new one
    with sessions.begin() as session:
        report_step(session, first.id, "done")
    with sessions.begin() as session:
        second, created_second = start_investigation(
            session, incident_id, reason="rerun", trigger="manual", settings=settings
        )
        assert created_second is True
        assert second.id != first.id

    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Investigation)) == 2
        assert session.scalar(select(func.count()).select_from(Job)) == 1
        job = session.scalars(select(Job)).one()
        assert job.dedupe_key == f"investigate:{incident_id}"


def test_start_investigation_10_threads_concurrent(sessions, make_settings):
    settings = make_settings(auto_investigate=False)
    incident_id = _create_incident(sessions, settings)

    barrier = threading.Barrier(10)
    results: list[tuple[str, bool]] = []
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait(timeout=10)
        with sessions.begin() as session:
            inv, created = start_investigation(
                session,
                incident_id,
                reason="concurrent",
                trigger="manual",
                settings=settings,
            )
        with lock:
            results.append((str(inv.id), created))

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    assert len(results) == 10
    assert sum(1 for _, created in results if created) == 1
    assert len({inv_id for inv_id, _ in results}) == 1
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Investigation)) == 1
        assert session.scalar(select(func.count()).select_from(Job)) == 1


def test_start_investigation_unknown_incident_raises(sessions, make_settings):
    settings = make_settings(auto_investigate=False)
    with pytest.raises(IncidentNotFoundError), sessions.begin() as session:
        start_investigation(session, "INC-9999", settings=settings)


def test_report_step_transitions_timestamps_and_invalid_moves(sessions, make_settings):
    settings = make_settings(auto_investigate=False)
    incident_id = _create_incident(sessions, settings)
    with sessions.begin() as session:
        inv, _ = start_investigation(session, incident_id, settings=settings)

    for step in ("collecting", "scoring", "gemini", "verifying"):
        with sessions.begin() as session:
            updated = report_step(session, inv.id, step)
            assert updated.status == step
            assert updated.started_at is not None
            assert updated.finished_at is None
        with sessions() as session:
            assert session.get(Incident, incident_id).status == "investigating"

    # Backwards and repeat transitions rejected
    with pytest.raises(InvalidTransitionError), sessions.begin() as session:
        report_step(session, inv.id, "scoring")
    with pytest.raises(InvalidTransitionError), sessions.begin() as session:
        report_step(session, inv.id, "verifying")

    # Done is terminal
    with sessions.begin() as session:
        done_inv = report_step(session, inv.id, "done")
        assert done_inv.finished_at is not None
    with sessions() as session:
        assert session.get(Incident, incident_id).status == "diagnosed"

    for next_step in ("collecting", "degraded", "failed", "done"):
        with pytest.raises(InvalidTransitionError), sessions.begin() as session:
            report_step(session, inv.id, next_step)


@pytest.mark.parametrize("terminal", ["degraded", "failed"])
def test_report_step_degraded_and_failed_are_terminal(
    sessions, make_settings, terminal
):
    settings = make_settings(auto_investigate=False)
    incident_id = _create_incident(sessions, settings)
    with sessions.begin() as session:
        inv, _ = start_investigation(session, incident_id, settings=settings)
    with sessions.begin() as session:
        report_step(session, inv.id, "collecting")
    with sessions.begin() as session:
        out = report_step(session, inv.id, terminal, {"reason": "test reason"})
        assert out.status == terminal
        assert out.finished_at is not None
        if terminal == "failed":
            assert out.error == "test reason"
    with pytest.raises(InvalidTransitionError), sessions.begin() as session:
        report_step(session, inv.id, "done")


def test_events_published_only_on_commit(sessions, database_url, make_settings):
    settings = make_settings(auto_investigate=False)
    incident_id = _create_incident(sessions, settings)
    with sessions.begin() as session:
        inv, _ = start_investigation(session, incident_id, settings=settings)

    dsn = (
        make_url(database_url)
        .set(drivername="postgresql")
        .render_as_string(hide_password=False)
    )
    with psycopg.connect(dsn, autocommit=True) as listener:
        listener.execute(f"LISTEN {events.CHANNEL};")

        # Rolled-back transaction must NOT emit PG NOTIFY
        session = sessions()
        try:
            report_step(session, inv.id, "collecting")
            session.rollback()
        finally:
            session.close()
        assert list(listener.notifies(timeout=0.2)) == []

        # Committed transaction MUST emit PG NOTIFY with expected envelope
        with sessions.begin() as session:
            report_step(session, inv.id, "collecting", {"source": "live"})
        notifies = list(listener.notifies(timeout=1.0))
        assert len(notifies) == 1
        payload = json.loads(notifies[0].payload)
        assert payload["incident_id"] == incident_id
        assert payload["event"] == "investigation.step"
        assert payload["data"] == {
            "investigation_id": str(inv.id),
            "step": "collecting",
            "status": "collecting",
            "detail": {"source": "live"},
        }
        assert "id" in payload and "at" in payload


# ------------------------------------------------------------------ worker handler


def test_handler_missing_investigator_marks_failed_without_retry(
    sessions, make_settings, monkeypatch
):
    settings = make_settings(auto_investigate=False, job_max_attempts=3)
    incident_id = _create_incident(sessions, settings)
    with sessions.begin() as session:
        inv, _ = start_investigation(session, incident_id, settings=settings)

    monkeypatch.setitem(sys.modules, "app.ai.investigator", None)
    registry = register_handlers(settings)
    claimed = claim_job(sessions, "test:w1")
    run_job(sessions, claimed, settings, registry)

    with sessions() as session:
        job = session.get(Job, claimed.id)
        updated = session.get(Investigation, inv.id)
        incident = session.get(Incident, incident_id)
        assert job.status == "done"
        assert job.attempts == 1
        assert updated.status == "failed"
        assert updated.error == "investigator not available"
        assert updated.finished_at is not None
        assert incident.status == "open"


def test_handler_fake_investigator_runs_to_done(sessions, make_settings, monkeypatch):
    settings = make_settings(auto_investigate=False)
    incident_id = _create_incident(sessions, settings)
    with sessions.begin() as session:
        inv, _ = start_investigation(session, incident_id, settings=settings)

    seen_args: dict = {}
    fake_mod = ModuleType("app.ai.investigator")

    def fake_investigate(investigation_id, incident_id, source, report_step):
        seen_args["investigation_id"] = investigation_id
        seen_args["incident_id"] = incident_id
        seen_args["source"] = source
        for step in ("collecting", "scoring", "gemini", "verifying", "done"):
            report_step(step, {"step": step})

    fake_mod.investigate = fake_investigate
    monkeypatch.setitem(sys.modules, "app.ai.investigator", fake_mod)

    registry = register_handlers(settings)
    claimed = claim_job(sessions, "test:w1")
    run_job(sessions, claimed, settings, registry)

    assert seen_args["investigation_id"] == str(inv.id)
    assert seen_args["incident_id"] == incident_id
    with sessions() as session:
        job = session.get(Job, claimed.id)
        updated = session.get(Investigation, inv.id)
        assert job.status == "done"
        assert updated.status == "done"
        assert updated.started_at is not None
        assert updated.finished_at is not None


def test_handler_raising_investigator_marks_failed_no_retry(
    sessions, make_settings, monkeypatch
):
    settings = make_settings(auto_investigate=False, job_max_attempts=3)
    incident_id = _create_incident(sessions, settings)
    with sessions.begin() as session:
        inv, _ = start_investigation(session, incident_id, settings=settings)

    fake_mod = ModuleType("app.ai.investigator")

    def failing_investigate(report_step):
        report_step("collecting", None)
        raise RuntimeError("boom during scoring\nTraceback line ignored")

    fake_mod.investigate = failing_investigate
    monkeypatch.setitem(sys.modules, "app.ai.investigator", fake_mod)

    registry = register_handlers(settings)
    claimed = claim_job(sessions, "test:w1")
    run_job(sessions, claimed, settings, registry)

    with sessions() as session:
        job = session.get(Job, claimed.id)
        updated = session.get(Investigation, inv.id)
        assert job.status == "done"
        assert job.attempts == 1
        assert updated.status == "failed"
        assert updated.error == "RuntimeError: boom during scoring"
        assert "Traceback line ignored" not in (updated.error or "")


def test_handler_silent_return_without_terminal_step_marks_failed(
    sessions, make_settings, monkeypatch
):
    settings = make_settings(auto_investigate=False, job_max_attempts=3)
    incident_id = _create_incident(sessions, settings)
    with sessions.begin() as session:
        inv, _ = start_investigation(session, incident_id, settings=settings)

    fake_mod = ModuleType("app.ai.investigator")

    def incomplete_investigate(report_step):
        report_step("collecting", None)
        report_step("scoring", None)
        # Buggy investigator returns normally without a terminal step

    fake_mod.investigate = incomplete_investigate
    monkeypatch.setitem(sys.modules, "app.ai.investigator", fake_mod)

    registry = register_handlers(settings)
    claimed = claim_job(sessions, "test:w1")
    run_job(sessions, claimed, settings, registry)

    with sessions() as session:
        job = session.get(Job, claimed.id)
        updated = session.get(Investigation, inv.id)
        assert job.status == "done"
        assert job.attempts == 1
        assert updated.status == "failed"
        assert updated.error == "investigator returned without a final step"
        assert updated.finished_at is not None


# ------------------------------------------------------------------ auto trigger


def test_auto_investigate_true_respects_two_minute_rule(sessions, make_settings):
    settings = make_settings(auto_investigate=True)
    with sessions.begin() as session:
        seed_services(session)

    def send(service: str, at: datetime, name: str = "HighErrorRate"):
        with sessions.begin() as session:
            return ingest_alert(
                session,
                AlertIn(
                    name=name,
                    service=service,
                    severity="critical",
                    source="prometheus",
                    starts_at=at,
                ),
                settings=settings,
                now=at,
            )

    t0 = NOW
    first = send("order", t0)
    # Within 2 minutes -> no second investigation
    send("payment", t0 + timedelta(seconds=60))
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Investigation)) == 1
        assert session.scalar(select(func.count()).select_from(Job)) == 1
        inv = session.scalars(select(Investigation)).one()
        assert inv.trigger == "auto"

    # Complete the investigation, then send another alert > 2 minutes later
    with sessions.begin() as session:
        report_step(session, inv.id, "done", now=t0 + timedelta(seconds=90))
        session.query(Job).update({"status": "done"})
    send("gateway", t0 + timedelta(minutes=3), name="LatencyP95High")
    with sessions() as session:
        invs = session.scalars(
            select(Investigation).where(Investigation.incident_id == first.incident.id)
        ).all()
        assert len(invs) == 2


def test_auto_investigate_false_creates_none(sessions, make_settings):
    settings = make_settings(auto_investigate=False)
    _create_incident(sessions, settings)
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Investigation)) == 0
        assert session.scalar(select(func.count()).select_from(Job)) == 0


# ------------------------------------------------------------------ HTTP API


def test_api_start_conflict_404_and_full_detail(sessions, make_settings):
    settings = make_settings(auto_investigate=False)
    incident_id = _create_incident(sessions, settings)

    with TestClient(create_app(settings)) as client:
        # 404 on unknown incident
        missing = client.post("/api/incidents/INC-9999/investigations")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "not_found"

        # 202 queued
        started = client.post(
            f"/api/incidents/{incident_id}/investigations",
            json={"reason": "operator requested"},
        )
        assert started.status_code == 202, started.text
        body = started.json()
        inv_id = body["investigation_id"]
        assert body == {"investigation_id": inv_id, "status": "queued"}

        # 409 conflict while queued
        conflict = client.post(f"/api/incidents/{incident_id}/investigations")
        assert conflict.status_code == 409
        err = conflict.json()["error"]
        assert err["code"] == "investigation_running"
        assert inv_id in err["message"]

        # Seed hypotheses, citations, considered changes, llm_calls
        with sessions.begin() as session:
            inv = session.get(Investigation, inv_id)
            inv.status = "done"
            inv.started_at = NOW
            inv.finished_at = NOW + timedelta(seconds=12)
            inv.coverage = {"payment": {"metrics": "available"}}
            inv.candidates = [{"service": "payment", "score": 0.94}]
            inv.data_gaps = ["no cpu metric"]

            session.add(
                EvidenceItem(
                    investigation_id=inv.id,
                    id="E-M-001",
                    type="metric",
                    service="payment",
                    summary={"text": "5xx spike"},
                )
            )
            session.add(
                EvidenceItem(
                    investigation_id=inv.id,
                    id="E-T-001",
                    type="trace",
                    service="payment",
                    summary={"text": "USD succeeded"},
                )
            )
            session.flush()
            hyp = Hypothesis(
                investigation_id=inv.id,
                rank=1,
                service="payment",
                category="deployment_regression",
                mechanism="rounding bug",
                causality_note="started after rollout",
                confirm_by="check JPY charge",
                llm_confidence="high",
                final_score=0.91,
                final_level="high",
                status="evidence_verified",
                missing_evidence=["code diff"],
            )
            session.add(hyp)
            session.flush()
            session.add_all(
                [
                    HypothesisEvidence(
                        hypothesis_id=hyp.id,
                        investigation_id=inv.id,
                        evidence_id="E-M-001",
                        relation="supports",
                        claim="5xx rose",
                        verification="verified",
                    ),
                    HypothesisEvidence(
                        hypothesis_id=hyp.id,
                        investigation_id=inv.id,
                        evidence_id="E-T-001",
                        relation="contradicts",
                        claim="USD worked",
                        verification="contradicted",
                    ),
                ]
            )
            change = ChangeEvent(service="payment", kind="rollout", at=NOW)
            session.add(change)
            session.flush()
            session.add(
                ConsideredChange(
                    investigation_id=inv.id,
                    change_event_id=change.id,
                    verdict="likely_causal",
                    reason="rollout preceded errors",
                    evidence_id=None,
                )
            )
            session.add(
                LlmCall(
                    id="call-1",
                    investigation_id=str(inv.id),
                    purpose="investigate",
                    model="gemini-3.5-flash-lite",
                    attempt=1,
                    status="ok",
                    http_code=200,
                    latency_ms=1200,
                    input_tokens=500,
                    output_tokens=200,
                    thinking_tokens=50,
                    est_cost_usd=0.001,
                    pack_bytes=2048,
                )
            )

        # GET /api/investigations/{id}
        detail_resp = client.get(f"/api/investigations/{inv_id}")
        assert detail_resp.status_code == 200, detail_resp.text
        detail = detail_resp.json()
        assert detail["id"] == inv_id
        assert detail["incident_id"] == incident_id
        assert detail["status"] == "done"
        assert detail["reason"] == "operator requested"
        assert detail["trigger"] == "manual"
        assert detail["candidates"] == [{"service": "payment", "score": 0.94}]
        assert detail["data_gaps"] == ["no cpu metric"]
        assert detail["hallucinated_dropped"] is None  # no stored verifier section

        (hyp_out,) = detail["hypotheses"]
        assert hyp_out["service"] == "payment"
        assert hyp_out["confidence"] == {"level": "high", "score": 0.91}
        assert hyp_out["confidence_breakdown"] is None
        assert hyp_out["citations"] == [
            {
                "evidence_id": "E-T-001",
                "role": "contradiction",
                "claim": "USD worked",
                "verification": "contradicted",
            },
            {
                "evidence_id": "E-M-001",
                "role": "support",
                "claim": "5xx rose",
                "verification": "verified",
            },
        ]
        assert len(detail["considered_changes"]) == 1
        assert detail["considered_changes"][0]["verdict"] == "likely_causal"
        assert len(detail["llm_calls"]) == 1
        assert detail["llm_calls"][0]["model"] == "gemini-3.5-flash-lite"

        # GET /api/incidents/{id} & /investigations list
        inc_detail = client.get(f"/api/incidents/{incident_id}").json()
        assert inc_detail["latest_investigation"]["id"] == inv_id
        assert inc_detail["latest_investigation"]["status"] == "done"

        inv_list = client.get(f"/api/incidents/{incident_id}/investigations").json()
        assert len(inv_list) == 1 and inv_list[0]["id"] == inv_id

        # 404s on unknown / malformed ids
        assert client.get("/api/investigations/not-a-uuid").status_code == 404
        assert (
            client.get(
                "/api/investigations/00000000-0000-0000-0000-000000000000"
            ).status_code
            == 404
        )
        assert client.get("/api/incidents/INC-9999/investigations").status_code == 404


def test_api_reads_breakdown_and_dropped_count_from_the_verifier_section(
    sessions, make_settings
):
    """Keys as app.ai.investigator stores them in investigations.result["verifier"]."""
    settings = make_settings(auto_investigate=False)
    incident_id = _create_incident(sessions, settings)
    breakdown = {
        "verified_share": 1.0,
        "scorer_agreement": 0.5,
        "coverage": 0.75,
        "model_label": "high",
        "contradiction_penalty": 0.0,
    }
    with sessions.begin() as session:
        inv = Investigation(
            incident_id=incident_id,
            status="done",
            result={
                "verifier": {
                    "hallucinated_dropped": 0,  # zero is a value, not "absent"
                    "hypotheses": [
                        {"rank": 1, "confidence_breakdown": breakdown},
                        {"rank": 3, "confidence_breakdown": None},
                    ],
                }
            },
        )
        session.add(inv)
        session.flush()
        session.add_all(
            Hypothesis(
                investigation_id=inv.id,
                rank=rank,
                service=service,
                category="deployment_regression",
                mechanism="m",
                status="proposed",
            )
            for rank, service in ((1, "payment"), (2, "order"), (3, "gateway"))
        )
        inv_id = inv.id

    with TestClient(create_app(settings)) as client:
        detail = client.get(f"/api/investigations/{inv_id}").json()
    assert detail["hallucinated_dropped"] == 0
    assert [h["confidence_breakdown"] for h in detail["hypotheses"]] == [
        breakdown,
        None,  # rank 2 has no entry
        None,
    ]


def test_degraded_step_with_only_degraded_reason_reaches_the_api(
    sessions, make_settings
):
    """app.ai.investigator reports {"degraded_reason": ...} and nothing else."""
    settings = make_settings(auto_investigate=False)
    incident_id = _create_incident(sessions, settings)
    reason = "gemini 504 after 3 attempts"
    with sessions.begin() as session:
        inv, _ = start_investigation(session, incident_id, settings=settings)
        report_step(session, inv.id, "degraded", {"degraded_reason": reason})
        inv_id = str(inv.id)

    with TestClient(create_app(settings)) as client:
        detail = client.get(f"/api/investigations/{inv_id}").json()
        (listed,) = client.get(f"/api/incidents/{incident_id}/investigations").json()
        latest = client.get(f"/api/incidents/{incident_id}").json()
    assert detail["degraded_reason"] == reason
    assert detail["error"] is None
    assert listed["degraded_reason"] == reason
    assert latest["latest_investigation"]["degraded_reason"] == reason
    snapshot = _latest_step_snapshot(sessions, incident_id)
    assert snapshot["data"]["detail"] == {"reason": reason}


# ------------------------------------------------------------------ dev fixture loader


def test_dev_load_requires_env_and_loads_fixture(sessions, make_settings, monkeypatch):
    settings = make_settings(auto_investigate=False)
    incident_id = _create_incident(sessions, settings)
    fixture = BACKEND_DIR / "app" / "ai" / "fixtures" / "s7_example_answer.json"

    monkeypatch.delenv("RT_DEV_FIXTURES", raising=False)
    with pytest.raises(PermissionError), sessions.begin() as session:
        load_fixture_investigation(session, incident_id, fixture)

    monkeypatch.setenv("RT_DEV_FIXTURES", "true")
    with sessions.begin() as session:
        inv = load_fixture_investigation(session, incident_id, fixture)
        inv_id = inv.id

    with sessions() as session:
        loaded = session.get(Investigation, inv_id)
        assert loaded.status == "done"
        assert loaded.mode == "fixture"
        assert FIXTURE_DATA_GAP in loaded.data_gaps
        assert (
            session.scalar(
                select(func.count())
                .select_from(Hypothesis)
                .where(Hypothesis.investigation_id == inv_id)
            )
            == 2
        )


def test_investigation_telemetry_and_degraded_fields(sessions, make_settings):
    bundle_dir = REPO_ROOT / "eval" / "bundles"
    bundle_settings = make_settings(
        auto_investigate=False,
        telemetry_source="bundle:r-20261204-001",
        bundle_dir=bundle_dir,
    )
    incident_id = _create_incident(sessions, bundle_settings)

    with sessions.begin() as session:
        inv, _ = start_investigation(
            session,
            incident_id,
            trigger="manual",
            reason="replay check",
            settings=bundle_settings,
        )
        report_step(session, inv.id, "collecting")
        report_step(session, inv.id, "scoring")
        report_step(
            session,
            inv.id,
            "degraded",
            {"reason": "gemini 503 after 3 attempts"},
        )
        inv_id = str(inv.id)

    with TestClient(create_app(bundle_settings)) as client:
        health = client.get("/api/health").json()
        assert health["telemetry_source"] == "bundle:r-20261204-001"
        assert health["gemini_circuit"] in {"closed", "open", "half_open", "unknown"}

        detail = client.get(f"/api/investigations/{inv_id}").json()
        assert detail["status"] == "degraded"
        assert detail["degraded_reason"] == "gemini 503 after 3 attempts"
        assert detail["mode"] == "bundle"
        assert detail["model"] is None
        assert detail["created_at"] is not None
        assert detail["evidence_ids"] == []
        assert detail["telemetry"]["source"] == "bundle"
        assert detail["telemetry"]["bundle_run_id"] == "r-20261204-001"
        assert detail["telemetry"]["captured_at"] is not None
        assert detail["telemetry"]["window_start"] is not None
        assert detail["telemetry"]["window_end"] is not None

        inc_detail = client.get(f"/api/incidents/{incident_id}").json()
        latest = inc_detail["latest_investigation"]
        assert latest["status"] == "degraded"
        assert latest["degraded_reason"] == "gemini 503 after 3 attempts"
        assert latest["mode"] == "bundle"
        assert latest["telemetry"] == detail["telemetry"]

    live_settings = make_settings(auto_investigate=False, telemetry_source="live")
    with sessions.begin() as session:
        row = session.get(Investigation, inv.id)
        row.mode = "live"
        row.telemetry_source = "live"
        row.status = "done"
        row.error = None
        row.summary = "Rule-free summary"
        row.symptom_services = ["payment"]

    with TestClient(create_app(live_settings)) as live_client:
        live_detail = live_client.get(f"/api/investigations/{inv_id}").json()
        assert live_detail["status"] == "done"
        assert live_detail["degraded_reason"] is None
        assert live_detail["mode"] == "live"
        assert live_detail["summary"] == "Rule-free summary"
        assert live_detail["symptom_services"] == ["payment"]
        assert live_detail["telemetry"]["source"] == "live"
        assert live_detail["telemetry"]["bundle_run_id"] is None
        assert live_detail["telemetry"]["captured_at"] is None
