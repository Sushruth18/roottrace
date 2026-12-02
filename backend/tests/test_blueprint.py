"""The schema against blueprint Phase 9. The lists below are the blueprint's, typed
out again on purpose: do not generate them from the code they check.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.core import domain
from app.db.models import (
    Action,
    Alert,
    Approval,
    AuditLog,
    ChangeEvent,
    ConsideredChange,
    EvalResult,
    EvalRun,
    EvidenceItem,
    Hypothesis,
    HypothesisEvidence,
    Incident,
    Investigation,
    Job,
    LlmCall,
    Review,
    Service,
    User,
)

NOW = datetime(2026, 11, 30, 10, 9, 20, tzinfo=UTC)

BLUEPRINT_COLUMNS = {
    "users": "id username password_hash role",
    "services": "id name namespace depends_on",
    "alerts": "id fingerprint name service severity labels source starts_at "
    "received_at status incident_id",
    "incidents": "id title status severity window_start window_end final_service "
    "final_category",
    "change_events": "id service kind at old new revision commit",
    "investigations": "id incident_id status mode coverage pack_tokens started_at "
    "finished_at error",
    "evidence_items": "id investigation_id type service ts_start ts_end summary "
    "query source_url",
    "hypotheses": "id investigation_id rank service category mechanism "
    "causality_note confirm_by llm_confidence final_score final_level status",
    "hypothesis_evidence": "hypothesis_id evidence_id relation claim verification",
    "considered_changes": "investigation_id change_event_id verdict reason",
    "llm_calls": "id investigation_id purpose model attempt status http_code "
    "latency_ms input_tokens output_tokens thinking_tokens est_cost_usd pack_bytes",
    "reviews": "id hypothesis_id user_id verdict corrected_service "
    "corrected_category note",
    "actions": "id incident_id hypothesis_id action_id target params status risk "
    "dry_run_diff action_hash",
    "approvals": "id action_id user_id decision reason typed_target action_hash",
    "audit_log": "id at actor event entity entity_id payload prev_hash hash",
    "jobs": "id kind payload status run_after attempts locked_at error",
    # The blueprint describes the eval tables in words; these names are ours.
    "eval_runs": "id run_id scenario_id",
    "eval_results": "id eval_run_id system repetition top1 top3 confidence "
    "citations hallucinated_citations time_to_first_hypothesis_ms tokens cost_usd "
    "failures degraded raw_output",
}

SEVEN_SERVICES = "gateway auth catalog order payment inventory postgres"


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (domain.USER_ROLES, "viewer responder approver"),
        (domain.ALERT_SOURCES, "prometheus manual k8s"),
        (domain.INCIDENT_STATUSES, "open investigating diagnosed mitigating resolved"),
        (domain.CHANGE_KINDS, "rollout configmap scale restart"),
        (
            domain.INVESTIGATION_STATUSES,
            "queued collecting scoring gemini verifying done degraded failed",
        ),
        (
            domain.HYPOTHESIS_STATUSES,
            (
                "proposed evidence_verified unsupported human_confirmed human_rejected "
                "human_corrected confirmed_by_remediation remediation_inconclusive"
            ),
        ),
        (domain.SERVICES, SEVEN_SERVICES),
        (
            domain.FAULT_CATEGORIES,
            (
                "deployment_regression config_error memory_exhaustion cpu_saturation "
                "network_latency dependency_unavailable database_connectivity "
                "database_slow_query pod_failure no_clear_fault unknown"
            ),
        ),
        (domain.LEVELS, "low medium high"),
        (domain.EVIDENCE_RELATIONS, "supports contradicts"),
        (domain.VERIFICATIONS, "verified unverified hallucinated contradicted"),
        (domain.CHANGE_VERDICTS, "likely_causal coincidental insufficient_evidence"),
        (domain.LLM_PURPOSES, "investigate followup report baseline_b1"),
        (domain.REVIEW_VERDICTS, "confirm correct reject"),
        (
            domain.ACTION_IDS,
            "rollback_deployment restart_deployment scale_deployment revert_configmap",
        ),
        (
            domain.ACTION_STATUSES,
            (
                "proposed dry_run_done approved blocked cancelled executing executed "
                "failed verified verification_failed"
            ),
        ),
        (domain.APPROVAL_DECISIONS, "approve block cancel"),
        (domain.AUDIT_ACTORS, "user system gemini executor"),
        (domain.EVAL_SYSTEMS, "RT B1 B2 A0 A1"),
        (
            domain.EVENT_NAMES,
            (
                "alert.received incident.created investigation.step hypothesis.reviewed "
                "action.dry_run action.approved action.blocked action.executed "
                "action.verified"
            ),
        ),
        (
            domain.INVESTIGATION_STEPS,
            "collecting scoring gemini verifying done degraded",
        ),
    ],
)
def test_value_lists(values, expected):
    assert sorted(values) == sorted(expected.split())


def _columns(database_url: str) -> list:
    engine = create_engine(database_url)
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT table_name, column_name, is_nullable, column_default, "
                "is_identity FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name <> 'alembic_version'"
            )
        ).all()
    engine.dispose()
    return rows


def test_every_blueprint_column_exists(database_url):
    actual: dict[str, set[str]] = {}
    for row in _columns(database_url):
        actual.setdefault(row.table_name, set()).add(row.column_name)
    assert set(actual) == set(BLUEPRINT_COLUMNS)
    missing = {
        table: sorted(set(names.split()) - actual[table])
        for table, names in BLUEPRINT_COLUMNS.items()
        if set(names.split()) - actual[table]
    }
    assert missing == {}


def test_no_unexpected_mandatory_extra_columns(database_url):
    """Code written from the blueprint must not trip over columns we added."""
    mandatory_extras = {
        f"{row.table_name}.{row.column_name}"
        for row in _columns(database_url)
        if row.is_nullable == "NO"
        and row.column_default is None
        and row.is_identity == "NO"
        and row.column_name not in BLUEPRINT_COLUMNS[row.table_name].split()
    }
    assert mandatory_extras == {
        "hypothesis_evidence.investigation_id",  # needed by the composite FK
        "jobs.max_attempts",  # always filled by enqueue()
    }


def _chain(session) -> dict:
    """One row in every table, giving blueprint columns only (plus the two
    mandatory extras)."""

    def add(row):
        session.add(row)
        session.flush()
        return row

    user = add(User(username="a", role="approver"))
    add(Service(name="payment", depends_on=[]))
    incident = add(Incident(title="Checkout 5xx", final_service="payment"))
    add(
        Alert(
            fingerprint="f",
            name="HighErrorRate",
            service="payment",
            severity="critical",
            source="k8s",
            starts_at=NOW,
            incident_id=incident.id,
        )
    )
    change = add(
        ChangeEvent(
            service="payment",
            kind="rollout",
            at=NOW,
            old={"image": "payment:1.4.0"},
            new={"image": "payment:1.5.0"},
            revision=7,
            commit="a1b2c3d",
        )
    )
    investigation = add(Investigation(incident_id=incident.id, pack_tokens=4000))
    evidence = add(
        EvidenceItem(
            investigation_id=investigation.id,
            id="E-C-002",
            type="change",
            service="payment",
        )
    )
    # A rule-based hypothesis: Gemini gave no confidence.
    hypothesis = add(
        Hypothesis(
            investigation_id=investigation.id,
            rank=1,
            service="payment",
            category="deployment_regression",
            mechanism="m",
            final_score=0.8,
            final_level="high",
        )
    )
    add(
        HypothesisEvidence(
            hypothesis_id=hypothesis.id,
            investigation_id=investigation.id,
            evidence_id=evidence.id,
            relation="contradicts",
            verification="contradicted",
        )
    )
    add(
        ConsideredChange(
            investigation_id=investigation.id,
            change_event_id=change.id,
            verdict="likely_causal",
            reason="r",
        )
    )
    add(
        LlmCall(
            id="c1",
            investigation_id=str(investigation.id),
            purpose="report",
            model="m",
            attempt=1,
            status="ok",
            pack_bytes=1,
        )
    )
    add(Review(hypothesis_id=hypothesis.id, user_id=user.id, verdict="confirm"))
    action = add(
        Action(
            incident_id=incident.id,
            hypothesis_id=hypothesis.id,
            action_id="rollback_deployment",
            target="payment",
            risk="low",
        )
    )
    add(
        Approval(
            action_id=action.id,
            user_id=user.id,
            decision="approve",
            reason="ok",
            typed_target="payment",
            action_hash="h" * 64,
        )
    )
    add(
        AuditLog(
            actor="executor",
            event="action.executed",
            entity="action",
            entity_id=str(action.id),
            hash="a" * 64,
        )
    )
    add(Job(kind="noop", max_attempts=1))
    run = add(EvalRun(run_id="r-20261204-001", scenario_id="X1"))
    add(EvalResult(eval_run_id=run.id, system="B2", repetition=1, top1=True))
    return {"user": user, "action": action, "investigation": investigation}


def test_every_table_accepts_a_blueprint_row(sessions):
    with sessions.begin() as session:
        _chain(session)


@pytest.mark.parametrize("decision", ["block", "cancel"])
def test_blocking_and_cancelling_need_no_typed_target(sessions, decision):
    with sessions.begin() as session:
        rows = _chain(session)
        session.add(
            Approval(
                action_id=rows["action"].id,
                user_id=rows["user"].id,
                decision=decision,
                reason="not now",
            )
        )


@pytest.mark.parametrize("missing", ["typed_target", "action_hash"])
def test_approving_requires_typed_target_and_hash(sessions, missing):
    values = {"typed_target": "payment", "action_hash": "h" * 64}
    values[missing] = None
    with (
        pytest.raises(IntegrityError, match="approve_is_bound"),
        sessions.begin() as session,
    ):
        rows = _chain(session)
        session.add(
            Approval(
                action_id=rows["action"].id,
                user_id=rows["user"].id,
                decision="approve",
                **values,
            )
        )


def test_there_is_no_none_action(sessions):
    with (
        pytest.raises(IntegrityError, match="action_id_valid"),
        sessions.begin() as session,
    ):
        incident = Incident(title="x")
        session.add(incident)
        session.flush()
        session.add(
            Action(
                incident_id=incident.id,
                action_id="none",
                target="payment",
                risk="low",
            )
        )
