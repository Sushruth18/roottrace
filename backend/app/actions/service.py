"""Action approval, block, and cancel state machine and persistence service."""

from __future__ import annotations

import hmac
import uuid
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.actions.catalog import resolve_configmap_name
from app.actions.hashing import (
    EXECUTOR_NAMESPACE,
    MissingExpectedStateError,
    canonical_action_payload,
    compute_action_hash,
)
from app.actions.policy import PolicyDecision
from app.actions.reason import (
    REASON_GONE_CODE,
    VERSION_REMOVED_RULE,
    ReasonGone,
    action_policy_decision,
    find_reason_gone,
    reason_gone,
    record_refusal,
)
from app.actions.schemas import ActionOut, ApprovalOut
from app.actions.tokens import (
    TokenVerificationError,
    issue_approval_token,
    verify_action_token,
)
from app.ai.redaction import redact, redact_obj
from app.config import Settings, get_settings
from app.core import audit, events
from app.db.models import Action, Approval, Incident, Job, User
from app.reviews.newer_runs import newer_runs
from app.workers.jobs import enqueue

MAX_REASON_CHARS: Final[int] = 2000

DRY_RUN_ALLOWED_STATUSES: Final[tuple[str, ...]] = ("proposed",)
APPROVE_ALLOWED_STATUSES: Final[tuple[str, ...]] = ("dry_run_done",)
EXECUTE_ALLOWED_STATUSES: Final[tuple[str, ...]] = ("approved",)
BLOCK_ALLOWED_STATUSES: Final[tuple[str, ...]] = ("proposed", "dry_run_done")
CANCEL_ALLOWED_STATUSES: Final[tuple[str, ...]] = (
    "proposed",
    "dry_run_done",
    "approved",
)


class ActionNotFoundError(LookupError):
    """Raised when the target action does not exist."""


class IncidentNotFoundError(LookupError):
    """Raised when the target incident does not exist."""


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


class ActionReasonGoneError(RuntimeError):
    """Raised when the cause, investigation or incident behind an action is gone.

    The refusal is already written to the session (status, result, audit row), so the
    caller must commit, not roll back.
    """

    def __init__(self, gone: ReasonGone) -> None:
        self.rule = gone.rule
        super().__init__(gone.message)


class ActionHashMismatchError(RuntimeError):
    """Raised when a pre-stamped action_hash no longer matches canonical payload."""


