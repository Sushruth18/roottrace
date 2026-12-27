"""Pydantic request and response schemas for action lifecycle endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class QueueActionRequest(BaseModel):
    """Queue endpoints accept no client-supplied plan or parameters."""

    model_config = ConfigDict(extra="forbid")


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
    configmap: str | None = Field(default=None, exclude_if=lambda value: value is None)
    namespace: str | None = Field(default=None, exclude_if=lambda value: value is None)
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
    # Read-only, computed on every read by the check that approve and execute use:
    # can this action still be approved or run now, and if not, why (one sentence)?
    still_allowed: bool
    not_allowed_reason: str | None
    # Set while the action is open and a newer run ended without a supported answer.
    newer_run_note: str | None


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
