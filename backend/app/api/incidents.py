"""Incidents, and the counts the Inbox shows.

GET  /api/incidents?status=&limit=
    [IncidentSummary], newest first (by opened_at); limit 100, at most 500.
GET  /api/incidents/{id}
    {incident, alerts, latest_investigation}; alerts oldest first.
    latest_investigation is null until investigations exist (MS, Dec 4).
GET  /api/stats
    {alerts_last_hour, incidents_last_hour, open_incidents, noise_reduction}
GET  /api/incidents/{id}/topology
    {nodes: [{service, anomaly, role}], edges: [{from, to, error_rate, p95}]},
    the shape of the UI's IncidentTopology. Nodes and edges (caller -> callee) are
    the services table. role comes from the latest investigation: its rank-1
    service is origin, its symptom_services are symptom, the rest healthy (all
    healthy without one). anomaly is the highest severity (critical, warning) of
    the incident's alerts on that service, else none. error_rate and p95 are null:
    the database holds no per-edge metrics.

Not built yet:
GET  /api/incidents/{id}/stream
    server-sent events: investigation.step, hypothesis.updated,
    action.updated. Builds: MS, Dec 4.
GET  /api/incidents/{id}/timeline
    alerts, changes, events. Builds: MS, date not given.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.alerts import AlertOut
from app.core import domain, events
from app.db.models import Alert, Hypothesis, Incident, Investigation, Service
from app.db.session import get_session
from app.investigations.schemas import InvestigationSummaryOut
from app.investigations.service import (
    degraded_reason_of,
    get_latest_investigation_summary,
)

router = APIRouter(tags=["incidents"])

SessionDep = Annotated[Session, Depends(get_session)]
Status = Literal[domain.INCIDENT_STATUSES]
_INCIDENT_ID = re.compile(r"INC-\d{1,12}")
LAST_HOUR = timedelta(hours=1)
_HUB_LOCK = threading.Lock()
DEFAULT_SSE_PING_S = 15.0
DEFAULT_SSE_QUEUE_MAXSIZE = 64


def _get_event_hub(request: Request) -> events.EventHub:
    hub: events.EventHub | None = getattr(request.app.state, "event_hub", None)
    if hub is not None:
        return hub
    with _HUB_LOCK:
        hub = getattr(request.app.state, "event_hub", None)
        if hub is None:
            hub = events.EventHub(
                request.app.state.settings.database_url.get_secret_value()
            )
            hub.start()
            request.app.state.event_hub = hub
        return hub


def _format_sse(envelope: dict[str, Any]) -> str:
    data = json.dumps(envelope, sort_keys=True, separators=(",", ":"), default=str)
    return f"id: {envelope['id']}\nevent: {envelope['event']}\ndata: {data}\n\n"


def _latest_step_snapshot(
    factory: sessionmaker[Session], incident_id: str
) -> dict[str, Any] | None:
    with factory() as session:
        inv = session.scalars(
            select(Investigation)
            .where(Investigation.incident_id == incident_id)
            .order_by(Investigation.created_at.desc(), Investigation.id.desc())
            .limit(1)
        ).first()
        if inv is None:
            return None
        at = inv.finished_at or inv.started_at or inv.created_at
        reason = inv.error if inv.status == "failed" else degraded_reason_of(inv)
        detail = {"reason": reason} if reason is not None else None
        return {
            "id": f"snapshot:{inv.id}:{inv.status}",
            "incident_id": inv.incident_id,
            "event": events.INVESTIGATION_STEP,
            "data": {
                "investigation_id": str(inv.id),
                "step": inv.status,
                "status": inv.status,
                "detail": detail,
            },
            "at": at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        }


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
    latest_investigation: InvestigationSummaryOut | None = None


class Stats(BaseModel):
    alerts_last_hour: int  # by received_at
    incidents_last_hour: int  # incidents those alerts belong to
    open_incidents: int  # any status but resolved, of any age
    noise_reduction: float | None  # 1 - incidents / alerts; null without alerts


class TopologyNode(BaseModel):
    service: str
    anomaly: Literal["critical", "warning", "none"]
    role: Literal["origin", "symptom", "healthy"]


class TopologyEdge(BaseModel):
    from_: str = Field(serialization_alias="from")  # the caller
    to: str
    error_rate: float | None = None
    p95: float | None = None


class Topology(BaseModel):
    nodes: list[TopologyNode]
    edges: list[TopologyEdge]


def _topology(session: Session, incident_id: str) -> Topology:
    depends_on = {
        row.name: row.depends_on
        for row in session.execute(select(Service.name, Service.depends_on))
    }
    names = sorted(depends_on, key=domain.SERVICES.index)

    origin: str | None = None
    symptoms: set[str] = set()
    latest = session.scalars(
        select(Investigation)
        .where(Investigation.incident_id == incident_id)
        .order_by(Investigation.created_at.desc(), Investigation.id.desc())
        .limit(1)
    ).first()
    if latest is not None:
        origin = session.scalar(
            select(Hypothesis.service).where(
                Hypothesis.investigation_id == latest.id, Hypothesis.rank == 1
            )
        )
        symptoms = set(latest.symptom_services)

    severities = {
        (row.service, row.severity)
        for row in session.execute(
            select(Alert.service, Alert.severity).where(
                Alert.incident_id == incident_id
            )
        )
    }

    nodes = [
        TopologyNode(
            service=name,
            anomaly=next(
                (
                    level
                    for level in ("critical", "warning")
                    if (name, level) in severities
                ),
                "none",
            ),
            role="origin"
            if name == origin
            else "symptom"
            if name in symptoms
            else "healthy",
        )
        for name in names
    ]
    edges = [
        TopologyEdge(from_=name, to=callee)
        for name in names
        for callee in depends_on[name]
        if callee in depends_on
    ]
    return Topology(nodes=nodes, edges=edges)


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
def get_incident(
    incident_id: str, request: Request, session: SessionDep
) -> IncidentDetail:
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
        latest_investigation=get_latest_investigation_summary(
            session, incident.id, settings=request.app.state.settings
        ),
    )


@router.get("/incidents/{incident_id}/topology")
def get_topology(incident_id: str, session: SessionDep) -> Topology:
    incident = None
    if _INCIDENT_ID.fullmatch(incident_id):
        incident = session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(404, "incident not found")
    return _topology(session, incident.id)


@router.get("/incidents/{incident_id}/stream")
async def stream_incident_events(
    incident_id: str, request: Request
) -> StreamingResponse:
    factory: sessionmaker[Session] = request.app.state.session_factory
    incident = None
    if _INCIDENT_ID.fullmatch(incident_id):
        with factory() as session:
            incident = session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(404, "incident not found")
    ping_s: float = getattr(
        request.app.state, "sse_ping_interval_s", DEFAULT_SSE_PING_S
    )
    maxsize: int = getattr(
        request.app.state, "sse_queue_maxsize", DEFAULT_SSE_QUEUE_MAXSIZE
    )
    hub = _get_event_hub(request)
    loop = asyncio.get_running_loop()
    sub = hub.subscribe(incident.id, loop, maxsize=maxsize)

    async def event_stream() -> AsyncIterator[str]:
        try:
            snapshot = _latest_step_snapshot(factory, incident.id)
            if snapshot is not None:
                yield _format_sse(snapshot)
            else:
                # Flush response headers immediately so reverse proxies do not
                # buffer an idle stream waiting for the first investigation.
                yield ": connected\n\n"

            while True:
                try:
                    item = await asyncio.wait_for(sub.queue.get(), timeout=ping_s)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if item is None:
                    break
                if item.get("_reconnect"):
                    refreshed = _latest_step_snapshot(factory, incident.id)
                    if refreshed is not None:
                        yield _format_sse(refreshed)
                    continue
                yield _format_sse(item)
        finally:
            hub.unsubscribe(sub)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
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