class ApprovalTokenUnavailableError(RuntimeError):
    """Raised when an approved action lacks a valid unexpired approval token."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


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


def _refuse_if_reason_gone(
    session: Session,
    action: Action,
    *,
    attempted: str,
    user: User,
    now: datetime | None = None,
) -> None:
    """Block an action whose reason is gone, audit it and raise ActionReasonGoneError."""
    gone = reason_gone(session, action)
    if gone is None:
        return

    previous_status = action.status
    action.status = "blocked"
    action.approval_token = None
    action.approval_token_expires_at = None
    action.lease_token = None
    action.result = {
        "outcome": "refused",
        "code": REASON_GONE_CODE,
        "reason": gone.message,
    }
    session.flush()
    record_refusal(
        session,
        action,
        gone,
        attempted=attempted,
        previous_status=previous_status,
        user_id=user.id,
        at=now,
    )
    events.publish(
        session,
        action.incident_id,
        events.ACTION_UPDATED,
        events.action_updated_payload(str(action.id), action.status),
        at=now,
    )
    raise ActionReasonGoneError(gone)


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


_OVER: Final[dict[str, str]] = {
    "blocked": "This action was blocked.",
    "cancelled": "This action was cancelled.",
    "executing": "This action is already running.",
    "executed": "This action has already run.",
    "verified": "This action has already run.",
    "verification_failed": "This action has already run.",
    "failed": "This action failed and cannot be started again.",
}
_NEWER_WITHOUT_ANSWER: Final = "A newer investigation ended without a supported answer."


def _configmap_preview(action: Action) -> dict[str, Any]:
    """Only display the key changes bound to a successful server-side dry run."""
    try:
        expected = canonical_action_payload(action)["expected"]
    except ValueError as exc:
        raise MissingExpectedStateError(
            "The ConfigMap dry-run plan is invalid."
        ) from exc
    diff = action.dry_run_diff
    if (
        not isinstance(diff, dict)
        or not action.action_hash
        or diff.get("dry_run_server_side") != "passed"
        or "refused" in diff
    ):
        raise MissingExpectedStateError("A successful ConfigMap dry run is required.")
    changes = [
        {
            "key": item["key"],
            "current_value": item["from_value"],
            "restored_value": item["to_value"],
        }
        for item in expected["changes"]
    ]
    preview = {
        "action_type": action.action_id,
        "resource": f"ConfigMap/{expected['configmap']}",
        "namespace": expected["namespace"],
        "service": action.target,
        "configmap": expected["configmap"],
        "deployment": action.target,
        "restart_required": True,
        "dry_run_server_side": "passed",
        "key_changes": changes,
    }
    if (
        not action.action_hash.isascii()
        or not hmac.compare_digest(action.action_hash, compute_action_hash(action))
        or diff.get("restart_required") is not True
        or any(diff.get(k) != v for k, v in preview.items())
    ):
        raise ActionHashMismatchError("The ConfigMap plan does not match the dry run.")
    return preview


def _public_fields(data: dict | None, names: tuple[str, ...]) -> dict | None:
    if data is None:
        return None
    public = {key: data[key] for key in names if key in data}
    # Older rows may include Kubernetes or worker error bodies.
    if (
        public.get("code") in ("kubernetes_error", "execution_error")
        or public.get("refused") == "kubernetes_error"
    ):
        public["reason"] = (
            "The dry run could not be completed."
            if public.get("refused")
            else "Kubernetes did not confirm the operation. Check the recorded step outcomes."
        )
    return redact_obj(public)


def _why_not_allowed(session: Session, action: Action) -> str | None:
    """Why the action can no longer be approved or run, as the server would answer."""
    if action.status in _OVER:
        result = action.result or {}
        if result.get("code") == REASON_GONE_CODE:
            return result["reason"]
        return _OVER[action.status]

    gone = find_reason_gone(session, action)
    if gone is not None:
        return gone.message
    dry_run = action.dry_run_diff if isinstance(action.dry_run_diff, dict) else {}
    if dry_run.get("refused") == VERSION_REMOVED_RULE:
        return dry_run["reason"]
    policy = action_policy_decision(session, action)
    if not policy.allowed:
        return f"The action policy refuses it: {policy.reason}."
    expires_at = action.approval_token_expires_at
    if action.status == "approved" and (
        not action.approval_token
        or expires_at is None
        or expires_at <= datetime.now(UTC)
    ):
        return "The approval is no longer valid, so this action cannot run."
    return None


def _newer_run_note(session: Session, action: Action) -> str | None:
    if action.status in _OVER or action.investigation_id is None:
        return None
    newer = newer_runs(session, action.investigation_id)
    if not newer or newer[0].supported or newer[0].turned_down:
        return None
    return _NEWER_WITHOUT_ANSWER


def _serialize_action_row(
    session: Session, action: Action, latest: Approval | None
) -> ActionOut:
    not_allowed_reason = _why_not_allowed(session, action)
    configmap = None
    diff, result, verification = action.dry_run_diff, action.result, action.verification
    is_configmap = action.action_id == "revert_configmap"
    if is_configmap:
        configmap = resolve_configmap_name(action.target)
        if action.status == "proposed" or (
            isinstance(diff, dict) and "refused" in diff
        ):
            diff = (
                _public_fields(diff, ("refused", "reason"))
                if isinstance(diff, dict)
                else None
            )
            if action.status in ("dry_run_done", "approved"):
                not_allowed_reason = "A successful ConfigMap dry run is required."
        elif diff is not None or action.status in ("dry_run_done", "approved"):
            try:
                diff = _configmap_preview(action)
            except (MissingExpectedStateError, ActionHashMismatchError) as exc:
                diff = None
                not_allowed_reason = str(exc)
        result = _public_fields(
            result,
            (
                "outcome",
                "code",
                "reason",
                "duration_s",
                "replayed",
                "reconciled",
                "configmap_restored",
                "restart_confirmed",
                "needs_inspection",
            ),
        )
        verification = _public_fields(
            verification,
            (
                "outcome",
                "reason",
                "next_step",
                "started_at",
                "deadline_at",
                "finished_at",
                "next_check_at",
                "healthy_since",
                "interval_s",
                "stable_s",
                "timeout_s",
                "thresholds",
                "samples",
                "checks",
                "blockers",
                "hypothesis_status",
            ),
        )
    return ActionOut(
        configmap=configmap,
        namespace=EXECUTOR_NAMESPACE if configmap else None,
        still_allowed=not_allowed_reason is None,
        not_allowed_reason=not_allowed_reason,
        newer_run_note=_newer_run_note(session, action),
        id=str(action.id),
        incident_id=action.incident_id,
        hypothesis_id=str(action.hypothesis_id) if action.hypothesis_id else None,
        investigation_id=(
            str(action.investigation_id) if action.investigation_id else None
        ),
        action_id=action.action_id,
        target=action.target,
        params={} if is_configmap else dict(action.params),
        status=action.status,
        risk=action.risk,
        dry_run_diff=diff,
        action_hash=action.action_hash,
        rationale=redact_obj(action.rationale) if is_configmap else action.rationale,
        expected_effect=redact_obj(action.expected_effect)
        if is_configmap
        else action.expected_effect,
        result=result,
        verification=verification,
        executed_at=action.executed_at,
        verified_at=action.verified_at,
        created_at=action.created_at,
        latest_approval=approval_to_out(latest) if latest is not None else None,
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
    return _serialize_action_row(session, action, latest)


def get_action(session: Session, action_id: uuid.UUID | str) -> ActionOut:
    """Return a single serialized action or raise ActionNotFoundError."""
    action_uuid = _parse_action_uuid(action_id)
    out = serialize_action(session, action_uuid)
    if out is None:
        raise ActionNotFoundError(f"action {action_id!r} not found")
    return out


def list_incident_actions(session: Session, incident_id: str) -> list[ActionOut]:
    if session.get(Incident, incident_id) is None:
        raise IncidentNotFoundError(f"incident {incident_id!r} not found")
    actions = list(
        session.scalars(
            select(Action)
            .where(Action.incident_id == incident_id)
            .order_by(Action.created_at, Action.id)
        )
    )
    if not actions:
        return []
    action_ids = [action.id for action in actions]
    approvals = session.scalars(
        select(Approval)
        .where(Approval.action_id.in_(action_ids))
        .order_by(Approval.action_id, Approval.created_at.desc(), Approval.id.desc())
    )
    latest_by_action: dict[uuid.UUID, Approval] = {}
    for approval in approvals:
        latest_by_action.setdefault(approval.action_id, approval)
    return [
        _serialize_action_row(session, action, latest_by_action.get(action.id))
        for action in actions
    ]


def _record_queue_request(
    session: Session,
    action: Action,
    job: Job,
    user: User,
    event: str,
    now: datetime | None,
) -> None:
    if action.action_id == "revert_configmap":
        audit.record(
            session,
            actor="user",
            actor_user_id=user.id,
            event=event,
            entity="action",
            entity_id=str(action.id),
            at=now,
            payload={
                "action_id": action.action_id,
                "target": action.target,
                "job_id": job.id,
            },
        )


def queue_dry_run_action(
    session: Session,
    action_id: uuid.UUID | str,
    *,
    user: User,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> tuple[Action, Job]:
    """Queue a worker dry-run job for a ``proposed`` action. Does NOT commit."""
    settings = settings or get_settings()
    action = _lock_action(session, action_id)
    if action.status not in DRY_RUN_ALLOWED_STATUSES:
        raise InvalidActionTransitionError(
            action.status, "dry_run", DRY_RUN_ALLOWED_STATUSES
        )

    policy_decision = action_policy_decision(session, action)
    if not policy_decision.allowed:
        raise PolicyDeniedError(policy_decision)

    if action.action_id == "revert_configmap":
        _refuse_if_reason_gone(session, action, attempted="dry_run", user=user, now=now)

    job = enqueue(
        session,
        "dry_run_action",
        {"action_id": str(action.id)},
        dedupe_key=f"dry_run:{action.id}",
        max_attempts=settings.job_max_attempts,
    )
    _record_queue_request(session, action, job, user, "action.dry_run_requested", now)
    return action, job


def approve_action(
    session: Session,
    action_id: uuid.UUID | str,
    *,
    typed_target: str,
    reason: str | None = None,
    user: User,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> tuple[Action, Approval]:
    """Approve an action in ``dry_run_done`` status and store its HMAC approval token.

    Acquires ``SELECT ... FOR UPDATE`` on the ``actions`` row, evaluates policy,
    computes/verifies ``action_hash``, stores the single-use HMAC token on
    ``Action.approval_token`` (with expiry), inserts an append-only ``approvals``
    row, records a hash-chained ``audit_log`` row, and publishes ``action.updated``.
    Does NOT commit, return the raw token, or execute the action. An action whose
    reason is gone is blocked instead (``ActionReasonGoneError``).

    Prototype limitation: the API and worker share ``RT_APPROVAL_HMAC_KEY``, so
    the worker could also create valid HMAC tokens. Asymmetric Ed25519 key
    separation is deferred to polish week.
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

    if action.action_id == "revert_configmap":
        if typed_target != action.target:
            raise ActionValidationError("Type the exact service name to approve.")
        _configmap_preview(action)
        if clean_reason:
            clean_reason = redact(clean_reason).text
    if clean_target != action.target:
        raise ActionValidationError(
            f"typed_target {clean_target!r} does not match action target {action.target!r}"
        )
    _refuse_if_reason_gone(session, action, attempted="approve", user=user, now=now)

    policy_decision = action_policy_decision(session, action)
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
    action.approval_token = token
    action.approval_token_expires_at = expires_at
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
    return action, approval


