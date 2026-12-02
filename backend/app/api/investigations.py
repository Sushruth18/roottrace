"""Investigations. Starting one only enqueues a job.

    POST /api/incidents/{id}/investigations
        body {reason?}. Builds: MS, Dec 4.
    GET  /api/investigations/{id}
        Builds: MS, Dec 4.

At most one running investigation per incident: enqueue "investigate" with
dedupe_key="investigate:<incident_id>".
"""

from fastapi import APIRouter

router = APIRouter(tags=["investigations"])
