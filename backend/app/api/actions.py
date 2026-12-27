"""Remediation actions. This API never writes to Kubernetes.

GET  /api/incidents/{id}/actions
    Builds: MS, date not given.
GET  /api/actions/{id}
    Builds: MS, date not given.
POST /api/actions/{id}/dry-run
    Role: responder. Builds: MS with SK, Dec 8.
POST /api/actions/{id}/approve
    body {typed_target, reason?}. Role: approver. Builds: MS, Dec 6.
POST /api/actions/{id}/block
    body {reason}. Role: responder, approver. Builds: MS, Dec 6.
POST /api/actions/{id}/cancel
    body {reason}. Role: responder, approver. Builds: MS, Dec 6.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.actions.hashing import MissingExpectedStateError
from app.actions.reason import REASON_GONE_CODE
from app.actions.schemas import (
    ActionDecisionResponse,
    ActionOut,
    ActionReasonRequest,
    ApproveActionRequest,
    ApproveActionResponse,
    QueueActionRequest,
    QueuedActionResponse,
)
from app.actions.service import (
    ActionHashMismatchError,
    ActionNotFoundError,
    ActionReasonGoneError,
    ActionValidationError,
    ApprovalTokenUnavailableError,
    IncidentNotFoundError,
    InvalidActionTransitionError,
    PolicyDeniedError,
    approval_to_out,
    approve_action,
    block_action,
    cancel_action,
    get_action,
    list_incident_actions,
    queue_dry_run_action,
    queue_execute_action,
    serialize_action,
)
from app.api.deps import SessionDep, require_role
from app.api.errors import error_response
from app.core import audit
from app.db.models import Action, User

router = APIRouter(tags=["actions"])

ApproverUserDep = Annotated[User, Depends(require_role("approver"))]
ResponderOrApproverDep = Annotated[User, Depends(require_role("responder", "approver"))]


def _error_for_exception(
    session: Session,
    exc: Exception,
    *,
    action_id: str | None = None,
    user: User | None = None,
    attempted: str | None = None,
) -> JSONResponse:
    if isinstance(exc, ActionReasonGoneError):
        session.commit()  # the refusal itself: blocked, with its audit row
        return error_response(409, REASON_GONE_CODE, str(exc), rule=exc.rule)
    session.rollback()
    if isinstance(exc, (ActionNotFoundError, IncidentNotFoundError)):
        return error_response(404, "not_found", str(exc))
    if (
        user is not None
        and action_id is not None
        and (
            isinstance(exc, (PolicyDeniedError, ApprovalTokenUnavailableError))
            or attempted == "approve"
        )
    ):
        # Record a refused request after discarding any changes. Reason-gone
        # refusals already committed their own action.blocked row above.
        try:
            key = UUID(action_id)
        except ValueError:
            return error_response(404, "not_found", "Action not found")
        action = session.get(Action, key)
        if action is not None and action.action_id == "revert_configmap":
            if isinstance(exc, PolicyDeniedError):
                rule = exc.decision.rule
            elif isinstance(exc, ApprovalTokenUnavailableError):
                rule = exc.code
            else:
                rule = type(exc).__name__
            audit.record(
                session,
                actor="system",
                actor_user_id=user.id,
                event="action.approval_rejected"
                if attempted == "approve"
                else "action.blocked",
                entity="action",
                entity_id=str(action.id),
                payload={
                    "action_id": action.action_id,
                    "target": action.target,
                    "attempted": attempted,
                    "rule": rule,
                    "new_status": action.status,
                },
            )
            session.commit()
    if isinstance(exc, ActionValidationError):
        return error_response(422, "validation_error", str(exc))
    if isinstance(exc, InvalidActionTransitionError):
        return error_response(
            409,
            "invalid_transition",
            str(exc),
            allowed_statuses=exc.allowed_statuses,
        )
    if isinstance(exc, PolicyDeniedError):
        return error_response(
            409,
            "policy_denied",
            str(exc),
            rule=exc.decision.rule,
        )
    if isinstance(exc, MissingExpectedStateError):
        return error_response(409, "missing_dry_run_expected", str(exc))
    if isinstance(exc, ActionHashMismatchError):
        return error_response(409, "action_hash_mismatch", str(exc))
    if isinstance(exc, ApprovalTokenUnavailableError):
        return error_response(409, exc.code, str(exc))
    raise exc


@router.get(
    "/incidents/{incident_id}/actions",
    response_model=list[ActionOut],
)
def get_incident_actions(
    incident_id: str,
    session: SessionDep,
) -> list[ActionOut] | JSONResponse:
    try:
        return list_incident_actions(session, incident_id)
    except IncidentNotFoundError as exc:
        return _error_for_exception(session, exc)


@router.get(
    "/actions/{action_id}",
    response_model=ActionOut,
)
def get_action_detail(
    action_id: str,
    session: SessionDep,
) -> ActionOut | JSONResponse:
    try:
        return get_action(session, action_id)
    except ActionNotFoundError as exc:
        return _error_for_exception(session, exc)


@router.post(
    "/actions/{action_id}/dry-run",
    status_code=202,
    response_model=QueuedActionResponse,
)
def post_dry_run_action(
    action_id: str,
    request: Request,
    session: SessionDep,
    user: ResponderOrApproverDep,
    body: QueueActionRequest | None = None,
) -> QueuedActionResponse | JSONResponse:
    try:
        action, job = queue_dry_run_action(
            session,
            action_id,
            user=user,
            settings=request.app.state.settings,
        )
    except (
        ActionNotFoundError,
        ActionReasonGoneError,
        InvalidActionTransitionError,
        PolicyDeniedError,
    ) as exc:
        return _error_for_exception(
            session, exc, action_id=action_id, user=user, attempted="dry_run"
        )

    session.commit()
    out = serialize_action(session, action.id)
    assert out is not None
    return QueuedActionResponse(job_id=job.id, status=job.status, action=out)


@router.post(
    "/actions/{action_id}/approve",
    response_model=ApproveActionResponse,
)
def post_approve_action(
    action_id: str,
    body: ApproveActionRequest,
    request: Request,
    session: SessionDep,
    user: ApproverUserDep,
) -> ApproveActionResponse | JSONResponse:
    try:
        action, approval = approve_action(
            session,
            action_id,
            typed_target=body.typed_target,
            reason=body.reason,
            user=user,
            settings=request.app.state.settings,
        )
    except (
        ActionNotFoundError,
        ActionReasonGoneError,
        ActionValidationError,
        InvalidActionTransitionError,
        PolicyDeniedError,
        MissingExpectedStateError,
        ActionHashMismatchError,
    ) as exc:
        return _error_for_exception(
            session, exc, action_id=action_id, user=user, attempted="approve"
        )

    session.commit()
    out = serialize_action(session, action.id)
    assert out is not None
    return ApproveActionResponse(
        action=out,
        approval=approval_to_out(approval),
    )


@router.post(
    "/actions/{action_id}/execute",
    status_code=202,
    response_model=QueuedActionResponse,
)
def post_execute_action(
    action_id: str,
    request: Request,
    session: SessionDep,
    user: ApproverUserDep,
    body: QueueActionRequest | None = None,
) -> QueuedActionResponse | JSONResponse:
    try:
        action, job = queue_execute_action(
            session,
            action_id,
            user=user,
            settings=request.app.state.settings,
        )
    except (
        ActionNotFoundError,
        ActionReasonGoneError,
        InvalidActionTransitionError,
        ApprovalTokenUnavailableError,
        MissingExpectedStateError,
        ActionHashMismatchError,
    ) as exc:
        return _error_for_exception(
            session, exc, action_id=action_id, user=user, attempted="execute"
        )

    session.commit()
    out = serialize_action(session, action.id)
    assert out is not None
    return QueuedActionResponse(job_id=job.id, status=job.status, action=out)


@router.post(
    "/actions/{action_id}/block",
    response_model=ActionDecisionResponse,
)
def post_block_action(
    action_id: str,
    body: ActionReasonRequest,
    session: SessionDep,
    user: ResponderOrApproverDep,
) -> ActionDecisionResponse | JSONResponse:
    try:
        action, approval = block_action(
            session,
            action_id,
            reason=body.reason,
            user=user,
        )
    except (
        ActionNotFoundError,
        ActionValidationError,
        InvalidActionTransitionError,
    ) as exc:
        return _error_for_exception(session, exc)

    session.commit()
    out = serialize_action(session, action.id)
    assert out is not None
    return ActionDecisionResponse(
        action=out,
        approval=approval_to_out(approval),
    )


@router.post(
    "/actions/{action_id}/cancel",
    response_model=ActionDecisionResponse,
)
def post_cancel_action(
    action_id: str,
    body: ActionReasonRequest,
    session: SessionDep,
    user: ResponderOrApproverDep,
) -> ActionDecisionResponse | JSONResponse:
    try:
        action, approval = cancel_action(
            session,
            action_id,
            reason=body.reason,
            user=user,
        )
    except (
        ActionNotFoundError,
        ActionValidationError,
        InvalidActionTransitionError,
    ) as exc:
        return _error_for_exception(session, exc)

    session.commit()
    out = serialize_action(session, action.id)
    assert out is not None
    return ActionDecisionResponse(
        action=out,
        approval=approval_to_out(approval),
    )