def queue_execute_action(
    session: Session,
    action_id: uuid.UUID | str,
    *,
    user: User,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> tuple[Action, Job]:
    """Transition an ``approved`` action to ``executing`` and queue execution.

    Validates that a non-expired, hash-consistent approval token is stored on the
    row, transitions status to ``executing``, enqueues ``execute_action`` with
    ``max_attempts=1`` (no automatic retries and no token in ``job.payload``),
    and publishes ``action.updated``. Does NOT commit. An action whose reason is gone
    is blocked instead (``ActionReasonGoneError``).
    """
    settings = settings or get_settings()
    if settings.approval_hmac_key is None:
        raise RuntimeError("RT_APPROVAL_HMAC_KEY is not configured")

    action = _lock_action(session, action_id)
    if action.status not in EXECUTE_ALLOWED_STATUSES:
        raise InvalidActionTransitionError(
            action.status, "execute", EXECUTE_ALLOWED_STATUSES
        )
    if action.action_id == "revert_configmap":
        _configmap_preview(action)
    _refuse_if_reason_gone(session, action, attempted="execute", user=user, now=now)

    stored_token = action.approval_token
    expires_at = action.approval_token_expires_at
    if not isinstance(stored_token, str) or not stored_token.strip():
        raise ApprovalTokenUnavailableError(
            "approval_token_missing",
            "action has no stored approval token for execution",
        )

    check_now = now or datetime.now(UTC)
    if expires_at is None or expires_at <= check_now:
        raise ApprovalTokenUnavailableError(
            "approval_token_expired",
            "stored approval token has expired",
        )

    try:
        verify_action_token(
            stored_token,
            action,
            hmac_key=settings.approval_hmac_key,
            now=check_now,
        )
    except TokenVerificationError as exc:
        code = (
            "approval_token_expired"
            if exc.code in ("expired_token", "token_expired")
            else "approval_token_invalid"
        )
        raise ApprovalTokenUnavailableError(code, str(exc)) from exc

    action.status = "executing"
    action.lease_token = None
    job = enqueue(
        session,
        "execute_action",
        {"action_id": str(action.id)},
        dedupe_key=f"execute:{action.id}",
        max_attempts=1,
    )
    _record_queue_request(session, action, job, user, "action.execute_requested", now)
    events.publish(
        session,
        action.incident_id,
        events.ACTION_UPDATED,
        events.action_updated_payload(str(action.id), action.status),
        at=now,
    )
    return action, job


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
    if action.action_id == "revert_configmap":
        clean_reason = redact(clean_reason).text
    action.status = target_status
    action.approval_token = None
    action.approval_token_expires_at = None
    action.lease_token = None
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
