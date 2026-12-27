"""SQLAlchemy 2.0 models for the tables of blueprint Phase 9.

Every blueprint column exists under its blueprint name. Columns beyond the
blueprint are marked "extra"; each is nullable or has a default, so code that
supplies only blueprint columns works. Two exceptions:
hypothesis_evidence.investigation_id (the composite foreign key needs it) and
jobs.max_attempts (enqueue() always fills it).
Differences and choices are listed in backend/README.md.

IDs
- incidents: "INC-0001" (the format of TG's fixture and the frontend mock).
- jobs, audit_log: bigint identity, because their insert order matters.
- llm_calls: strings, exactly as TG's LlmCall produces them.
- evidence_items: (investigation_id, "E-M-004").
- everything else: UUID.

Enum-like columns are VARCHAR + CHECK; the allowed values are in app/core/domain.py.

There are almost no relationship()s, so SQLAlchemy does not order inserts across
tables for you: `session.flush()` after adding a parent, before adding children.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    MetaData,
    Sequence,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.core import domain

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

JsonDict = dict[str, Any]


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        datetime: DateTime(timezone=True),
        JsonDict: JSONB,
        list[Any]: JSONB,
        list[str]: JSONB,
    }


def one_of(column: str, values: tuple[str, ...]) -> CheckConstraint:
    """CHECK (column IN (...)). NULL passes, so nullable columns work unchanged."""
    allowed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=f"{column}_valid")


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))


def created_at() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


def json_object() -> Mapped[JsonDict]:
    return mapped_column(server_default=text("'{}'::jsonb"))


def json_array() -> Mapped[list[Any]]:
    return mapped_column(server_default=text("'[]'::jsonb"))


# ------------------------------------------------------------------ people, topology


class User(Base):
    """Reviewers and approvers. Seeding three local accounts and login come later."""

    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("username"), one_of("role", domain.USER_ROLES))

    id: Mapped[uuid.UUID] = uuid_pk()
    username: Mapped[str] = mapped_column(String(64))
    password_hash: Mapped[str | None] = mapped_column(Text)  # never a plain password
    role: Mapped[str] = mapped_column(String(32), server_default="viewer")
    display_name: Mapped[str | None] = mapped_column(String(128))  # extra
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))  # extra
    created_at: Mapped[datetime] = created_at()  # extra


class Service(Base):
    """The shop's services and their dependency edges (see app/db/seed.py)."""

    __tablename__ = "services"
    __table_args__ = (UniqueConstraint("name"), one_of("name", domain.SERVICES))

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(32))
    namespace: Mapped[str] = mapped_column(String(63), server_default="shop")
    depends_on: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = created_at()  # extra


# ------------------------------------------------------------------ alerts, incidents

# Turns into "INC-0001"; keeps growing past 9999 ("INC-10000").
incident_number_seq = Sequence("incident_number_seq", metadata=Base.metadata)
INCIDENT_ID_DEFAULT = "'INC-' || to_char(nextval('incident_number_seq'), 'FM999990000')"


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        one_of("status", domain.INCIDENT_STATUSES),
        one_of("final_service", domain.SERVICES),
        one_of("final_category", domain.FAULT_CATEGORIES),
        Index(None, "status", "opened_at"),
    )

    id: Mapped[str] = mapped_column(
        String(32), primary_key=True, server_default=text(INCIDENT_ID_DEFAULT)
    )
    title: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), server_default="open")
    severity: Mapped[str | None] = mapped_column(String(32))  # PROPOSED: free text
    window_start: Mapped[datetime | None]
    window_end: Mapped[datetime | None]
    final_service: Mapped[str | None] = mapped_column(String(32))
    final_category: Mapped[str | None] = mapped_column(String(32))
    # extra
    namespace: Mapped[str] = mapped_column(String(63), server_default="shop")
    services: Mapped[list[str]] = mapped_column(server_default=text("'[]'::jsonb"))
    opened_at: Mapped[datetime] = mapped_column(server_default=func.now())
    resolved_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    alerts: Mapped[list[Alert]] = relationship(back_populates="incident")


