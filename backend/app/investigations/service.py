"""Investigation lifecycle service: trigger, state machine, and projections."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core import domain, events
from app.db.models import (
    Alert,
    ChangeEvent,
    ConsideredChange,
    EvidenceItem,
    Hypothesis,
    HypothesisEvidence,
    Incident,
    Investigation,
    LlmCall,
    Review,
    User,
)
from app.investigations.schemas import (
    CitationOut,
    ConfidenceOut,
    ConsideredChangeOut,
    HypothesisOut,
    HypothesisReviewOut,
    InvestigationDetailOut,
    InvestigationSummaryOut,
    LlmCallOut,
    ReviewUserOut,
    TelemetryInfoOut,
)
from app.reviews.service import FINISHED_INVESTIGATION_STATUSES, allowed_verdicts_for
from app.telemetry import get_telemetry_source
from app.workers.jobs import enqueue

ACTIVE_INVESTIGATION_STATUSES = (
    "queued",
    "collecting",
    "scoring",
    "gemini",
    "verifying",
)
TERMINAL_INVESTIGATION_STATUSES = frozenset({"done", "degraded", "failed"})
VALID_TRIGGERS = ("auto", "manual")
_STEP_ORDER = {
    "queued": 0,
    "collecting": 1,
    "scoring": 2,
    "gemini": 3,
    "verifying": 4,
    "done": 5,
    "degraded": 5,
    "failed": 5,
}
MAX_ERROR_CHARS = 2000


class IncidentNotFoundError(LookupError):
    """Raised when the target incident does not exist."""


class InvestigationNotFoundError(LookupError):
    """Raised when the target investigation does not exist."""


class InvalidTransitionError(ValueError):
    """Raised when report_step violates the investigation state machine."""


def _mode_for(settings: Settings) -> str:
    return "bundle" if settings.telemetry_source.startswith("bundle:") else "live"


def _sanitize_error(value: Any) -> str | None:
    if value is None:
        return None
    text_val = str(value).replace("\x00", "").strip()
    if not text_val:
        return None
    return text_val[:MAX_ERROR_CHARS]


def start_investigation(
    session: Session,
    incident_id: str,
    *,
    reason: str | None = None,
    trigger: Literal["auto", "manual"] = "manual",
    settings: Settings | None = None,
    now: datetime | None = None,
) -> tuple[Investigation, bool]:
    """Ensure at most one queued or running investigation per incident.

    Acquires a row lock on the ``incidents`` row so concurrent triggers serialize.
    Does NOT commit: the investigation row and ``investigate`` job become visible
    together when the caller commits.
    """
    if trigger not in VALID_TRIGGERS:
        raise ValueError(f"invalid investigation trigger {trigger!r}")
    settings = settings or get_settings()

    incident = session.scalars(
        select(Incident).where(Incident.id == incident_id).with_for_update()
    ).one_or_none()
    if incident is None:
        raise IncidentNotFoundError(f"incident {incident_id!r} not found")

    existing = session.scalars(
        select(Investigation)
        .where(
            Investigation.incident_id == incident_id,
            Investigation.status.in_(ACTIVE_INVESTIGATION_STATUSES),
        )
        .order_by(Investigation.created_at.desc(), Investigation.id.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    ).first()
    if existing is not None:
        return existing, False

    values: dict[str, Any] = {
        "incident_id": incident_id,
        "status": "queued",
        "mode": _mode_for(settings),
        "telemetry_source": settings.telemetry_source,
        "reason": reason,
        "trigger": trigger,
        "started_at": None,
    }
    if now is not None:
        values["created_at"] = now

    investigation = Investigation(**values)
    session.add(investigation)
    session.flush()

    enqueue(
        session,
        "investigate",
        {"investigation_id": str(investigation.id), "incident_id": incident_id},
        dedupe_key=f"investigate:{incident_id}",
        max_attempts=settings.job_max_attempts,
    )
    return investigation, True


def report_step(
    session: Session,
    investigation_id: uuid.UUID | str,
    step: str,
    detail: dict[str, Any] | None = None,
    *,
    now: datetime | None = None,
) -> Investigation:
    """Transition an investigation to ``step``, set timestamps, and publish event.

    This is the single step-reporting entry point for the investigator and job
    handler. Transitions are validated against ``domain.INVESTIGATION_STATUSES``:
    no going backwards, no repeating the current status, and nothing after a
    terminal state (``done``, ``degraded``, ``failed``). Does NOT commit.
    """
    if step not in domain.INVESTIGATION_STATUSES or step == "queued":
        raise InvalidTransitionError(f"invalid investigation step {step!r}")

    try:
        inv_uuid = (
            investigation_id
            if isinstance(investigation_id, uuid.UUID)
            else uuid.UUID(str(investigation_id))
        )
    except ValueError as err:
        raise InvestigationNotFoundError(
            f"invalid investigation id {investigation_id!r}"
        ) from err

    investigation = session.scalars(
        select(Investigation).where(Investigation.id == inv_uuid).with_for_update()
    ).one_or_none()
    if investigation is None:
        raise InvestigationNotFoundError(
            f"investigation {investigation_id!r} not found"
        )

    current = investigation.status
    if current in TERMINAL_INVESTIGATION_STATUSES:
        raise InvalidTransitionError(
            f"cannot transition investigation {investigation.id} from terminal status {current!r} to {step!r}"
        )
    if _STEP_ORDER[step] <= _STEP_ORDER[current]:
        raise InvalidTransitionError(
            f"cannot transition investigation {investigation.id} backwards or to same status: {current!r} -> {step!r}"
        )

    ts = now or session.scalar(select(func.clock_timestamp()))
    if investigation.started_at is None:
        investigation.started_at = ts
    investigation.status = step
    if step in TERMINAL_INVESTIGATION_STATUSES:
        investigation.finished_at = ts
    if step in ("failed", "degraded") and detail is not None:
        msg = _sanitize_error(detail.get("reason") or detail.get("error"))
        if msg is not None:
            investigation.error = msg
        elif step == "degraded":
            # app.ai.investigator sends only degraded_reason and keeps it in result,
            # with error left empty. Store it the same way for any caller.
            reason = _sanitize_error(detail.get("degraded_reason"))
            if reason is not None:
                investigation.result = {
                    **(investigation.result or {}),
                    "degraded_reason": reason,
                }

    incident = session.get(Incident, investigation.incident_id)
    if incident is not None and incident.status not in ("mitigating", "resolved"):
        if step in ("collecting", "scoring", "gemini", "verifying"):
            incident.status = "investigating"
        elif step in ("done", "degraded"):
            incident.status = "diagnosed"
        elif step == "failed":
            has_prior_diagnosis = session.scalar(
                select(Investigation.id)
                .where(
                    Investigation.incident_id == incident.id,
                    Investigation.id != investigation.id,
                    Investigation.status.in_(("done", "degraded")),
                )
                .limit(1)
            )
            incident.status = "diagnosed" if has_prior_diagnosis is not None else "open"

    session.flush()
    events.publish(
        session,
        investigation.incident_id,
        events.INVESTIGATION_STEP,
        {
            "investigation_id": str(investigation.id),
            "step": step,
            "status": step,
            "detail": detail,
        },
        at=ts,
    )
    return investigation


# ------------------------------------------------------------------ queries / projections


def degraded_reason_of(investigation: Investigation) -> str | None:
    """Why a degraded investigation has no model answer: error, else the result's."""
    if investigation.status != "degraded":
        return None
    result = investigation.result if isinstance(investigation.result, dict) else {}
    return investigation.error or _sanitize_error(result.get("degraded_reason"))


