"""Code behind an investigation (read only).

GET /api/investigations/{investigation_id}/code
    The line that failed, the release that brought it and the value that set it off,
    computed when asked and never stored (like the second opinion).
    Response: app.codefix.schemas.CodeResponse. 404 for an unknown investigation.
Reads: change_events and the stored evidence, the telemetry seam (Loki) and a local git
clone named in app/codefix/code_sources.toml. It writes nothing and fetches nothing.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.deps import SessionDep
from app.challenge.service import InvestigationNotFoundError
from app.codefix.schemas import CodeResponse
from app.codefix.service import code_of_investigation
from app.codefix.sources import CodeSources, load_sources
from app.telemetry.bundle import get_telemetry_source
from app.telemetry.errors import TelemetryMissing
from app.telemetry.source import TelemetrySource

router = APIRouter(tags=["code"])


class _NoTelemetry:
    """Stands in when the telemetry source cannot be built (a bundle that is not on
    disk, a bad setting): every log question comes back missing, with the reason."""

    mode = "live"

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def loki_query_range(self, *args: object, **kwargs: object) -> TelemetryMissing:
        return TelemetryMissing(
            source="loki", key="loki_query_range", reason=self.reason
        )


def get_code_sources() -> CodeSources:
    return load_sources()


def get_code_telemetry(request: Request) -> TelemetrySource:
    try:
        return get_telemetry_source(request.app.state.settings)
    except (OSError, ValueError) as exc:
        return _NoTelemetry(f"the telemetry source is not available: {exc}")  # type: ignore[return-value]


@router.get("/investigations/{investigation_id}/code", response_model=CodeResponse)
def get_code(
    investigation_id: str,
    session: SessionDep,
    source: Annotated[TelemetrySource, Depends(get_code_telemetry)],
    sources: Annotated[CodeSources, Depends(get_code_sources)],
) -> CodeResponse:
    try:
        inv_uuid = uuid.UUID(investigation_id)
    except ValueError:
        raise HTTPException(404, "investigation not found") from None
    try:
        return code_of_investigation(session, inv_uuid, source, sources)
    except InvestigationNotFoundError:
        raise HTTPException(404, "investigation not found") from None