class Alert(Base):
    """One firing of an alert. External input: service and severity are not constrained."""

    __tablename__ = "alerts"
    __table_args__ = (
        # Makes polling idempotent; also serves lookups by fingerprint.
        UniqueConstraint("fingerprint", "starts_at"),
        one_of("source", domain.ALERT_SOURCES),
        one_of("status", domain.ALERT_STATUSES),
        Index(None, "incident_id"),
        Index(None, "starts_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    fingerprint: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(128))
    service: Mapped[str | None] = mapped_column(String(63))
    severity: Mapped[str | None] = mapped_column(String(32))  # PROPOSED: free text
    labels: Mapped[JsonDict] = json_object()
    source: Mapped[str] = mapped_column(String(32), server_default="prometheus")
    starts_at: Mapped[datetime]
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())
    status: Mapped[str] = mapped_column(String(16), server_default="firing")  # PROPOSED
    incident_id: Mapped[str | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL")
    )
    # extra. POST /api/alerts limits description to 2000 characters (check in the API).
    description: Mapped[str | None] = mapped_column(Text)
    annotations: Mapped[JsonDict] = json_object()
    ends_at: Mapped[datetime | None]

    incident: Mapped[Incident | None] = relationship(back_populates="alerts")


class ChangeEvent(Base):
    """A rollout, ConfigMap change, scale or restart seen in the cluster."""

    __tablename__ = "change_events"
    __table_args__ = (
        one_of("kind", domain.CHANGE_KINDS),
        Index(None, "service", "at"),
        Index(None, "at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    service: Mapped[str | None] = mapped_column(String(63))
    kind: Mapped[str] = mapped_column(String(32))
    at: Mapped[datetime]
    old: Mapped[JsonDict] = json_object()
    new: Mapped[JsonDict] = json_object()
    revision: Mapped[int | None]
    commit: Mapped[str | None] = mapped_column(Text)
    # extra
    namespace: Mapped[str] = mapped_column(String(63), server_default="shop")
    object_kind: Mapped[str | None] = mapped_column(String(63))  # e.g. "Deployment"
    object_name: Mapped[str | None] = mapped_column(String(253))
    summary: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()


# ------------------------------------------------------------------ investigations


class Investigation(Base):
    """At most one may be running per incident: enforced by the job's dedupe_key."""

    __tablename__ = "investigations"
    __table_args__ = (
        one_of("status", domain.INVESTIGATION_STATUSES),
        Index(None, "incident_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    incident_id: Mapped[str] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE")
    )
    status: Mapped[str] = mapped_column(String(32), server_default="queued")
    mode: Mapped[str | None] = mapped_column(String(32))  # values not listed
    coverage: Mapped[JsonDict] = json_object()  # which telemetry was usable
    pack_tokens: Mapped[int | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(Text)
    # extra
    telemetry_source: Mapped[str] = mapped_column(String(128), server_default="live")
    model: Mapped[str | None] = mapped_column(String(128))  # from config, per run
    reason: Mapped[str | None] = mapped_column(Text)
    trigger: Mapped[str | None] = mapped_column(String(16))
    candidates: Mapped[list[Any]] = json_array()
    window_start: Mapped[datetime | None]
    window_end: Mapped[datetime | None]
    summary: Mapped[str | None] = mapped_column(Text)
    uncertainty: Mapped[str | None] = mapped_column(Text)
    recommended_next_step: Mapped[str | None] = mapped_column(Text)
    symptom_services: Mapped[list[str]] = mapped_column(
        server_default=text("'[]'::jsonb")
    )
    data_gaps: Mapped[list[str]] = mapped_column(server_default=text("'[]'::jsonb"))
    result: Mapped[JsonDict | None]  # the InvestigationResult as received
    created_at: Mapped[datetime] = created_at()


class EvidenceItem(Base):
    """`id` (E-M-004) is unique per investigation only, hence the composite key."""

    __tablename__ = "evidence_items"
    __table_args__ = (
        CheckConstraint(f"id ~ '{domain.EVIDENCE_ID_PATTERN}'", name="id_format"),
        one_of("type", domain.EVIDENCE_TYPES),
        one_of("service", domain.SERVICES),
    )

    # investigation_id is first so that the primary key serves lookups by it.
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    type: Mapped[str] = mapped_column(String(32))
    service: Mapped[str | None] = mapped_column(String(32))
    ts_start: Mapped[datetime | None]
    ts_end: Mapped[datetime | None]
    summary: Mapped[JsonDict] = json_object()
    query: Mapped[str | None] = mapped_column(Text)  # PromQL, LogQL, ...
    source_url: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[JsonDict | None]  # extra
    created_at: Mapped[datetime] = created_at()  # extra


class Hypothesis(Base):
    __tablename__ = "hypotheses"
    __table_args__ = (
        UniqueConstraint("investigation_id", "rank"),
        # Target of hypothesis_evidence's composite FK.
        UniqueConstraint("id", "investigation_id"),
        CheckConstraint("rank >= 1", name="rank_positive"),
        one_of("service", domain.SERVICES),
        one_of("category", domain.FAULT_CATEGORIES),
        one_of("llm_confidence", domain.LEVELS),
        one_of("final_level", domain.LEVELS),
        one_of("status", domain.HYPOTHESIS_STATUSES),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE")
    )
    rank: Mapped[int]
    service: Mapped[str] = mapped_column(String(32))
    category: Mapped[str] = mapped_column(String(32))
    mechanism: Mapped[str] = mapped_column(Text)
    causality_note: Mapped[str | None] = mapped_column(Text)
    confirm_by: Mapped[str | None] = mapped_column(Text)
    # NULL when Gemini did not rank it (degraded, rule-based investigations).
    llm_confidence: Mapped[str | None] = mapped_column(String(16))
    final_score: Mapped[float | None]
    final_level: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(32), server_default="proposed")
    missing_evidence: Mapped[list[str]] = mapped_column(  # extra
        server_default=text("'[]'::jsonb")
    )
    created_at: Mapped[datetime] = created_at()  # extra


class HypothesisEvidence(Base):
    """A citation. Both FKs carry investigation_id, so a hypothesis can only cite
    evidence from its own investigation.

    Because of the FK, a citation of an ID that does not exist cannot be stored,
    even with verification="hallucinated": drop it and count it elsewhere.
    """

    __tablename__ = "hypothesis_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["hypothesis_id", "investigation_id"],
            ["hypotheses.id", "hypotheses.investigation_id"],
            name="fk_hypothesis_evidence_hypothesis",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["investigation_id", "evidence_id"],
            ["evidence_items.investigation_id", "evidence_items.id"],
            name="fk_hypothesis_evidence_evidence_item",
            ondelete="CASCADE",
        ),
        one_of("relation", domain.EVIDENCE_RELATIONS),
        one_of("verification", domain.VERIFICATIONS),
        Index(None, "investigation_id", "evidence_id"),
    )

    hypothesis_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    evidence_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    relation: Mapped[str] = mapped_column(String(16), primary_key=True)
    claim: Mapped[str | None] = mapped_column(Text)
    verification: Mapped[str] = mapped_column(String(16), server_default="unverified")
    # extra, REQUIRED: the hypothesis's investigation; needed by both FKs.
    investigation_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = created_at()  # extra


class ConsideredChange(Base):
    """The verdict on one change. TG's result names changes by evidence ID
    (E-C-...): map that to the change_events row, and keep the ID in evidence_id."""

    __tablename__ = "considered_changes"
    __table_args__ = (
        ForeignKeyConstraint(
            ["investigation_id", "evidence_id"],
            ["evidence_items.investigation_id", "evidence_items.id"],
            name="fk_considered_changes_evidence_item",
        ),
        one_of("verdict", domain.CHANGE_VERDICTS),
    )

    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), primary_key=True
    )
    change_event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("change_events.id"), primary_key=True
    )
    verdict: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(Text)
    evidence_id: Mapped[str | None] = mapped_column(String(16))  # extra
    created_at: Mapped[datetime] = created_at()  # extra


