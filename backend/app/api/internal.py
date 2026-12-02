"""Internal endpoints, not used by the frontend.

Implemented:
    POST /api/internal/jobs/noop   enqueue a "noop" job. Registered only when
                                   RT_ENV=dev; it has no authentication.

Not built:
    POST /internal/execute         executor only (note: no /api prefix, so it is
                                   not served by this router). Builds: SK, with
                                   MS wiring the dry run to it on Dec 8.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.workers.jobs import enqueue

router = APIRouter(prefix="/internal", tags=["internal"])
dev_router = APIRouter(prefix="/internal", tags=["internal (dev only)"])

SessionDep = Annotated[Session, Depends(get_session)]


class QueuedJob(BaseModel):
    job_id: int
    status: str


@dev_router.post("/jobs/noop", status_code=202)
def enqueue_noop(request: Request, session: SessionDep) -> QueuedJob:
    job = enqueue(
        session, "noop", max_attempts=request.app.state.settings.job_max_attempts
    )
    session.commit()
    return QueuedJob(job_id=job.id, status=job.status)
