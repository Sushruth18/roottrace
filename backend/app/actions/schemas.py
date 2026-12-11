"""Pydantic request and response schemas for action lifecycle endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class ApproveActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    typed_target: str
    reason: str | None = None


class ActionReasonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str


class ApprovalOut(BaseModel):
    id: str
    action_id: str
    user_id: str
    decision: str
    reason: str | None
    typed_target: str | None
    action_hash: str | None
    nonce: str | None
    expires_at: datetime | None
    created_at: datetime


class ActionOut(BaseModel):
    id: str
    incident_id: str
    hypothesis_id: str | None
    investigation_id: str | None
    action_id: str
    target: str
    params: dict[str, Any]
    status: str
    risk: str
    dry_run_diff: dict[str, Any] | None
    action_hash: str | None
    rationale: str | None
    expected_effect: str | None
    result: dict[str, Any] | None = None
    verification: dict[str, Any] | None = None
    executed_at: datetime | None = None
    verified_at: datetime | None = None
    created_at: datetime
    latest_approval: ApprovalOut | None = None


class ApproveActionResponse(BaseModel):
    action: ActionOut
    approval: ApprovalOut


class ActionDecisionResponse(BaseModel):
    action: ActionOut
    approval: ApprovalOut


class QueuedActionResponse(BaseModel):
    job_id: int
    status: str
    action: ActionOut