class LlmCall(Base):
    """One Gemini attempt or blocked call. Superset of `LlmCall` in ai/llm_calls.py,
    so TG can write a database sink without a migration.

    Counts, codes and timings only: never keys, prompts or response text.
    investigation_id is deliberately not a foreign key: TG passes any string (or
    none, e.g. baseline runs), and logging a call must never fail on it.
    """

    __tablename__ = "llm_calls"
    __table_args__ = (
        one_of("purpose", domain.LLM_PURPOSES),
        one_of("status", domain.LLM_CALL_STATUSES),
        Index(None, "model", "created_at"),  # daily-cap counting
        Index(None, "investigation_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    investigation_id: Mapped[str | None] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(128))
    attempt: Mapped[int]
    status: Mapped[str] = mapped_column(String(32))
    http_code: Mapped[int | None]
    latency_ms: Mapped[int | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    thinking_tokens: Mapped[int | None]
    est_cost_usd: Mapped[float | None]  # NULL (never 0) when unknown
    pack_bytes: Mapped[int]
    created_at: Mapped[datetime] = created_at()


# ------------------------------------------------------------------ human decisions


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        one_of("verdict", domain.REVIEW_VERDICTS),
        one_of("corrected_service", domain.SERVICES),
        one_of("corrected_category", domain.FAULT_CATEGORIES),
        Index(None, "hypothesis_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    hypothesis_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("hypotheses.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    verdict: Mapped[str] = mapped_column(String(16))
    corrected_service: Mapped[str | None] = mapped_column(String(32))
    corrected_category: Mapped[str | None] = mapped_column(String(32))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()  # extra


class Action(Base):
    """A remediation proposal. Only backend/executor/ may carry one out.

    `action_id` here is the catalog entry ("rollback_deployment"), while
    approvals.action_id is the foreign key to this table's `id`.
    """

    __tablename__ = "actions"
    __table_args__ = (
        one_of("action_id", domain.ACTION_IDS),
        one_of("target", domain.SERVICES),
        one_of("risk", domain.LEVELS),
        one_of("status", domain.ACTION_STATUSES),
        Index(None, "incident_id"),
        Index(None, "status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"))
    hypothesis_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("hypotheses.id"))
    action_id: Mapped[str] = mapped_column(String(32))
    target: Mapped[str] = mapped_column(String(32))
    params: Mapped[JsonDict] = json_object()
    status: Mapped[str] = mapped_column(
        String(32), server_default="proposed"
    )  # PROPOSED
    risk: Mapped[str] = mapped_column(String(16))
    dry_run_diff: Mapped[JsonDict | None]
    action_hash: Mapped[str | None] = mapped_column(String(64))
    # extra
    investigation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("investigations.id")
    )
    rationale: Mapped[str | None] = mapped_column(Text)
    expected_effect: Mapped[str | None] = mapped_column(Text)
    result: Mapped[JsonDict | None]
    verification: Mapped[JsonDict | None]
    executed_at: Mapped[datetime | None]
    verified_at: Mapped[datetime | None]
    # Single-use HMAC approval token cleared atomically on execution claim or cancel;
    # never returned in API responses or copied into jobs/logs/audit_log.
    approval_token: Mapped[str | None] = mapped_column(Text)
    approval_token_expires_at: Mapped[datetime | None]
    # Execution attempt lease token and durable pre-rollout patch timestamp.
    lease_token: Mapped[str | None] = mapped_column(String(64))
    patch_sent_at: Mapped[datetime | None]
    restart_sent_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()


class Approval(Base):
    """A decision on an action. APPEND-ONLY: never UPDATE or DELETE a row. Not yet
    enforced by the database (to do: revoke or trigger). No HMAC token is stored."""

    __tablename__ = "approvals"
    __table_args__ = (
        UniqueConstraint("nonce"),
        one_of("decision", domain.APPROVAL_DECISIONS),
        # Blocking or cancelling needs neither; approving needs both.
        CheckConstraint(
            "decision <> 'approve' OR "
            "(typed_target IS NOT NULL AND action_hash IS NOT NULL)",
            name="approve_is_bound",
        ),
        Index(None, "action_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    action_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("actions.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(Text)
    # The UI makes the user type the target name before approving.
    typed_target: Mapped[str | None] = mapped_column(String(63))
    action_hash: Mapped[str | None] = mapped_column(String(64))  # what was decided on
    # extra, for the approval token
    nonce: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()


class AuditLog(Base):
    """APPEND-ONLY: never UPDATE or DELETE a row. Not yet enforced by the database;
    app.core.audit.record() computes the SHA-256 hash chain (setting `at` before
    hashing) under a PostgreSQL transaction advisory lock."""

    __tablename__ = "audit_log"
    __table_args__ = (
        UniqueConstraint("hash"),
        one_of("actor", domain.AUDIT_ACTORS),
        Index(None, "entity", "entity_id"),
        Index(None, "at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    at: Mapped[datetime] = mapped_column(server_default=func.now())
    actor: Mapped[str] = mapped_column(String(16))
    event: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[str] = mapped_column(String(64))
    payload: Mapped[JsonDict] = json_object()
    # audit.record() sets GENESIS_PREV_HASH ("0"*64) on the first row; nullable for blueprint inserts.
    prev_hash: Mapped[str | None] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(  # extra: which user
        ForeignKey("users.id")
    )


# ------------------------------------------------------------------ job queue


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        one_of("status", domain.JOB_STATUSES),
        # Claim order: ORDER BY run_after, id over queued rows.
        Index(
            "ix_jobs_claim",
            "run_after",
            "id",
            postgresql_where=text("status = 'queued'"),
        ),
        # At most one queued or running job per dedupe_key.
        Index(
            "uq_jobs_active_dedupe_key",
            "dedupe_key",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
        Index(
            "ix_jobs_running_locked_at",
            "locked_at",
            postgresql_where=text("status = 'running'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(String(64))
    payload: Mapped[JsonDict] = json_object()
    status: Mapped[str] = mapped_column(String(16), server_default="queued")
    run_after: Mapped[datetime] = mapped_column(server_default=func.now())
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    max_attempts: Mapped[int]
    # Kept after a job finishes, as a record of which worker ran it.
    locked_at: Mapped[datetime | None]
    locked_by: Mapped[str | None] = mapped_column(String(255))
    error: Mapped[str | None] = mapped_column(Text)  # of the last failed attempt
    dedupe_key: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = created_at()
    finished_at: Mapped[datetime | None]


# ------------------------------------------------------------------ evaluation
# The blueprint describes these two tables in words; the column names are this
# scaffold's. Scores only: never add a column for expected answers, because
# RootTrace can read this database. Investigation code must not query these
# tables: scenario_id says which recorded run was which.


class EvalRun(Base):
    """One recorded incident run that systems are evaluated on."""

    __tablename__ = "eval_runs"
    __table_args__ = (UniqueConstraint("run_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[str] = mapped_column(String(64))  # opaque, e.g. r-20261204-001
    scenario_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = created_at()  # extra


class EvalResult(Base):
    """What one system did on one run, once per repetition."""

    __tablename__ = "eval_results"
    __table_args__ = (
        UniqueConstraint("eval_run_id", "system", "repetition"),
        one_of("system", domain.EVAL_SYSTEMS),
        CheckConstraint("repetition >= 1", name="repetition_positive"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    eval_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("eval_runs.id", ondelete="CASCADE")
    )
    system: Mapped[str] = mapped_column(String(8))
    repetition: Mapped[int]
    top1: Mapped[bool | None]
    top3: Mapped[bool | None]
    confidence: Mapped[str | None] = mapped_column(String(16))
    citations: Mapped[int | None]
    hallucinated_citations: Mapped[int | None]
    time_to_first_hypothesis_ms: Mapped[int | None]
    tokens: Mapped[int | None]
    cost_usd: Mapped[float | None]
    failures: Mapped[list[Any]] = json_array()
    degraded: Mapped[bool] = mapped_column(server_default=text("false"))
    raw_output: Mapped[JsonDict | None]
    # extra
    investigation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("investigations.id", ondelete="SET NULL")
    )
    predicted_service: Mapped[str | None] = mapped_column(String(32))
    predicted_category: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(128))
    git_sha: Mapped[str | None] = mapped_column(String(40))
    metrics: Mapped[JsonDict] = json_object()
    created_at: Mapped[datetime] = created_at()
