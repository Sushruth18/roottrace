"""Action approval, block, and cancel state machine and persistence service."""

from __future__ import annotations

import hmac
import uuid
from datetime import datetime
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.actions.hashing import compute_action_hash
from app.actions.policy import HypothesisContext, PolicyDecision, evaluate_policy
from app.actions.schemas import ActionOut, ApprovalOut
from app.actions.tokens import issue_approval_token
from app.config import Settings, get_settings
from app.core import audit, events
from app.db.models import Action, Approval, Hypothesis, Review, User

MAX_REASON_CHARS: Final[int] = 2000

APPROVE_ALLOWED_STATUSES: Final[tuple[str, ...]] = ("dry_run_done",)
BLOCK_ALLOWED_STATUSES: Final[tuple[str, ...]] = ("proposed", "dry_run_done")
CANCEL_ALLOWED_STATUSES: Final[tuple[str, ...]] = (
    "proposed",
    "dry_run_done",
    "approved",
)


class ActionNotFoundError(LookupError):
    """Raised when the target action does not exist."""


class ActionValidationError(ValueError):
    """Raised on 422 input validation errors for action decisions."""


class InvalidActionTransitionError(RuntimeError):
    """Raised when the requested decision is invalid for the action's status."""

    def __init__(
        self,
        current_status: str,
        decision: str,
        allowed_statuses: tuple[str, ...],
    ) -> None:
        self.current_status = current_status
        self.decision = decision
        self.allowed_statuses = list(allowed_statuses)
        super().__init__(f"cannot {decision} action when status is {current_status!r}")


class PolicyDeniedError(RuntimeError):
    """Raised when the action policy engine rejects an approval."""

    def __init__(self, decision: PolicyDecision) -> None:
        self.decision = decision
        super().__init__(decision.reason or "action denied by policy")


class ActionHashMismatchError(RuntimeError):
    """Raised when a pre-stamped action_hash no longer matches canonical payload."""


def _clean_text(value: str | None, *, field: str) -> str | None:
    if value is None:
        return None
    if "\x00" in value or any("\ud800" <= ch <= "\udfff" for ch in value):
        raise ActionValidationError(
            f"{field} contains characters that cannot be stored"
        )
    trimmed = value.strip()
    if len(trimmed) > MAX_REASON_CHARS:
        raise ActionValidationError(
            f"{field} must be at most {MAX_REASON_CHARS} characters"
        )
    return trimmed or None


def _parse_action_uuid(action_id: uuid.UUID | str) -> uuid.UUID:
    if isinstance(action_id, uuid.UUID):
        return action_id
    try:
        return uuid.UUID(str(action_id))
    except ValueError as err:
        raise ActionNotFoundError(f"action {action_id!r} not found") from err


def _lock_action(session: Session, action_id: uuid.UUID | str) -> Action:
    action_uuid = _parse_action_uuid(action_id)
    action = session.scalars(
        select(Action).where(Action.id == action_uuid).with_for_update()
    ).one_or_none()
    if action is None:
        raise ActionNotFoundError(f"action {action_id!r} not found")
    return action


def _load_hypothesis_context(
    session: Session, hypothesis_id: uuid.UUID | None
) -> HypothesisContext | None:
    if hypothesis_id is None:
        return None
    hyp = session.get(Hypothesis, hypothesis_id)
    if hyp is None:
        return None
    corrected_service: str | None = None
    if hyp.status == "human_corrected":
        rev = session.scalars(
            select(Review)
            .where(Review.hypothesis_id == hyp.id, Review.verdict == "correct")
            .order_by(Review.created_at.desc(), Review.id.desc())
            .limit(1)
        ).first()
        corrected_service = rev.corrected_service if rev is not None else None
    return HypothesisContext(
        id=hyp.id,
        service=hyp.service,
        status=hyp.status,
        corrected_service=corrected_service,
    )


def approval_to_out(approval: Approval) -> ApprovalOut:
    return ApprovalOut(
        id=str(approval.id),
        action_id=str(approval.action_id),
        user_id=str(approval.user_id),
        decision=approval.decision,
        reason=approval.reason,
        typed_target=approval.typed_target,
        action_hash=approval.action_hash,
        nonce=approval.nonce,
        expires_at=approval.expires_at,
        created_at=approval.created_at,
    )


def serialize_action(session: Session, action_id: uuid.UUID) -> ActionOut | None:
    action = session.get(Action, action_id)
    if action is None:
        return None
    latest = session.scalars(
        select(Approval)
        .where(Approval.action_id == action.id)
        .order_by(Approval.created_at.desc(), Approval.id.desc())
        .limit(1)
    ).first()
    return ActionOut(
        id=str(action.id),
        incident_id=action.incident_id,
        hypothesis_id=str(action.hypothesis_id) if action.hypothesis_id else None,
        investigation_id=(
            str(action.investigation_id) if action.investigation_id else None
        ),
        action_id=action.action_id,
        target=action.target,
        params=dict(action.params),
        status=action.status,
        risk=action.risk,
        dry_run_diff=(
            dict(action.dry_run_diff) if action.dry_run_diff is not None else None
        ),
        action_hash=action.action_hash,
        rationale=action.rationale,
        expected_effect=action.expected_effect,
        created_at=action.created_at,
        latest_approval=approval_to_out(latest) if latest is not None else None,
    )