def _telemetry_info(
    investigation: Investigation, settings: Settings | None = None
) -> TelemetryInfoOut:
    source_spec = investigation.telemetry_source or ""
    if source_spec.startswith("bundle:"):
        run_id = source_spec.removeprefix("bundle:")
        captured_at = None
        window_start = investigation.window_start
        window_end = investigation.window_end
        base_settings = settings or get_settings()
        try:
            effective = (
                base_settings
                if base_settings.telemetry_source == source_spec
                else base_settings.model_copy(update={"telemetry_source": source_spec})
            )
            src = get_telemetry_source(effective)
        except (OSError, ValueError):
            src = None
        if src is not None:
            try:
                bundle_obj = getattr(src, "bundle", None)
                meta = getattr(bundle_obj, "meta", None)
                if meta is not None:
                    captured_at = getattr(meta, "created_at", None)
                if window_start is None or window_end is None:
                    win = src.window()
                    window_start = window_start or win.start
                    window_end = window_end or win.end
            finally:
                close = getattr(src, "close", None)
                if callable(close):
                    close()
        return TelemetryInfoOut(
            source="bundle",
            bundle_run_id=run_id,
            captured_at=captured_at,
            window_start=window_start,
            window_end=window_end,
        )

    return TelemetryInfoOut(
        source="live",
        bundle_run_id=None,
        captured_at=None,
        window_start=investigation.window_start,
        window_end=investigation.window_end,
    )


def to_summary(
    investigation: Investigation, settings: Settings | None = None
) -> InvestigationSummaryOut:
    return InvestigationSummaryOut(
        id=str(investigation.id),
        status=investigation.status,
        degraded_reason=degraded_reason_of(investigation),
        mode=investigation.mode,
        telemetry=_telemetry_info(investigation, settings),
        started_at=investigation.started_at,
        finished_at=investigation.finished_at,
    )


