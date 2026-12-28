"""A second opinion: every other suspect against the AI's answer, by the Challenge
rules (docs/challenge.md). Computed when asked and never stored. Advice only: it
changes no confidence and no action.

`second_opinion` is pure; `second_opinion_of_investigation` reads the database.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.challenge.evidence import Evidence
from app.challenge.schemas import RivalOut, SecondOpinionOut, SuspectOut
from app.challenge.service import (
    SHOP_WIDE,
    compare,
    judge_evidence,
    load_investigation,
    score,
)
from app.core import domain
from app.investigations.service import TERMINAL_INVESTIGATION_STATUSES

Suspect = tuple[str | None, str]  # service None: about the whole shop

# Without an AI answer, the least score at which a suspect is named.
MIN_SCORE_TO_NAME = 3


class UnfinishedInvestigationError(Exception):
    pass


def suspects() -> list[Suspect]:
    """Every service and cause; "no clear fault" once, because it ignores the service.
    "unknown" expects no signs."""
    causes = [c for c in domain.FAULT_CATEGORIES if c not in (SHOP_WIDE, "unknown")]
    return [(s, c) for s in domain.SERVICES for c in causes] + [(None, SHOP_WIDE)]


def _judge(suspect: Suspect, evidence: Evidence) -> SuspectOut:
    service, category = suspect
    # The signs of "no clear fault" read the whole shop, whatever the service.
    return judge_evidence(service or domain.SERVICES[0], category, evidence)


def _checked(suspect: SuspectOut) -> bool:
    return suspect.no_data < len(suspect.signs)


def _rival(suspect: Suspect, judged: SuspectOut, text: str) -> RivalOut:
    return RivalOut(
        service=suspect[0],
        category=suspect[1],
        found=judged.found,
        total_signs=len(judged.signs),
        text=text,
    )


def second_opinion(
    investigation_id: str, answer: tuple[str, str] | None, evidence: Evidence
) -> SecondOpinionOut:
    """`answer`: service and category of the AI's answer, None if it gave none."""

    def result(status, rivals=(), compared=0, equal=0) -> SecondOpinionOut:
        return SecondOpinionOut(
            investigation_id=investigation_id,
            status=status,
            compared=compared,
            equal=equal,
            rivals=list(rivals),
        )

    if answer is None:
        judged = [(s, _judge(s, evidence)) for s in suspects()]
        judged = [(s, j) for s, j in judged if _checked(j)]
        best = max((score(j) for _, j in judged), default=0)
        top = [(s, j) for s, j in judged if score(j) == best]
        if len(top) != 1 or best < MIN_SCORE_TO_NAME:
            return result("no_ai_answer")
        suspect, only = top[0]
        return result("no_ai_answer", [_rival(suspect, only, compare(None, only).text)])

    service, category = answer
    own = judge_evidence(service, category, evidence)
    others = [
        s
        for s in suspects()
        if s != (service, category) and not s[1] == category == SHOP_WIDE
    ]
    compared = []
    for suspect in others:
        judged = _judge(suspect, evidence)
        comparison = compare(own, judged)
        if comparison.outcome != "cannot_compare":
            compared.append((suspect, judged, comparison))
    if not compared:
        return result("cannot_compare")

    best = max(score(j) for _, j, _ in compared)
    disagrees = any(c.outcome == "challenger_better" for _, _, c in compared)
    return result(
        "disagrees" if disagrees else "agrees",
        [_rival(s, j, c.text) for s, j, c in compared if score(j) == best],
        compared=len(compared),
        equal=sum(c.outcome == "equal" for _, _, c in compared),
    )


def second_opinion_of_investigation(
    session: Session, investigation_id: uuid.UUID
) -> SecondOpinionOut:
    """Read only. Raises InvestigationNotFoundError or UnfinishedInvestigationError."""
    investigation, top, evidence = load_investigation(session, investigation_id)
    if investigation.status not in TERMINAL_INVESTIGATION_STATUSES:
        raise UnfinishedInvestigationError(investigation.status)
    answer = None
    # A failed run can hold an answer: it is stored before the run is marked done.
    if investigation.status != "degraded" and top is not None:
        answer = (top.service, top.category)
    return second_opinion(str(investigation_id), answer, evidence)
