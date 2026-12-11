"""GET /api/health.

The database is checked here. Telemetry backend reachability (`prometheus`, `loki`,
`jaeger`, `k8s`) and the worker's `gemini_circuit` state are read from the latest
recent finished `health_check` job in Postgres (with `poll_alerts` as a fallback for
`prometheus` when no recent `health_check` report exists). Stale or missing worker
reports fall back to `"unchecked"` for telemetry stores and `"unknown"` for
`gemini_circuit`; `"unchecked"` means unchecked, never `"ok"`.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import SQLAlchemyError

from app import __version__
from app.db.models import Job

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])

_TELEMETRY_VALUES = ("ok", "unreachable")
_CIRCUIT_VALUES = ("closed", "open", "half_open")


class Health(BaseModel):
    db: Literal["ok", "error"]
    prometheus: str = "unchecked"
    loki: str = "unchecked"
    jaeger: str = "unchecked"
    k8s: str = "unchecked"
    gemini_circuit: str = "unknown"
    telemetry_source: str = "live"
    version: str


def _recent_window(every_s: float) -> timedelta:
    return timedelta(seconds=max(3 * every_s, 60))


def _latest_health_check(engine: Engine, every_s: float) -> Mapping[str, Any] | None:
    """Payload of the newest recent finished health_check job, or None."""
    recent = _recent_window(every_s)
    query = (
        select(Job.payload)
        .where(
            Job.kind == "health_check",
            Job.status == "done",
            Job.finished_at > func.now() - recent,
        )
        .order_by(Job.finished_at.desc(), Job.id.desc())
        .limit(1)
    )
    try:
        with engine.connect() as connection:
            payload = connection.scalar(query)
    except SQLAlchemyError as exc:  # e.g. not migrated yet
        logger.warning("health: worker health unreadable (%s)", type(exc).__name__)
        return None
    return payload if isinstance(payload, Mapping) else None


def _last_poll_saw_prometheus(engine: Engine, every_s: float) -> str:
    """What the newest finished poll_alerts job recorded, if it is recent."""
    recent = _recent_window(every_s)
    query = (
        select(Job.payload["prometheus"].astext)
        .where(
            Job.kind == "poll_alerts",
            Job.status == "done",
            Job.finished_at > func.now() - recent,
        )
        .order_by(Job.finished_at.desc(), Job.id.desc())
        .limit(1)
    )
    try:
        with engine.connect() as connection:
            seen = connection.scalar(query)
    except SQLAlchemyError as exc:  # e.g. not migrated yet
        logger.warning("health: poll status unreadable (%s)", type(exc).__name__)
        return "unchecked"
    return seen if seen in _TELEMETRY_VALUES else "unchecked"


def _telemetry_value(report: Mapping[str, Any], key: str) -> str:
    value = report.get(key)
    return value if value in _TELEMETRY_VALUES else "unchecked"


def _circuit_value(report: Mapping[str, Any]) -> str:
    value = report.get("gemini_circuit")
    return value if value in _CIRCUIT_VALUES else "unknown"


@router.get("/health")
def health(request: Request) -> Health:
    """Always 200 while the API is up; look at the fields."""
    settings = request.app.state.settings
    engine = request.app.state.engine
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        logger.warning("health: database check failed (%s)", type(exc).__name__)
        return Health(
            db="error",
            prometheus="unchecked",
            loki="unchecked",
            jaeger="unchecked",
            k8s="unchecked",
            gemini_circuit="unknown",
            telemetry_source=settings.telemetry_source,
            version=__version__,
        )

    report = _latest_health_check(engine, settings.health_check_every_s)
    is_live = settings.telemetry_source == "live"
    if report:
        prometheus = _telemetry_value(report, "prometheus") if is_live else "unchecked"
        loki = _telemetry_value(report, "loki") if is_live else "unchecked"
        jaeger = _telemetry_value(report, "jaeger") if is_live else "unchecked"
        k8s = _telemetry_value(report, "k8s") if is_live else "unchecked"
        gemini_circuit = _circuit_value(report)
    else:
        prometheus = (
            _last_poll_saw_prometheus(engine, settings.poll_alerts_every_s)
            if is_live
            else "unchecked"
        )
        loki = "unchecked"
        jaeger = "unchecked"
        k8s = "unchecked"
        gemini_circuit = "unknown"

    return Health(
        db="ok",
        prometheus=prometheus,
        loki=loki,
        jaeger=jaeger,
        k8s=k8s,
        gemini_circuit=gemini_circuit,
        telemetry_source=settings.telemetry_source,
        version=__version__,
    )
