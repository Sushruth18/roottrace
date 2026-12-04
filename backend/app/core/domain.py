"""Allowed values for enum-like columns and API fields. One place, no I/O.

The database stores them as VARCHAR with CHECK constraints (see app/db/models.py).
`alembic check` does NOT compare CHECK constraints, so after changing a tuple here
write a migration by hand (tests/test_migrations.py catches a forgotten one).

Values come from blueprint Phase 9 unless a comment says otherwise. "PROPOSED"
means the blueprint does not list them: confirm before relying on them.
tests/test_blueprint.py compares these with the blueprint lists.
"""

from __future__ import annotations

from typing import get_args

# TG's contract module; it depends on pydantic only. Imported, not copied.
# Services and categories there are the same lists as in the blueprint.
from app.ai.schemas import Category, ConsideredChange, Level, ProposedAction, Services


def _literal_values(model: type, field: str) -> tuple[str, ...]:
    return get_args(model.model_fields[field].annotation)


# ---- from backend/app/ai/schemas.py
SERVICES: tuple[str, ...] = get_args(Services)
FAULT_CATEGORIES: tuple[str, ...] = get_args(Category)
LEVELS: tuple[str, ...] = get_args(Level)  # confidence, final_level, risk
CHANGE_VERDICTS = _literal_values(ConsideredChange, "verdict")
# The action catalog. TG's schema also allows "none": that means "propose nothing",
# so no actions row is written for it.
ACTION_IDS = tuple(
    value for value in _literal_values(ProposedAction, "action_id") if value != "none"
)

# ---- users. viewer reads; responder reviews hypotheses and requests dry runs;
# approver approves actions.
USER_ROLES = ("viewer", "responder", "approver")

# ---- alerts
ALERT_SOURCES = ("prometheus", "manual", "k8s")
ALERT_STATUSES = ("firing", "resolved")  # PROPOSED
# PROPOSED: alert and incident severity are free text (no CHECK constraint). Intake
# (app/ingest/alerts.py) accepts only these, lowest first; the Prometheus rules in
# deploy/observability use "critical" and "warning", the frontend adds "info".
ALERT_SEVERITIES = ("info", "warning", "critical")

# ---- incidents, changes, investigations
INCIDENT_STATUSES = ("open", "investigating", "diagnosed", "mitigating", "resolved")
CHANGE_KINDS = ("rollout", "configmap", "scale", "restart")
INVESTIGATION_STATUSES = (
    "queued",
    "collecting",
    "scoring",
    "gemini",
    "verifying",
    "done",
    "degraded",
    "failed",
)

# ---- evidence. The ID letter says the kind: M metric, L log, T trace,
# K Kubernetes event, C change, V version split. The stored `type` words are the
# ones in CLAUDE.md and TG's evidence pack (the blueprint gives the letters only).
EVIDENCE_TYPES = (
    "metric",  # M
    "log_cluster",  # L
    "trace",  # T
    "k8s_event",  # K
    "change",  # C
    "version_split",  # V
)
EVIDENCE_ID_PATTERN = "^E-[MLTKCV]-[0-9]{3}$"

# ---- hypotheses and citations
HYPOTHESIS_STATUSES = (
    "proposed",
    "evidence_verified",
    "unsupported",
    "human_confirmed",
    "human_rejected",
    "human_corrected",
    "confirmed_by_remediation",
    "remediation_inconclusive",
)
EVIDENCE_RELATIONS = ("supports", "contradicts")
VERIFICATIONS = ("verified", "unverified", "hallucinated", "contradicted")

# ---- Gemini calls. Copies of the Literals in app/ai/llm_calls.py.
# tests/test_models.py fails if the two drift apart.
LLM_PURPOSES = ("investigate", "followup", "report", "baseline_b1")
LLM_CALL_STATUSES = (
    "ok",
    "http_error",
    "timeout",
    "transport_error",
    "invalid_output",
    "blocked_circuit",
    "blocked_quota",
)

# ---- human decisions
REVIEW_VERDICTS = ("confirm", "correct", "reject")
APPROVAL_DECISIONS = ("approve", "block", "cancel")

# PROPOSED: the blueprint lists no action statuses; derived from its audit events.
ACTION_STATUSES = (
    "proposed",
    "dry_run_done",
    "approved",
    "blocked",
    "cancelled",
    "executing",
    "executed",
    "failed",
    "verified",
    "verification_failed",
)

# ---- audit, evaluation
AUDIT_ACTORS = ("user", "system", "gemini", "executor")
EVAL_SYSTEMS = ("RT", "B1", "B2", "A0", "A1")

# ---- job queue (statuses are from the scaffold task; the blueprint lists none)
JOB_STATUSES = ("queued", "running", "done", "failed", "cancelled")
ACTIVE_JOB_STATUSES = ("queued", "running")

# ---- internal event names, for jobs and the SSE stream
EVENT_NAMES = (
    "alert.received",
    "incident.created",
    "investigation.step",
    "hypothesis.reviewed",
    "action.dry_run",
    "action.approved",
    "action.blocked",
    "action.executed",
    "action.verified",
)
# "step" values carried by investigation.step.
INVESTIGATION_STEPS = (
    "collecting",
    "scoring",
    "gemini",
    "verifying",
    "done",
    "degraded",
)