def get_latest_investigation_summary(
    session: Session, incident_id: str, settings: Settings | None = None
) -> InvestigationSummaryOut | None:
    row = session.scalars(
        select(Investigation)
        .where(Investigation.incident_id == incident_id)
        .order_by(Investigation.created_at.desc(), Investigation.id.desc())
        .limit(1)
    ).first()
    return to_summary(row, settings) if row is not None else None


def list_incident_investigations(
    session: Session, incident_id: str, settings: Settings | None = None
) -> list[InvestigationSummaryOut]:
    rows = session.scalars(
        select(Investigation)
        .where(Investigation.incident_id == incident_id)
        .order_by(Investigation.created_at.desc(), Investigation.id.desc())
    ).all()
    return [to_summary(row, settings) for row in rows]


def _is_reviewable_investigation(session: Session, inv: Investigation) -> bool:
    if inv.status not in FINISHED_INVESTIGATION_STATUSES:
        return False
    latest_finished_id = session.scalar(
        select(Investigation.id)
        .where(
            Investigation.incident_id == inv.incident_id,
            Investigation.status.in_(FINISHED_INVESTIGATION_STATUSES),
        )
        .order_by(
            Investigation.finished_at.desc().nulls_last(),
            Investigation.created_at.desc(),
            Investigation.id.desc(),
        )
        .limit(1)
    )
    return latest_finished_id == inv.id


def _verifier_section(inv: Investigation) -> dict[str, Any]:
    """investigations.result["verifier"] as app.ai.investigator stores it, else empty."""
    result = inv.result if isinstance(inv.result, dict) else {}
    section = result.get("verifier")
    return section if isinstance(section, dict) else {}


def _serialize_hypotheses(
    session: Session,
    inv: Investigation,
    hypotheses_rows: list[Hypothesis],
) -> list[HypothesisOut]:
    if not hypotheses_rows:
        return []

    hyp_ids = [hyp.id for hyp in hypotheses_rows]
    citations_rows = session.scalars(
        select(HypothesisEvidence)
        .where(
            HypothesisEvidence.investigation_id == inv.id,
            HypothesisEvidence.hypothesis_id.in_(hyp_ids),
        )
        .order_by(
            HypothesisEvidence.hypothesis_id,
            HypothesisEvidence.relation,
            HypothesisEvidence.evidence_id,
        )
    ).all()
    citations_by_hyp: dict[uuid.UUID, list[CitationOut]] = {}
    for row in citations_rows:
        role: Literal["support", "contradiction"] = (
            "support" if row.relation == "supports" else "contradiction"
        )
        citations_by_hyp.setdefault(row.hypothesis_id, []).append(
            CitationOut(
                evidence_id=row.evidence_id,
                role=role,
                claim=row.claim,
                verification=row.verification,
            )
        )

    review_rows = session.execute(
        select(Review, User)
        .join(User, User.id == Review.user_id)
        .where(Review.hypothesis_id.in_(hyp_ids))
        .order_by(Review.created_at.desc(), Review.id.desc())
    ).all()
    latest_review_by_hyp: dict[uuid.UUID, HypothesisReviewOut] = {}
    for rev, user in review_rows:
        if rev.hypothesis_id in latest_review_by_hyp:
            continue
        latest_review_by_hyp[rev.hypothesis_id] = HypothesisReviewOut(
            verdict=rev.verdict,
            corrected_service=rev.corrected_service,
            corrected_category=rev.corrected_category,
            note=rev.note,
            user=ReviewUserOut(
                id=str(user.id),
                name=user.display_name or user.username,
            ),
            at=rev.created_at,
        )

    is_reviewable = _is_reviewable_investigation(session, inv)
    breakdown_by_rank = {
        row["rank"]: row.get("confidence_breakdown")
        for row in _verifier_section(inv).get("hypotheses", [])
    }
    return [
        HypothesisOut(
            id=str(hyp.id),
            rank=hyp.rank,
            service=hyp.service,
            category=hyp.category,
            mechanism=hyp.mechanism,
            causality_note=hyp.causality_note,
            confirm_by=hyp.confirm_by,
            status=hyp.status,
            confidence=ConfidenceOut(
                level=hyp.final_level or hyp.llm_confidence,
                score=hyp.final_score,
            ),
            confidence_breakdown=breakdown_by_rank.get(hyp.rank),
            missing_evidence=list(hyp.missing_evidence),
            citations=citations_by_hyp.get(hyp.id, []),
            allowed_verdicts=allowed_verdicts_for(
                hyp.status, is_reviewable_investigation=is_reviewable
            ),
            review=latest_review_by_hyp.get(hyp.id),
        )
        for hyp in hypotheses_rows
    ]


