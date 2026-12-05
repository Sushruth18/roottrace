"""Pydantic API schemas for investigations and incident investigation summaries."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core import domain


class StartInvestigationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)


class StartInvestigationResponse(BaseModel):
    investigation_id: str
    status: Literal["queued"] = "queued"


class InvestigationSummaryOut(BaseModel):
    id: str
    status: str
    mode: str | None
    started_at: datetime | None
    finished_at: datetime | None


class ConfidenceOut(BaseModel):
    level: str | None
    score: float | None


class CitationOut(BaseModel):
    evidence_id: str
    role: Literal["support", "contradiction"]
    claim: str | None
    verification: str


class ReviewUserOut(BaseModel):
    id: str
    name: str


class HypothesisReviewOut(BaseModel):
    verdict: str
    corrected_service: str | None
    corrected_category: str | None
    note: str | None
    user: ReviewUserOut
    at: datetime


class HypothesisOut(BaseModel):
    id: str
    rank: int
    service: str
    category: str
    mechanism: str
    causality_note: str | None
    confirm_by: str | None
    status: str
    confidence: ConfidenceOut
    confidence_breakdown: dict[str, Any] | None = None
    missing_evidence: list[str]
    citations: list[CitationOut]
    allowed_verdicts: list[str] = Field(default_factory=list)
    review: HypothesisReviewOut | None = None


class ConsideredChangeOut(BaseModel):
    change_event_id: str
    evidence_id: str | None
    service: str | None
    kind: str
    at: datetime
    verdict: str
    reason: str


class LlmCallOut(BaseModel):
    id: str
    purpose: str
    model: str
    attempt: int
    status: str
    http_code: int | None
    latency_ms: int | None
    input_tokens: int | None
    output_tokens: int | None
    thinking_tokens: int | None
    est_cost_usd: float | None
    pack_bytes: int
    created_at: datetime


class InvestigationDetailOut(BaseModel):
    id: str
    incident_id: str
    status: Literal[domain.INVESTIGATION_STATUSES]
    mode: str | None
    reason: str | None
    trigger: str | None
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None = None
    coverage: dict[str, Any]
    candidates: list[Any]
    hypotheses: list[HypothesisOut]
    considered_changes: list[ConsideredChangeOut]
    data_gaps: list[str]
    llm_calls: list[LlmCallOut]
    hallucinated_dropped: int | None = None
