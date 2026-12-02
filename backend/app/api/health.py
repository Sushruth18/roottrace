"""GET /api/health.

Only the database is checked for now. "unchecked" means exactly that, not "ok".
The other checks: MS, Dec 7.
`gemini_circuit` needs the worker to publish its breaker state (the breaker lives
in the worker process, so the API cannot ask for it directly).
"""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import __version__

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


class Health(BaseModel):
    db: Literal["ok", "error"]
    prometheus: str = "unchecked"
    loki: str = "unchecked"
    jaeger: str = "unchecked"
    k8s: str = "unchecked"
    gemini_circuit: str = "unchecked"
    version: str


@router.get("/health")
def health(request: Request) -> Health:
    """Always 200 while the API is up; look at the fields."""
    try:
        with request.app.state.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        logger.warning("health: database check failed (%s)", type(exc).__name__)
        return Health(db="error", version=__version__)
    return Health(db="ok", version=__version__)
