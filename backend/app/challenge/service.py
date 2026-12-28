"""Judge a suspect against stored evidence and compare two suspects. Pure functions;
`load_investigation` is the only one that reads the database."""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.challenge.evidence import Evidence
from app.challenge.rules import SIGNS
from app.challenge.schemas import (
    AnswerOut,
    ChallengeOut,
    ComparisonOut,
    SignOut,
    SuspectOut,
)
from app.db.models import EvidenceItem, Hypothesis, Investigation

SHOP_WIDE = "no_clear_fault"  # the service makes no difference


class InvestigationNotFoundError(Exception):
    pass


class SameSuspectError(Exception):
    """The challenger is the AI's own answer."""


def judge(
    service: str,
    category: str,
    items: Iterable[Any],
    coverage: Mapping[str, Any] | None = None,
    data_gaps: Iterable[Any] | None = None,
    until: Any = None,
) -> SuspectOut:
    evidence = Evidence(items, coverage, data_gaps, until)
    return judge_evidence(service, category, evidence)


def judge_evidence(service: str, category: str, evidence: Evidence) -> SuspectOut:
    signs = []
    for sign in SIGNS[category]:
        finding = sign.check(evidence, service)
        signs.append(
            SignOut(
                key=sign.key,
                text=_sentence(sign.text.format(service=service)),
                why=_sentence(sign.why.format(service=service)),
                state=finding.state,
                detail=_sentence(finding.detail),
                evidence_ids=list(finding.ids),
            )
        )
    count = Counter(s.state for s in signs)
    return SuspectOut(
        service=service,
        category=category,
        signs=signs,
        found=count["found"],
        not_seen=count["not_seen"],
        speaks_against=count["speaks_against"],
        no_data=count["no_data"],
    )


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


# ------------------------------------------------------------------ comparison


def score(suspect: SuspectOut) -> int:
    return suspect.found - suspect.speaks_against


def _checked(suspect: SuspectOut) -> int:
    return len(suspect.signs) - suspect.no_data


def _counts(suspect: SuspectOut) -> str:
    against = suspect.speaks_against
    spoken = {0: "none speaks against it", 1: "1 speaks against it"}.get(
        against, f"{against} speak against it"
    )
    return f"{suspect.found} of {len(suspect.signs)} expected signs found, {spoken}"


def _cannot(text: str) -> ComparisonOut:
    return ComparisonOut(outcome="cannot_compare", text=text)


def compare(answer: SuspectOut | None, challenger: SuspectOut) -> ComparisonOut:
    """score = found minus speaks_against, every sign equal (docs/challenge.md)."""
    if answer is None:
        return _cannot(
            "This investigation has no AI answer to compare with. "
            f"Your suspect: {_counts(challenger)}."
            if challenger.signs
            else "This investigation has no AI answer to compare with."
        )
    for who, suspect in (("The AI's answer", answer), ("Your suspect", challenger)):
        if not suspect.signs:
            return _cannot(
                f"{who} is an unknown cause. It expects no signs, so there is nothing "
                "to compare."
            )
    if answer.category == challenger.category == SHOP_WIDE:
        return ComparisonOut(
            outcome="equal",
            text="Both say that nothing is clearly wrong in the whole shop, so they "
            "expect the same signs.",
        )
    for who, suspect in (("the AI's answer", answer), ("your suspect", challenger)):
        if not _checked(suspect):
            return _cannot(
                f"No sign of {who} could be checked. That speaks "
                "neither for nor against it."
            )

    lead = score(answer) - score(challenger)
    counts = f"AI's answer: {_counts(answer)}. Your suspect: {_counts(challenger)}."
    if lead > 0:
        outcome, verdict = "answer_better", "The AI's answer fits the evidence better."
    elif lead < 0:
        outcome, verdict = "challenger_better", "Your suspect fits the evidence better."
    else:
        outcome, verdict = "equal", "Both suspects fit the evidence equally well."
        if not answer.found and not challenger.found:
            verdict = "Neither suspect fits: no expected sign was found for either."
    trailing = challenger if lead > 0 else answer
    if lead and trailing.no_data >= abs(lead):  # its missing signs could turn this
        verdict = f"On the signs we could check, {verdict[0].lower()}{verdict[1:]}"
    text = f"{verdict} {counts}"
    unchecked = answer.no_data + challenger.no_data
    if unchecked and abs(lead) <= unchecked:
        signs = "1 sign" if unchecked == 1 else f"{unchecked} signs"
        text += f" {signs} could not be checked, which could change this."
    return ComparisonOut(outcome=outcome, text=text)


# ------------------------------------------------------------------ whole response


def build_challenge(
    investigation_id: str,
    answer: Mapping[str, str] | None,
    service: str,
    category: str,
    evidence: Evidence,
) -> ChallengeOut:
    """`answer`: hypothesis_id, service, category and status of the rank-1 hypothesis."""
    judged = None
    if answer is not None:
        judged = AnswerOut(
            **judge_evidence(
                answer["service"], answer["category"], evidence
            ).model_dump(),
            hypothesis_id=answer["hypothesis_id"],
            status=answer["status"],
        )
    challenger = judge_evidence(service, category, evidence)
    return ChallengeOut(
        investigation_id=investigation_id,
        answer=judged,
        challenger=challenger,
        comparison=compare(judged, challenger),
    )


def load_investigation(
    session: Session, investigation_id: uuid.UUID
) -> tuple[Investigation, Hypothesis | None, Evidence]:
    """The investigation, its rank-1 hypothesis and its stored evidence. Read only."""
    investigation = session.get(Investigation, investigation_id)
    if investigation is None:
        raise InvestigationNotFoundError(str(investigation_id))
    top = session.scalars(
        select(Hypothesis).where(
            Hypothesis.investigation_id == investigation_id, Hypothesis.rank == 1
        )
    ).one_or_none()
    items = session.scalars(
        select(EvidenceItem).where(EvidenceItem.investigation_id == investigation_id)
    )
    evidence = Evidence(
        items,
        investigation.coverage,
        investigation.data_gaps,
        investigation.window_end,
    )
    return investigation, top, evidence


def challenge_investigation(
    session: Session, investigation_id: uuid.UUID, service: str, category: str
) -> ChallengeOut:
    """Read only. Raises InvestigationNotFoundError or SameSuspectError."""
    _, top, evidence = load_investigation(session, investigation_id)
    if top is not None and (top.service, top.category) == (service, category):
        raise SameSuspectError
    answer = None
    if top is not None:
        answer = {
            "hypothesis_id": str(top.id),
            "service": top.service,
            "category": top.category,
            "status": top.status,
        }
    return build_challenge(str(investigation_id), answer, service, category, evidence)
