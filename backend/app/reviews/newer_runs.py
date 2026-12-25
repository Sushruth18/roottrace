"""What a newer investigation does to an older answer. Reads only, takes no locks.

Only a newer answer that says something different replaces an older one. A run that is
going, failed, degraded, or ended without a supported cause says nothing about it, so the
older answer, its action and its approval stand and a person can still review them. The
actions (app.actions.reason) and the reviews both ask here.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Hypothesis, Investigation, Review

FINISHED_INVESTIGATION_STATUSES: tuple[str, ...] = ("done", "degraded")

_TURNED_DOWN = ("human_rejected", "human_corrected")
# Supported when it was given; a remediation may have moved it on since.
_SUPPORTED = (
    "evidence_verified",
    "human_confirmed",
    "confirmed_by_remediation",
    "remediation_inconclusive",
)


@dataclass(frozen=True)
class NewerRun:
    """An investigation that ended after another one, and its rank 1 answer if any."""

    status: str
    service: str | None
    category: str | None
    hypothesis_status: str | None
    # The (service, category) a person corrected the answer to.
    corrected_to: tuple[str, str] | None = None

    @property
    def supported(self) -> bool:
        return (
            self.status == "done"
            and self.hypothesis_status in _SUPPORTED
            and self.category != "unknown"
        )

    @property
    def turned_down(self) -> bool:
        return self.hypothesis_status in _TURNED_DOWN

    def turns_down(self, cause: tuple[str, str]) -> bool:
        """A person rejected this very cause, or corrected the answer to another."""
        if self.hypothesis_status == "human_rejected":
            return (self.service, self.category) == cause
        return self.corrected_to not in (None, cause)


@dataclass(frozen=True)
class Replaced:
    rule: str
    message: str


def newer_runs(session: Session, investigation_id: uuid.UUID) -> list[NewerRun]:
    """The runs of the same incident that ended after this one, newest first."""
    incident_id = (
        select(Investigation.incident_id)
        .where(Investigation.id == investigation_id)
        .scalar_subquery()
    )
    rows = session.execute(
        select(
            Investigation.id,
            Investigation.status,
            Hypothesis.id.label("hypothesis_id"),
            Hypothesis.service,
            Hypothesis.category,
            Hypothesis.status.label("hypothesis_status"),
        )
        .outerjoin(
            Hypothesis,
            (Hypothesis.investigation_id == Investigation.id) & (Hypothesis.rank == 1),
        )
        .where(
            Investigation.incident_id == incident_id,
            Investigation.status.in_((*FINISHED_INVESTIGATION_STATUSES, "failed")),
        )
        .order_by(
            Investigation.finished_at.desc().nulls_last(),
            Investigation.created_at.desc(),
            Investigation.id.desc(),
        )
    )
    newer: list[NewerRun] = []
    for row in rows:
        if row.id == investigation_id:
            break
        corrected_to = None
        if row.hypothesis_status == "human_corrected":
            correction = session.execute(
                select(Review.corrected_service, Review.corrected_category)
                .where(
                    Review.hypothesis_id == row.hypothesis_id,
                    Review.verdict == "correct",
                )
                .order_by(Review.created_at.desc(), Review.id.desc())
                .limit(1)
            ).first()
            corrected_to = None if correction is None else tuple(correction)
        newer.append(
            NewerRun(
                row.status,
                row.service,
                row.category,
                row.hypothesis_status,
                corrected_to,
            )
        )
    return newer


def replaced_by(newer: list[NewerRun], service: str, category: str) -> Replaced | None:
    """Why the older cause no longer counts, or None while it does."""
    cause = (service, category)
    if any(run.turns_down(cause) for run in newer):
        return Replaced(
            "newer_answer_turned_down",
            "A person rejected or corrected the answer of a newer investigation, "
            "so this action can no longer run.",
        )
    answer = next((run for run in newer if run.supported or run.corrected_to), None)
    if (
        answer is None
        or (answer.corrected_to or (answer.service, answer.category)) == cause
    ):
        return None
    if answer.category == "no_clear_fault":
        return Replaced(
            "newer_answer_no_clear_fault",
            "A newer investigation found no clear fault, "
            "so this action can no longer run.",
        )
    return Replaced(
        "newer_answer_differs",
        "A newer investigation found a different cause, "
        "so this action can no longer run.",
    )


def is_reviewable(session: Session, investigation: Investigation) -> bool:
    """Can a person still review this run's hypotheses? While its answer counts."""
    if investigation.status not in FINISHED_INVESTIGATION_STATUSES:
        return False
    newer = newer_runs(session, investigation.id)
    top = session.execute(
        select(Hypothesis.service, Hypothesis.category).where(
            Hypothesis.investigation_id == investigation.id, Hypothesis.rank == 1
        )
    ).first()
    if top is None:  # nothing to compare: only the latest answer counts
        return not any(run.supported or run.turned_down for run in newer)
    return replaced_by(newer, top.service, top.category) is None
