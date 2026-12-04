"""Alerts.

    GET  /api/alerts?since=&status=&incident_id=&limit=
        newest first by starts_at; `since` is inclusive; limit 100, at most 500.
    POST /api/alerts
        body {name, service, severity, description, starts_at?}
        201 {alert, incident_id}. Stored with source="manual"; every submission is a
        new alert. Intake and grouping are in app/ingest/alerts.py.

Field names are those of the alerts table (db/models.py): `starts_at` and
`description`, where frontend/src/types/api.ts says `started_at` and `summary`.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import domain
from app.db.models import Alert
from app.db.session import get_session
from app.ingest.alerts import (
    AlertIn,
    AlertName,
    Description,
    ServiceName,
    Severity,
    StartsAt,
    ingest_alert,
)

router = APIRouter(tags=["alerts"])

SessionDep = Annotated[Session, Depends(get_session)]
Status = Literal[domain.ALERT_STATUSES]


class NewAlert(BaseModel):
    # Unknown fields are refused: a client cannot choose `source` or `labels`.
    model_config = ConfigDict(extra="forbid")

    name: AlertName
    service: ServiceName
    severity: Severity
    description: Description
    starts_at: StartsAt | None = None  # needs a time zone; default now


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: str | None
    name: str
    service: str | None  # the column allows NULL; intake always sets it
    severity: str | None
    status: str
    source: str
    description: str | None
    labels: dict[str, str]
    fingerprint: str
    starts_at: datetime
    received_at: datetime
    ends_at: datetime | None


class PostedAlert(BaseModel):
    alert: AlertOut
    incident_id: str


# TODO(auth): require the `responder` role once login exists (users.role).
@router.post("/alerts", status_code=201)
def post_alert(body: NewAlert, request: Request, session: SessionDep) -> PostedAlert:
    result = ingest_alert(
        session,
        AlertIn(**body.model_dump(), source="manual"),
        settings=request.app.state.settings,
    )
    session.commit()
    return PostedAlert(
        alert=AlertOut.model_validate(result.alert),
        incident_id=result.alert.incident_id,
    )


@router.get("/alerts")
def list_alerts(
    session: SessionDep,
    since: AwareDatetime | None = None,
    status: Status | None = None,
    incident_id: Annotated[str | None, Query(pattern=r"^INC-\d{1,12}$")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[AlertOut]:
    query = select(Alert)
    if since is not None:
        query = query.where(Alert.starts_at >= since)
    if status is not None:
        query = query.where(Alert.status == status)
    if incident_id is not None:
        query = query.where(Alert.incident_id == incident_id)
    query = query.order_by(
        Alert.starts_at.desc(), Alert.received_at.desc(), Alert.id
    ).limit(limit)
    return [AlertOut.model_validate(alert) for alert in session.scalars(query)]