def approve_action(
    session: Session,
    action_id: uuid.UUID | str,
    *,
    typed_target: str,
    reason: str | None = None,
    user: User,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> tuple[Action, Approval, str]:
    """Approve an action in ``dry_run_done`` status and mint an HMAC approval token.

    Acquires ``SELECT ... FOR UPDATE`` on the ``actions`` row, evaluates policy,
    computes/verifies ``action_hash``, inserts an append-only ``approvals`` row,
    records a hash-chained ``audit_log`` row, and publishes ``action.updated``.
    Does NOT commit and never executes the action.
    """
    settings = settings or get_settings()
    if settings.approval_hmac_key is None:
        raise RuntimeError("RT_APPROVAL_HMAC_KEY is not configured")

    clean_target = _clean_text(typed_target, field="typed_target")
    if clean_target is None:
        raise ActionValidationError("typed_target is required")
    clean_reason = _clean_text(reason, field="reason")

    action = _lock_action(session, action_id)
    if action.status not in APPROVE_ALLOWED_STATUSES:
        raise InvalidActionTransitionError(
            action.status, "approve", APPROVE_ALLOWED_STATUSES
        )

    if clean_target != action.target:
        raise ActionValidationError(
            f"typed_target {clean_target!r} does not match action target {action.target!r}"
        )

    hyp_ctx = _load_hypothesis_context(session, action.hypothesis_id)
    policy_decision = evaluate_policy(
        action_id=action.action_id,
        target=action.target,
        params=action.params,
        hypothesis=hyp_ctx,
        require_hypothesis=action.hypothesis_id is not None,
    )
    if not policy_decision.allowed:
        raise PolicyDeniedError(policy_decision)

    computed_hash = compute_action_hash(action)
    if action.action_hash is not None and not hmac.compare_digest(
        action.action_hash, computed_hash
    ):
        raise ActionHashMismatchError(
            "stored action_hash does not match canonical action payload"
        )

    approver = (user.display_name or "").strip() or user.username
    token, claims, expires_at = issue_approval_token(
        action_id=action.id,
        action_hash=computed_hash,
        user_id=user.id,
        approver=approver,
        hmac_key=settings.approval_hmac_key,
        ttl_seconds=settings.approval_ttl_seconds,
        now=now,
    )

    previous_status = action.status
    action.action_hash = computed_hash
    action.status = "approved"
    approval = Approval(
        action_id=action.id,
        user_id=user.id,
        decision="approve",
        reason=clean_reason,
        typed_target=clean_target,
        action_hash=computed_hash,
        nonce=claims.nonce,
        expires_at=expires_at,
    )
    session.add(approval)
    session.flush()

    audit.record(
        session,
        actor="user",
        actor_user_id=user.id,
        event="action.approved",
        entity="action",
        entity_id=str(action.id),
        payload={
            "action_id": action.action_id,
            "target": action.target,
            "action_hash": computed_hash,
            "approval_id": str(approval.id),
            "nonce": claims.nonce,
            "expires_at": audit.utc_iso(expires_at),
            "previous_status": previous_status,
            "new_status": action.status,
            "reason_len": len(clean_reason or ""),
        },
        at=now,
    )
    events.publish(
        session,
        action.incident_id,
        events.ACTION_UPDATED,
        events.action_updated_payload(str(action.id), action.status),
        at=now,
    )
    return action, approval, token


def _record_negative_decision(
    session: Session,
    action_id: uuid.UUID | str,
    *,
    decision: str,
    target_status: str,
    allowed_statuses: tuple[str, ...],
    audit_event: str,
    reason: str,
    user: User,
    now: datetime | None = None,
) -> tuple[Action, Approval]:
    clean_reason = _clean_text(reason, field="reason")
    if clean_reason is None:
        raise ActionValidationError(f"reason is required to {decision} an action")

    action = _lock_action(session, action_id)
    if action.status not in allowed_statuses:
        raise InvalidActionTransitionError(action.status, decision, allowed_statuses)

    previous_status = action.status
    action.status = target_status
    approval = Approval(
        action_id=action.id,
        user_id=user.id,
        decision=decision,
        reason=clean_reason,
    )
    session.add(approval)
    session.flush()

    audit.record(
        session,
        actor="user",
        actor_user_id=user.id,
        event=audit_event,
        entity="action",
        entity_id=str(action.id),
        payload={
            "action_id": action.action_id,
            "target": action.target,
            "approval_id": str(approval.id),
            "previous_status": previous_status,
            "new_status": action.status,
            "reason_len": len(clean_reason),
        },
        at=now,
    )
    events.publish(
        session,
        action.incident_id,
        events.ACTION_UPDATED,
        events.action_updated_payload(str(action.id), action.status),
        at=now,
    )
    return action, approval


def block_action(
    session: Session,
    action_id: uuid.UUID | str,
    *,
    reason: str,
    user: User,
    now: datetime | None = None,
) -> tuple[Action, Approval]:
    """Block a proposed or dry-run action. Does NOT commit."""
    return _record_negative_decision(
        session,
        action_id,
        decision="block",
        target_status="blocked",
        allowed_statuses=BLOCK_ALLOWED_STATUSES,
        audit_event="action.blocked",
        reason=reason,
        user=user,
        now=now,
    )


def cancel_action(
    session: Session,
    action_id: uuid.UUID | str,
    *,
    reason: str,
    user: User,
    now: datetime | None = None,
) -> tuple[Action, Approval]:
    """Cancel a proposed, dry-run, or approved action before execution. Does NOT commit."""
    return _record_negative_decision(
        session,
        action_id,
        decision="cancel",
        target_status="cancelled",
        allowed_statuses=CANCEL_ALLOWED_STATUSES,
        audit_event="action.cancelled",
        reason=reason,
        user=user,
        now=now,
    )
