"""Responses of GET /api/investigations/{investigation_id}/challenge and /second-opinion."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SignState = Literal["found", "not_seen", "speaks_against", "no_data"]
Outcome = Literal["answer_better", "challenger_better", "equal", "cannot_compare"]
OpinionStatus = Literal["agrees", "disagrees", "cannot_compare", "no_ai_answer"]


class SignOut(BaseModel):
    key: str = Field(description="Stable name of the rule, unique within a suspect.")
    text: str = Field(description="The sign we would expect, in plain words.")
    why: str = Field(description="Why this cause would leave this sign.")
    state: SignState
    detail: str = Field(
        description="What the stored evidence shows, or what is missing."
    )
    # Never empty for "found" and "speaks_against". Always empty for "no_data".
    evidence_ids: list[str] = Field(default_factory=list)


class SuspectOut(BaseModel):
    service: str
    category: str
    signs: list[SignOut]  # empty for the category "unknown": it expects nothing
    found: int
    not_seen: int
    speaks_against: int
    no_data: int


class AnswerOut(SuspectOut):
    """The stored rank-1 hypothesis, as the AI gave it (a review does not change it)."""

    hypothesis_id: str
    status: str


class ComparisonOut(BaseModel):
    outcome: Outcome
    text: str = Field(
        description="One or two plain sentences. No percentage, no proof."
    )


class ChallengeOut(BaseModel):
    investigation_id: str
    answer: AnswerOut | None  # None: the investigation has no AI answer
    challenger: SuspectOut
    comparison: ComparisonOut  # "cannot_compare" when answer is None


class RivalOut(BaseModel):
    service: str | None  # None: "no_clear_fault", which is about the whole shop
    category: str
    found: int
    total_signs: int
    text: str = Field(description="The comparison text of the Challenge rules.")


class SecondOpinionOut(BaseModel):
    investigation_id: str
    status: OpinionStatus
    compared: int = Field(description="Rivals that could be compared with the answer.")
    equal: int = Field(description="Rivals that fit the evidence equally well.")
    # The best rival, or all that tie for best. Without an AI answer: the one suspect
    # on top, if it is clear enough.
    rivals: list[RivalOut]
