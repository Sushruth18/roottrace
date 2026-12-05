"""Job runner for the ``investigate`` job kind.

Adapts TG's ``app.ai.investigator`` module (when present) to the lifecycle
service (``report_step``), TelemetrySource seam, and job lock heartbeat.
"""

from __future__ import annotations

import importlib
import inspect
import logging
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import func, update

from app.config import Settings, get_settings
from app.db.models import Investigation, Job
from app.db.session import SessionFactory
from app.investigations.service import (
    TERMINAL_INVESTIGATION_STATUSES,
    InvalidTransitionError,
    report_step,
    start_investigation,
)
from app.telemetry import get_telemetry_source

logger = logging.getLogger(__name__)

_ENTRY_POINTS = ("investigate", "run_investigation", "run")


def _touch_job_lock(sessions: SessionFactory, job_id: int) -> None:
    if job_id <= 0:
        return
    with sessions.begin() as session:
        session.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == "running")
            .values(locked_at=func.now())
        )


def _load_investigator() -> Callable[..., Any] | None:
    try:
        module = importlib.import_module("app.ai.investigator")
    except ModuleNotFoundError as exc:
        if exc.name in ("app.ai.investigator", "app.ai"):
            return None
        raise
    for name in _ENTRY_POINTS:
        fn = getattr(module, name, None)
        if callable(fn):
            return fn
    return None


def _fail_safely(
    sessions: SessionFactory,
    investigation_id: uuid.UUID,
    reason: str,
    job_id: int = 0,
) -> None:
    with sessions.begin() as session:
        inv = session.get(Investigation, investigation_id)
        if inv is None or inv.status in TERMINAL_INVESTIGATION_STATUSES:
            return
        try:
            report_step(session, investigation_id, "failed", {"reason": reason})
        except InvalidTransitionError:
            logger.warning(
                "investigation %s could not transition to failed from %s",
                investigation_id,
                inv.status,
            )
    _touch_job_lock(sessions, job_id)


def _resolve_investigation(
    sessions: SessionFactory, payload: dict[str, Any], settings: Settings
) -> tuple[uuid.UUID, str] | None:
    raw_inv_id = payload.get("investigation_id")
    raw_inc_id = payload.get("incident_id")
    with sessions.begin() as session:
        if raw_inv_id is not None:
            try:
                inv_uuid = uuid.UUID(str(raw_inv_id))
            except ValueError:
                logger.error("invalid investigation_id in job payload: %r", raw_inv_id)
                return None
            inv = session.get(Investigation, inv_uuid)
            if inv is None:
                logger.error("investigation %s not found for job", inv_uuid)
                return None
            return inv.id, inv.incident_id

        if isinstance(raw_inc_id, str) and raw_inc_id:
            inv, _ = start_investigation(
                session, raw_inc_id, trigger="auto", settings=settings
            )
            return inv.id, inv.incident_id

        logger.error("investigate job payload missing investigation_id and incident_id")
        return None


def _call_investigator(
    fn: Callable[..., Any],
    *,
    sessions: SessionFactory,
    investigation_id: uuid.UUID,
    incident_id: str,
    source: Any,
    step_callback: Callable[[str, dict[str, Any] | None], Investigation],
    settings: Settings,
) -> None:
    sig = inspect.signature(fn)
    params = sig.parameters
    accepts_kwargs = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
    )
    available: dict[str, Any] = {
        "sessions": sessions,
        "session_factory": sessions,
        "investigation_id": str(investigation_id),
        "incident_id": incident_id,
        "source": source,
        "telemetry_source": source,
        "report_step": step_callback,
        "on_step": step_callback,
        "settings": settings,
    }
    if accepts_kwargs:
        kwargs = available
    else:
        kwargs = {name: value for name, value in available.items() if name in params}

    if "session" in params and "session" not in kwargs:
        with sessions.begin() as session:
            kwargs["session"] = session
            fn(**kwargs)
        return
    fn(**kwargs)


def run_investigate_job(
    sessions: SessionFactory,
    payload: dict[str, Any],
    *,
    job_id: int = 0,
    settings: Settings | None = None,
) -> None:
    """Execute one ``investigate`` job without raising on investigator errors."""
    settings = settings or get_settings()
    resolved = _resolve_investigation(sessions, payload, settings)
    if resolved is None:
        return
    investigation_id, incident_id = resolved

    with sessions() as session:
        current = session.get(Investigation, investigation_id)
        if current is None or current.status in TERMINAL_INVESTIGATION_STATUSES:
            return

    try:
        entry = _load_investigator()
    except Exception as exc:
        logger.exception(
            "failed importing app.ai.investigator for %s", investigation_id
        )
        _fail_safely(
            sessions,
            investigation_id,
            f"{type(exc).__name__}: {str(exc)[:200]}",
            job_id=job_id,
        )
        return

    if entry is None:
        _fail_safely(
            sessions,
            investigation_id,
            "investigator not available",
            job_id=job_id,
        )
        return

    def step_callback(step: str, detail: dict[str, Any] | None = None) -> Investigation:
        with sessions.begin() as session:
            inv = report_step(session, investigation_id, step, detail)
            if job_id > 0:
                session.execute(
                    update(Job)
                    .where(Job.id == job_id, Job.status == "running")
                    .values(locked_at=func.now())
                )
            return inv

    try:
        source = get_telemetry_source(settings)
        _call_investigator(
            entry,
            sessions=sessions,
            investigation_id=investigation_id,
            incident_id=incident_id,
            source=source,
            step_callback=step_callback,
            settings=settings,
        )
    except Exception as exc:
        logger.exception(
            "investigator failed for investigation %s (incident %s)",
            investigation_id,
            incident_id,
        )
        detail = f"{type(exc).__name__}: {str(exc).splitlines()[0][:200]}"
        _fail_safely(sessions, investigation_id, detail, job_id=job_id)
        return

    with sessions() as session:
        final_inv = session.get(Investigation, investigation_id)
        if final_inv is None or final_inv.status in TERMINAL_INVESTIGATION_STATUSES:
            return
    _fail_safely(
        sessions,
        investigation_id,
        "investigator returned without a final step",
        job_id=job_id,
    )
