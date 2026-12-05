"""Human review state machine and transactional review recorder.

Human reviews never feed the investigator, the prompt, or the evaluation.
"""

from __future__ import annotations

import uuid
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit, domain, events
from app.db.models import Hypothesis, Investigation, Review, User

MAX_NOTE_CHARS: Final[int] = 2000
FINISHED_INVESTIGATION_STATUSES: Final[tuple[str, ...]] = ("done", "degraded")

# Single source of truth for allowed human review verdicts by hypothesis status.
ALLOWED_VERDICTS: Final[dict[str, tuple[str, ...]]] = {
    "proposed": ("correct",),
    "evidence_verified": ("confirm", "correct", "reject"),
    "unsupported": ("reject",),
    "human_confirmed": (),
    "human_rejected": (),
    "human_corrected": (),
    "confirmed_by_remediation": (),
    "remediation_inconclusive": (),
}

_VERDICT_TO_STATUS: Final[dict[str, str]] = {
    "confirm": "human_confirmed",
    "correct": "human_corrected",
    "reject": "human_rejected",
}


class HypothesisNotFoundError(LookupError):
    """Raised when the target hypothesis does not exist."""


class ReviewValidationError(ValueError):
    """Raised on 422 validation errors for review inputs."""


class InvestigationNotFinishedError(RuntimeError):
    """Raised when the hypothesis's investigation is not done or degraded."""


class StaleInvestigationError(RuntimeError):
    """Raised when the investigation is not the latest finished one for its incident."""


class InvalidReviewTransitionError(RuntimeError):
    """Raised when the requested verdict is not allowed from current status."""

    def __init__(
        self,
        current_status: str,
        verdict: str,
        allowed_verdicts: tuple[str, ...],
    ) -> None:
        self.current_status = current_status
        self.verdict = verdict
        self.allowed_verdicts = list(allowed_verdicts)
        super().__init__(
            f"verdict {verdict!r} is not allowed when hypothesis status is {current_status!r}"
        )


def allowed_verdicts_for(
    hypothesis_status: str, *, is_reviewable_investigation: bool = True
) -> list[str]:
    if not is_reviewable_investigation:
        return []
    return list(ALLOWED_VERDICTS.get(hypothesis_status, ()))


def _clean_note(note: str | None) -> str | None:
    if note is None:
        return None
    if "\x00" in note or any("\ud800" <= c <= "\udfff" for c in note):
        raise ReviewValidationError("note contains characters that cannot be stored")
    trimmed = note.strip()
    if len(trimmed) > MAX_NOTE_CHARS:
        raise ReviewValidationError(f"note must be at most {MAX_NOTE_CHARS} characters")
    return trimmed or None


def review_hypothesis(
    session: Session,
    hypothesis_id: uuid.UUID | str,
    *,
    verdict: str,
    corrected_service: str | None = None,
    corrected_category: str | None = None,
    note: str | None = None,
    user: User,
) -> tuple[Hypothesis, Review]:
    """Record a human review verdict, update hypothesis status, audit, and publish.

    Locks the hypothesis row with ``SELECT ... FOR UPDATE`` so concurrent reviews
    serialize cleanly. Never overwrites the hypothesis's own ``service``,
    ``category``, ``mechanism``, or confidence fields. Does NOT commit.
    """
    if verdict not in domain.REVIEW_VERDICTS:
        raise ReviewValidationError(
            f"verdict must be one of {', '.join(domain.REVIEW_VERDICTS)}"
        )

    clean_note = _clean_note(note)
    if verdict in ("correct", "reject") and clean_note is None:
        raise ReviewValidationError(f"note is required for verdict {verdict!r}")

    if verdict == "correct":
        if corrected_service not in domain.SERVICES:
            raise ReviewValidationError(
                "corrected_service is required and must be a known service for 'correct'"
            )
        if corrected_category not in domain.FAULT_CATEGORIES:
            raise ReviewValidationError(
                "corrected_category is required and must be a known category for 'correct'"
            )
    else:
        if corrected_service is not None or corrected_category is not None:
            raise ReviewValidationError(
                "corrected_service and corrected_category must be omitted unless verdict is 'correct'"
            )

    try:
        hyp_uuid = (
            hypothesis_id
            if isinstance(hypothesis_id, uuid.UUID)
            else uuid.UUID(str(hypothesis_id))
        )
    except ValueError as err:
        raise HypothesisNotFoundError(
            f"hypothesis {hypothesis_id!r} not found"
        ) from err

    hypothesis = session.scalars(
        select(Hypothesis).where(Hypothesis.id == hyp_uuid).with_for_update()
    ).one_or_none()
    if hypothesis is None:
        raise HypothesisNotFoundError(f"hypothesis {hypothesis_id!r} not found")

    if (
        verdict == "correct"
        and corrected_service == hypothesis.service
        and corrected_category == hypothesis.category
    ):
        raise ReviewValidationError(
            "corrected service and category match the hypothesis; use confirm"
        )

    investigation = session.get(Investigation, hypothesis.investigation_id)
    if (
        investigation is None
        or investigation.status not in FINISHED_INVESTIGATION_STATUSES
    ):
        status_label = investigation.status if investigation is not None else "missing"
        raise InvestigationNotFinishedError(
            f"investigation {hypothesis.investigation_id} is {status_label}"
        )

    latest_finished_id = session.scalar(
        select(Investigation.id)
        .where(
            Investigation.incident_id == investigation.incident_id,
            Investigation.status.in_(FINISHED_INVESTIGATION_STATUSES),
        )
        .order_by(
            Investigation.finished_at.desc().nulls_last(),
            Investigation.created_at.desc(),
            Investigation.id.desc(),
        )
        .limit(1)
    )
    if latest_finished_id != investigation.id:
        raise StaleInvestigationError(
            f"investigation {investigation.id} is not the latest finished investigation for {investigation.incident_id}"
        )

    allowed = ALLOWED_VERDICTS.get(hypothesis.status, ())
    if verdict not in allowed:
        raise InvalidReviewTransitionError(hypothesis.status, verdict, allowed)

    previous_status = hypothesis.status
    new_status = _VERDICT_TO_STATUS[verdict]

    review = Review(
        hypothesis_id=hypothesis.id,
        user_id=user.id,
        verdict=verdict,
        corrected_service=corrected_service,
        corrected_category=corrected_category,
        note=clean_note,
    )
    session.add(review)
    hypothesis.status = new_status
    session.flush()

    audit.record(
        session,
        actor="user",
        actor_user_id=user.id,
        event="hypothesis.reviewed",
        entity="hypothesis",
        entity_id=str(hypothesis.id),
        payload={
            "verdict": verdict,
            "corrected_service": corrected_service,
            "corrected_category": corrected_category,
            "note_len": len(clean_note or ""),
            "previous_status": previous_status,
            "new_status": new_status,
        },
    )

    # Human reviews never feed the investigator, the prompt, or the evaluation.
    events.publish(
        session,
        investigation.incident_id,
        events.HYPOTHESIS_UPDATED,
        {
            "investigation_id": str(investigation.id),
            "hypothesis_id": str(hypothesis.id),
            "rank": hypothesis.rank,
            "status": hypothesis.status,
        },
    )
    return hypothesis, review
