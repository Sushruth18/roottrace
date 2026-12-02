"""Adding jobs to the queue, including the next run of a recurring one."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.domain import ACTIVE_JOB_STATUSES
from app.db.models import Job

# Must match the predicate of the uq_jobs_active_dedupe_key index.
_ACTIVE_PREDICATE = text("status IN ('queued', 'running')")


def enqueue(
    session: Session,
    kind: str,
    payload: dict[str, Any] | None = None,
    run_after: datetime | ColumnElement[datetime] | None = None,
    dedupe_key: str | None = None,
    *,
    max_attempts: int | None = None,
) -> Job:
    """Insert a queued job, or return the active job that has the same dedupe_key.

    Does NOT commit: the job becomes visible to workers when the caller commits,
    together with whatever else the caller wrote.

    Example: `enqueue(s, "investigate", {...}, dedupe_key=f"investigate:{incident_id}")`
    allows one queued or running investigation per incident.
    """
    values: dict[str, Any] = {
        "kind": kind,
        "payload": payload or {},
        "dedupe_key": dedupe_key,
        "max_attempts": max_attempts or get_settings().job_max_attempts,
    }
    if run_after is not None:
        values["run_after"] = run_after

    statement = (
        insert(Job)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[Job.dedupe_key], index_where=_ACTIVE_PREDICATE
        )
        .returning(Job)
    )
    # Retried because the conflicting job may finish between the two statements.
    for _ in range(3):
        job = session.scalars(statement).one_or_none()
        if job is not None:
            return job
        existing = session.scalars(
            select(Job)
            .where(Job.dedupe_key == dedupe_key, Job.status.in_(ACTIVE_JOB_STATUSES))
            .execution_options(populate_existing=True)
        ).one_or_none()
        if existing is not None:
            return existing
    raise RuntimeError(f"could not enqueue job of kind {kind!r}")


def recurring_key(kind: str) -> str:
    return f"recurring:{kind}"


def schedule_recurring(
    session: Session,
    kind: str,
    *,
    delay_s: float = 0.0,
    max_attempts: int | None = None,
) -> Job:
    """Queue the next run of a recurring job, due `delay_s` from now.

    Returns the existing job instead if one is already queued or running. Does not
    commit. The worker calls this; see `Registry.add(..., every_s=...)`.
    """
    return enqueue(
        session,
        kind,
        run_after=func.now() + timedelta(seconds=delay_s),
        dedupe_key=recurring_key(kind),
        max_attempts=max_attempts,
    )
