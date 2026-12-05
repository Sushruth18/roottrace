"""GET /api/health.

The database is checked here. `prometheus` is what the worker's last alert poll saw
("ok" or "unreachable"), and "unchecked" without a recent live poll. "unchecked"
means exactly that, not "ok". The other checks: MS, Dec 7.
`gemini_circuit` needs the worker to publish its breaker state (the breaker lives
in the worker process, so the API cannot ask for it directly).
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import SQLAlchemyError

from app import __version__
from app.ai.gemini_client import circuit_state
from app.db.models import Job

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


class Health(BaseModel):
    db: Literal["ok", "error"]
    prometheus: str = "unchecked"
    loki: str = "unchecked"
    jaeger: str = "unchecked"
    k8s: str = "unchecked"
    gemini_circuit: str = "unknown"
    telemetry_source: str = "live"
    version: str


def _last_poll_saw_prometheus(engine: Engine, every_s: float) -> str:
    """What the newest finished poll_alerts job recorded, if it is recent."""
    recent = timedelta(seconds=max(3 * every_s, 60))
    query = (
        select(Job.payload["prometheus"].astext)
        .where(Job.kind == "poll_alerts", Job.finished_at > func.now() - recent)
        .order_by(Job.id.desc())
        .limit(1)
    )
    try:
        with engine.connect() as connection:
            seen = connection.scalar(query)
    except SQLAlchemyError as exc:  # e.g. not migrated yet
        logger.warning("health: poll status unreadable (%s)", type(exc).__name__)
        return "unchecked"
    return seen if seen in ("ok", "unreachable") else "unchecked"


def _gemini_circuit_status() -> str:
    try:
        state = circuit_state().get("state")
    except Exception:  # noqa: BLE001
        return "unknown"
    return state if state in ("closed", "open", "half_open") else "unknown"


@router.get("/health")
def health(request: Request) -> Health:
    """Always 200 while the API is up; look at the fields."""
    settings = request.app.state.settings
    breaker = _gemini_circuit_status()
    try:
        with request.app.state.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        logger.warning("health: database check failed (%s)", type(exc).__name__)
        return Health(
            db="error",
            gemini_circuit=breaker,
            telemetry_source=settings.telemetry_source,
            version=__version__,
        )
    every_s = settings.poll_alerts_every_s
    return Health(
        db="ok",
        prometheus=_last_poll_saw_prometheus(request.app.state.engine, every_s),
        gemini_circuit=breaker,
        telemetry_source=settings.telemetry_source,
        version=__version__,
    )
