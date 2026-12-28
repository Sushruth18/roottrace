"""Code behind an investigation (read only).

GET /api/investigations/{investigation_id}/code
    The line that failed, the release that brought it and the value that set it off,
    computed when asked and never stored (like the second opinion).
    Response: app.codefix.schemas.CodeResponse. 404 for an unknown investigation.
POST /api/investigations/{investigation_id}/code-fix
    Asks Gemini for one small change and one test, checks them by fixed rules and stores
    them. Role: responder. Response: app.codefix.schemas.CodeFixResponse, "drafted" or
    "refused" (a check failed). 409 without a confirmed line or when the current fix is
    approved, testing or proven; 503 when Gemini is unavailable. Neither saves anything.
GET /api/investigations/{investigation_id}/code-fix
    The stored fix. 404 when there is none.
The code reader reads: change_events and the stored evidence, the telemetry seam (Loki) and a local git
clone named in app/codefix/code_sources.toml. It writes nothing and fetches nothing.
A draft is only stored: its code is never run here and the clone is never edited.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from app.ai.gemini_client import GeminiClient
from app.ai.llm_calls import JsonlSink
from app.ai.llm_config import GeminiConfigError, GeminiSettings
from app.ai.llm_db_sink import CombinedSink, DbSink
from app.ai.llm_policy import GeminiUnavailable
from app.api.deps import SessionDep, require_role
from app.api.errors import error_response
from app.challenge.service import InvestigationNotFoundError
from app.codefix.draft import CannotDraft, FixLocked, draft_fix
from app.codefix.schemas import CodeFixResponse, CodeResponse
from app.codefix.service import code_of_investigation
from app.codefix.sources import CodeSources, load_sources
from app.codefix.store import load_fix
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


def get_fix_root() -> Path | None:
    return None  # the store's own folder


def get_draft_client(request: Request) -> Callable[[], GeminiClient]:
    """Makes the client when it is needed, so that a missing key stops only a draft."""

    def make() -> GeminiClient:
        config = GeminiSettings.from_env()
        sessions = request.app.state.session_factory
        sink = CombinedSink(JsonlSink(config.call_log_path), DbSink(sessions))
        return GeminiClient(config, sink=sink)

    return make


def _known_id(investigation_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(investigation_id)
    except ValueError:
        raise HTTPException(404, "investigation not found") from None


@router.get("/investigations/{investigation_id}/code", response_model=CodeResponse)
def get_code(
    investigation_id: str,
    session: SessionDep,
    source: Annotated[TelemetrySource, Depends(get_code_telemetry)],
    sources: Annotated[CodeSources, Depends(get_code_sources)],
) -> CodeResponse:
    inv_uuid = _known_id(investigation_id)
    try:
        return code_of_investigation(session, inv_uuid, source, sources)
    except InvestigationNotFoundError:
        raise HTTPException(404, "investigation not found") from None


@router.post(
    "/investigations/{investigation_id}/code-fix",
    response_model=CodeFixResponse,
    dependencies=[Depends(require_role("responder", "approver"))],
)
def post_code_fix(
    investigation_id: str,
    session: SessionDep,
    source: Annotated[TelemetrySource, Depends(get_code_telemetry)],
    sources: Annotated[CodeSources, Depends(get_code_sources)],
    make_client: Annotated[Callable[[], GeminiClient], Depends(get_draft_client)],
    root: Annotated[Path | None, Depends(get_fix_root)],
) -> CodeFixResponse | JSONResponse:
    inv_uuid = _known_id(investigation_id)
    try:
        code = code_of_investigation(session, inv_uuid, source, sources)
    except InvestigationNotFoundError:
        raise HTTPException(404, "investigation not found") from None
    session.rollback()  # give the connection back: Gemini may take a while
    try:
        return draft_fix(str(inv_uuid), code, sources, make_client, root)
    except CannotDraft as exc:
        return error_response(409, "cannot_draft", str(exc))
    except FixLocked as exc:
        return error_response(409, "fix_locked", str(exc))
    except GeminiUnavailable as exc:
        return error_response(
            503,
            "gemini_unavailable",
            f"Gemini is unavailable ({exc.reason}); no draft was saved",
        )
    except GeminiConfigError:
        return error_response(
            503, "gemini_unavailable", "Gemini is not set up; no draft was saved"
        )


@router.get(
    "/investigations/{investigation_id}/code-fix", response_model=CodeFixResponse
)
def get_code_fix(
    investigation_id: str, root: Annotated[Path | None, Depends(get_fix_root)]
) -> CodeFixResponse:
    fix = load_fix(str(_known_id(investigation_id)), root)
    if fix is None:
        raise HTTPException(404, "no code fix for this investigation")
    return fix
