"""Incidents.

GET  /api/incidents?status=
    list. Builds: MS, Dec 4.
GET  /api/incidents/{id}
    {incident, alerts, latest_investigation}. Builds: MS, Dec 4.
GET  /api/incidents/{id}/stream
    server-sent events: investigation.step, hypothesis.updated,
    action.updated. Builds: MS, Dec 4.
GET  /api/incidents/{id}/topology
    service graph. Builds: MS, date not given.
GET  /api/incidents/{id}/timeline
    alerts, changes, events. Builds: MS, date not given.
"""

from fastapi import APIRouter

router = APIRouter(tags=["incidents"])
