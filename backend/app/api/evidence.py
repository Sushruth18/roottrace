"""Evidence and traces (read only).

    GET  /api/evidence?investigation_id=&type=&service=
        Builds: MS, date not given.
    GET  /api/evidence/{id}?investigation_id=
        Builds: MS, date not given.
    GET  /api/traces/{trace_id}
        Builds: MS, date not given. Read telemetry through SK's TelemetrySource.

Evidence IDs (E-M-004) repeat between investigations, so /api/evidence/{id}
needs investigation_id to name one item.
"""

from fastapi import APIRouter

router = APIRouter(tags=["evidence"])
