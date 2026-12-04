"""Incidents, and the counts the Inbox shows.

GET  /api/incidents?status=&limit=
    [IncidentSummary], newest first (by opened_at); limit 100, at most 500.
GET  /api/incidents/{id}
    {incident, alerts, latest_investigation}; alerts oldest first.
    latest_investigation is null until investigations exist (MS, Dec 4).
GET  /api/stats
    {alerts_last_hour, incidents_last_hour, open_incidents, noise_reduction}

Not built yet:
GET  /api/incidents/{id}/stream
    server-sent events: investigation.step, hypothesis.updated,
    action.updated. Builds: MS, Dec 4.
GET  /api/incidents/{id}/topology
    service graph. Builds: MS, date not given.
GET  /api/incidents/{id}/timeline
    alerts, changes, events. Builds: MS, date not given.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.alerts import AlertOut
from app.core import domain
from app.db.models import Alert, Incident
from app.db.session import get_session

router = APIRouter(tags=["incidents"])

SessionDep = Annotated[Session, Depends(get_session)]
Status = Literal[domain.INCIDENT_STATUSES]
_INCIDENT_ID = re.compile(r"INC-\d{1,12}")
LAST_HOUR = timedelta(hours=1)


class IncidentSummary(BaseModel):
    id: str
    title: str
    status: str
    severity: str | None
    window_start: datetime | None
    window_end: datetime | None
    alert_count: int
    services: list[str]  # in the order their first alert arrived
    first_alert_at: datetime | None  # earliest and latest alerts.starts_at
    last_alert_at: datetime | None


class IncidentDetail(BaseModel):
    incident: IncidentSummary
    alerts: list[AlertOut]
    latest_investigation: None = None  # TODO(MS, Dec 4)


class Stats(BaseModel):
    alerts_last_hour: int  # by received_at
    incidents_last_hour: int  # incidents those alerts belong to
    open_incidents: int  # any status but resolved, of any age
    noise_reduction: float | None  # 1 - incidents / alerts; null without alerts


def _summaries(session: Session, incidents: list[Incident]) -> list[IncidentSummary]:
    """Counts and times come from the alerts themselves, in one query for all."""
    rows = session.execute(
        select(
            Alert.incident_id,
            Alert.service,
            func.count(),
            func.min(Alert.starts_at),
            func.max(Alert.starts_at),
        )
        .where(Alert.incident_id.in_([incident.id for incident in incidents]))
        .group_by(Alert.incident_id, Alert.service)
        .order_by(func.min(Alert.received_at), Alert.service)
    ).all()
    out = []
    for incident in incidents:
        mine = [row for row in rows if row.incident_id == incident.id]
        out.append(
            IncidentSummary(
                id=incident.id,
                title=incident.title,
                status=incident.status,
                severity=incident.severity,
                window_start=incident.window_start,
                window_end=incident.window_end,
                alert_count=sum(row[2] for row in mine),
                services=[row.service for row in mine if row.service],
                first_alert_at=min((row[3] for row in mine), default=None),
                last_alert_at=max((row[4] for row in mine), default=None),
            )
        )
    return out


@router.get("/incidents")
def list_incidents(
    session: SessionDep,
    status: Status | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[IncidentSummary]:
    query = select(Incident)
    if status is not None:
        query = query.where(Incident.status == status)
    query = query.order_by(
        Incident.opened_at.desc(),
        func.length(Incident.id).desc(),  # INC-10000 is newer than INC-9999
        Incident.id.desc(),
    ).limit(limit)
    return _summaries(session, list(session.scalars(query)))


@router.get("/incidents/{incident_id}")
def get_incident(incident_id: str, session: SessionDep) -> IncidentDetail:
    incident = None
    if _INCIDENT_ID.fullmatch(incident_id):
        incident = session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(404, "incident not found")
    alerts = session.scalars(
        select(Alert)
        .where(Alert.incident_id == incident.id)
        .order_by(Alert.starts_at, Alert.received_at, Alert.id)
    )
    return IncidentDetail(
        incident=_summaries(session, [incident])[0],
        alerts=[AlertOut.model_validate(alert) for alert in alerts],
    )


@router.get("/stats")
def get_stats(session: SessionDep) -> Stats:
    alerts, incidents = session.execute(
        select(func.count(), func.count(Alert.incident_id.distinct())).where(
            Alert.received_at >= func.now() - LAST_HOUR
        )
    ).one()
    open_incidents = session.scalar(
        select(func.count()).select_from(Incident).where(Incident.status != "resolved")
    )
    return Stats(
        alerts_last_hour=alerts,
        incidents_last_hour=incidents,
        open_incidents=open_incidents,
        noise_reduction=1 - incidents / alerts if alerts else None,
    )
