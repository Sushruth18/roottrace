"""Alerts.

    GET  /api/alerts?since=&status=
        alert feed. Builds: MS, date not given.
    POST /api/alerts
        body {name, service, severity, description, starts_at?}
        returns {alert, incident_id}. Builds: MS, Dec 3.

POST notes: description is at most 2000 characters; store source="manual",
compute `fingerprint`, and use now for a missing starts_at (both columns are
required). Events: alert.received, incident.created.
"""

from fastapi import APIRouter

router = APIRouter(tags=["alerts"])