def serialize_hypothesis(
    session: Session, hypothesis_id: uuid.UUID
) -> HypothesisOut | None:
    hyp = session.get(Hypothesis, hypothesis_id)
    if hyp is None:
        return None
    inv = session.get(Investigation, hyp.investigation_id)
    if inv is None:
        return None
    return _serialize_hypotheses(session, inv, [hyp])[0]


def get_investigation_detail(
    session: Session,
    investigation_id: uuid.UUID,
    settings: Settings | None = None,
) -> InvestigationDetailOut | None:
    inv = session.get(Investigation, investigation_id)
    if inv is None:
        return None

    evidence_ids = list(
        session.scalars(
            select(EvidenceItem.id)
            .where(EvidenceItem.investigation_id == inv.id)
            .order_by(EvidenceItem.id)
        ).all()
    )

    hypotheses_rows = session.scalars(
        select(Hypothesis)
        .where(Hypothesis.investigation_id == inv.id)
        .order_by(Hypothesis.rank)
    ).all()
    hypotheses_out = _serialize_hypotheses(session, inv, list(hypotheses_rows))

    cc_rows = session.execute(
        select(ConsideredChange, ChangeEvent)
        .join(ChangeEvent, ChangeEvent.id == ConsideredChange.change_event_id)
        .where(ConsideredChange.investigation_id == inv.id)
        .order_by(ChangeEvent.at, ConsideredChange.evidence_id)
    ).all()
    considered_changes_out = [
        ConsideredChangeOut(
            change_event_id=str(cc.change_event_id),
            evidence_id=cc.evidence_id,
            service=ce.service,
            kind=ce.kind,
            at=ce.at,
            verdict=cc.verdict,
            reason=cc.reason,
        )
        for cc, ce in cc_rows
    ]

    llm_rows = session.scalars(
        select(LlmCall)
        .where(LlmCall.investigation_id == str(inv.id))
        .order_by(LlmCall.created_at, LlmCall.attempt, LlmCall.id)
    ).all()
    llm_calls_out = [
        LlmCallOut(
            id=lc.id,
            purpose=lc.purpose,
            model=lc.model,
            attempt=lc.attempt,
            status=lc.status,
            http_code=lc.http_code,
            latency_ms=lc.latency_ms,
            input_tokens=lc.input_tokens,
            output_tokens=lc.output_tokens,
            thinking_tokens=lc.thinking_tokens,
            est_cost_usd=lc.est_cost_usd,
            pack_bytes=lc.pack_bytes,
            created_at=lc.created_at,
        )
        for lc in llm_rows
    ]

    return InvestigationDetailOut(
        id=str(inv.id),
        incident_id=inv.incident_id,
        status=inv.status,  # type: ignore[arg-type]
        degraded_reason=degraded_reason_of(inv),
        mode=inv.mode,
        reason=inv.reason,
        trigger=inv.trigger,
        model=inv.model,
        created_at=inv.created_at,
        started_at=inv.started_at,
        finished_at=inv.finished_at,
        error=inv.error,
        telemetry=_telemetry_info(inv, settings),
        summary=inv.summary,
        uncertainty=inv.uncertainty,
        recommended_next_step=inv.recommended_next_step,
        symptom_services=list(inv.symptom_services),
        coverage=dict(inv.coverage),
        candidates=list(inv.candidates),
        evidence_ids=evidence_ids,
        hypotheses=hypotheses_out,
        considered_changes=considered_changes_out,
        data_gaps=list(inv.data_gaps),
        llm_calls=llm_calls_out,
        hallucinated_dropped=_verifier_section(inv).get("hallucinated_dropped"),
    )


DEFAULT_AUTO_CLOSE_GRACE = timedelta(minutes=10)


def close_stale_incidents(
    session: Session,
    *,
    now: datetime | None = None,
    grace: timedelta = DEFAULT_AUTO_CLOSE_GRACE,
) -> int:
    """Resolve non-resolved incidents whose alerts all ended at least ``grace`` ago.

    Publishes no event. Safe to invoke on a recurring worker schedule.
    """
    ts = now if now is not None else session.scalar(select(func.now()))
    if ts is None:
        return 0
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    cutoff = ts - grace

    has_any_alert = exists().where(Alert.incident_id == Incident.id)
    has_recent_or_firing_alert = exists().where(
        Alert.incident_id == Incident.id,
        or_(
            Alert.status == "firing",
            Alert.ends_at.is_(None),
            Alert.ends_at > cutoff,
        ),
    )
    has_active_investigation = exists().where(
        Investigation.incident_id == Incident.id,
        Investigation.status.in_(ACTIVE_INVESTIGATION_STATUSES),
    )

    stmt = (
        update(Incident)
        .where(
            Incident.status != "resolved",
            has_any_alert,
            ~has_recent_or_firing_alert,
            ~has_active_investigation,
        )
        .values(status="resolved", resolved_at=ts)
        .returning(Incident.id)
    )
    return len(list(session.scalars(stmt)))
