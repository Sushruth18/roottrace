"""Investigations. Starting one only enqueues a job.

POST /api/incidents/{incident_id}/investigations
    body {reason?}. 202 {investigation_id, status: "queued"} or 409 if active.
GET  /api/incidents/{incident_id}/investigations
    list of {id, status, mode, started_at, finished_at}, newest first.
GET  /api/investigations/{investigation_id}
    full investigation detail (hypotheses, citations, considered_changes, llm_calls).
GET  /api/investigations/{investigation_id}/challenge?service=&category=
    the signs expected of the AI's answer and of another suspect, checked by fixed
    rules against the stored evidence (docs/challenge.md). 422 for the AI's own answer.
GET  /api/investigations/{investigation_id}/second-opinion
    every other suspect compared with the AI's answer by the same rules; says when one
    fits better. Advice only. 409 while the investigation is unfinished.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.errors import error_response
from app.challenge.schemas import ChallengeOut, SecondOpinionOut
from app.challenge.second_opinion import (
    UnfinishedInvestigationError,
    second_opinion_of_investigation,
)
from app.challenge.service import (
    InvestigationNotFoundError,
    SameSuspectError,
    challenge_investigation,
)
from app.core import domain
from app.db.models import Incident
from app.db.session import get_session
from app.investigations.schemas import (
    InvestigationDetailOut,
    InvestigationSummaryOut,
    StartInvestigationRequest,
    StartInvestigationResponse,
)
from app.investigations.service import (
    IncidentNotFoundError,
    get_investigation_detail,
    list_incident_investigations,
    start_investigation,
)

router = APIRouter(tags=["investigations"])

SessionDep = Annotated[Session, Depends(get_session)]


# TODO(auth): require the `responder` role once login exists (users.role).
@router.post(
    "/incidents/{incident_id}/investigations",
    status_code=202,
    response_model=StartInvestigationResponse,
)
def post_incident_investigation(
    incident_id: str,
    request: Request,
    session: SessionDep,
    body: StartInvestigationRequest | None = None,
) -> StartInvestigationResponse | JSONResponse:
    reason = body.reason if body is not None else None
    try:
        investigation, created = start_investigation(
            session,
            incident_id,
            reason=reason,
            trigger="manual",
            settings=request.app.state.settings,
        )
    except IncidentNotFoundError:
        raise HTTPException(404, "incident not found") from None

    if not created:
        session.rollback()
        return error_response(
            409,
            "investigation_running",
            f"investigation {investigation.id} is already {investigation.status}",
        )

    session.commit()
    return StartInvestigationResponse(
        investigation_id=str(investigation.id),
        status="queued",
    )


@router.get("/incidents/{incident_id}/investigations")
def get_incident_investigations(
    incident_id: str, request: Request, session: SessionDep
) -> list[InvestigationSummaryOut]:
    if session.get(Incident, incident_id) is None:
        raise HTTPException(404, "incident not found")
    return list_incident_investigations(
        session, incident_id, settings=request.app.state.settings
    )


@router.get("/investigations/{investigation_id}")
def get_investigation(
    investigation_id: str, request: Request, session: SessionDep
) -> InvestigationDetailOut:
    try:
        inv_uuid = uuid.UUID(investigation_id)
    except ValueError:
        raise HTTPException(404, "investigation not found") from None

    detail = get_investigation_detail(
        session, inv_uuid, settings=request.app.state.settings
    )
    if detail is None:
        raise HTTPException(404, "investigation not found")
    return detail


@router.get("/investigations/{investigation_id}/challenge")
def get_challenge(
    investigation_id: str,
    service: Literal[domain.SERVICES],
    category: Literal[domain.FAULT_CATEGORIES],
    session: SessionDep,
) -> ChallengeOut:
    try:
        inv_uuid = uuid.UUID(investigation_id)
    except ValueError:
        raise HTTPException(404, "investigation not found") from None
    try:
        return challenge_investigation(session, inv_uuid, service, category)
    except InvestigationNotFoundError:
        raise HTTPException(404, "investigation not found") from None
    except SameSuspectError:
        raise HTTPException(
            422, "this is already the AI's answer: pick another service or cause"
        ) from None


@router.get(
    "/investigations/{investigation_id}/second-opinion",
    response_model=SecondOpinionOut,
)
def get_second_opinion(
    investigation_id: str, session: SessionDep
) -> SecondOpinionOut | JSONResponse:
    try:
        inv_uuid = uuid.UUID(investigation_id)
    except ValueError:
        raise HTTPException(404, "investigation not found") from None
    try:
        return second_opinion_of_investigation(session, inv_uuid)
    except InvestigationNotFoundError:
        raise HTTPException(404, "investigation not found") from None
    except UnfinishedInvestigationError as error:
        return error_response(
            409,
            "investigation_running",
            f"investigation {inv_uuid} is still {error}",
        )
