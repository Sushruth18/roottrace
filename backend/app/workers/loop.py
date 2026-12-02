"""The job loop: claim, run, record the outcome, queue the next recurring run.

Claiming is its own short transaction (SELECT ... FOR UPDATE SKIP LOCKED, mark
running, commit), so no row lock is held while a handler works. All times come
from the database clock.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from types import FrameType
from typing import Any

from sqlalchemy import case, func, null, select, update
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Job
from app.db.session import SessionFactory
from app.workers.handlers import JobContext, Registry
from app.workers.jobs import recurring_key, schedule_recurring

logger = logging.getLogger(__name__)

MAX_ERROR_CHARS = 2000
STALE_ERROR = "lock expired: worker stopped, or the job exceeded the lock timeout"


@dataclass(frozen=True)
class ClaimedJob:
    id: int
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    worker_id: str
    dedupe_key: str | None


def claim_job(sessions: SessionFactory, worker_id: str) -> ClaimedJob | None:
    """Take the oldest due job, mark it running and commit. None if there is none."""
    with sessions.begin() as session:
        job = session.scalars(
            select(Job)
            .where(Job.status == "queued", Job.run_after <= func.now())
            .order_by(Job.run_after, Job.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).one_or_none()
        if job is None:
            return None
        job.status = "running"
        job.attempts += 1
        job.locked_at = func.now()
        job.locked_by = worker_id
        return ClaimedJob(
            id=job.id,
            kind=job.kind,
            payload=dict(job.payload),
            attempts=job.attempts,
            max_attempts=job.max_attempts,
            worker_id=worker_id,
            dedupe_key=job.dedupe_key,
        )


def _record(
    sessions: SessionFactory,
    job: ClaimedJob,
    then: Callable[[Session], None] | None = None,
    **values: Any,
) -> None:
    """Write a job's outcome, but only if this claim still holds the lock.

    `then` runs in the same transaction, after the outcome is written.
    """
    with sessions.begin() as session:
        result = session.execute(
            update(Job)
            .where(
                Job.id == job.id,
                Job.status == "running",
                Job.locked_by == job.worker_id,
                Job.attempts == job.attempts,
            )
            .values(**values)
        )
        if result.rowcount != 1:
            logger.warning(
                "job %s: lock was lost (recovered as stale?); outcome discarded", job.id
            )
        elif then is not None:
            then(session)


def backoff_seconds(attempts: int, base_s: float, max_s: float) -> float:
    """base, 2*base, 4*base, ... capped at max_s. `attempts` counts from 1."""
    return min(max_s, base_s * 2 ** (attempts - 1))


def run_job(
    sessions: SessionFactory,
    job: ClaimedJob,
    settings: Settings,
    registry: Registry,
) -> None:
    """Run one claimed job and record done, retry or failed."""

    def schedule_next(session: Session) -> None:
        # Only the chain itself repeats, not a one-off job of the same kind.
        every_s = registry.recurring.get(job.kind)
        if every_s is not None and job.dedupe_key == recurring_key(job.kind):
            schedule_recurring(
                session,
                job.kind,
                delay_s=every_s,
                max_attempts=settings.job_max_attempts,
            )

    function = registry.handlers.get(job.kind)
    if function is None:
        error = f"unknown job kind {job.kind!r}"
        logger.error("job %s failed: %s", job.id, error)
        _record(sessions, job, status="failed", error=error, finished_at=func.now())
        return

    try:
        function(JobContext(job.id, job.kind, job.payload, job.attempts, sessions))
    except Exception as exc:  # any handler error is a job failure
        error = f"{type(exc).__name__}: {exc}".replace("\x00", "")[:MAX_ERROR_CHARS]
        final = job.attempts >= job.max_attempts
        logger.error(
            "job %s (%s) attempt %s/%s failed%s",
            job.id,
            job.kind,
            job.attempts,
            job.max_attempts,
            "; giving up" if final else "; will retry",
            exc_info=exc,
        )
        if final:
            _record(
                sessions,
                job,
                then=schedule_next,
                status="failed",
                error=error,
                finished_at=func.now(),
            )
        else:
            delay = backoff_seconds(
                job.attempts, settings.job_backoff_base_s, settings.job_backoff_max_s
            )
            _record(
                sessions,
                job,
                status="queued",
                run_after=func.now() + timedelta(seconds=delay),
                locked_at=None,
                locked_by=None,
                error=error,
            )
        return

    _record(sessions, job, then=schedule_next, status="done", finished_at=func.now())


def recover_stale_jobs(sessions: SessionFactory, lock_timeout_s: float) -> int:
    """Re-queue running jobs whose lock is too old (their worker probably crashed).

    A job that has already used all its attempts is failed instead, so one that
    kills its worker every time cannot loop forever.
    """
    exhausted = Job.attempts >= Job.max_attempts
    with sessions.begin() as session:
        rows = session.execute(
            update(Job)
            .where(
                Job.status == "running",
                Job.locked_at < func.now() - timedelta(seconds=lock_timeout_s),
            )
            .values(
                status=case((exhausted, "failed"), else_="queued"),
                run_after=func.now(),
                finished_at=case((exhausted, func.now()), else_=null()),
                locked_at=None,
                locked_by=None,
                error=STALE_ERROR,
            )
            .returning(Job.id, Job.status)
        ).all()
    for job_id, status in rows:
        logger.warning("job %s: stale lock recovered, now %s", job_id, status)
    return len(rows)


def ensure_recurring(
    sessions: SessionFactory, registry: Registry, settings: Settings
) -> None:
    """Give every recurring kind a queued or running job.

    Starts the chain, and restarts it if it was broken (a crashed worker whose job
    then failed as stale, or a cancelled row). Does nothing otherwise.
    """
    for kind in registry.recurring:
        with sessions.begin() as session:
            schedule_recurring(session, kind, max_attempts=settings.job_max_attempts)


def worker_loop(
    sessions: SessionFactory,
    worker_id: str,
    stop: threading.Event,
    settings: Settings,
    registry: Registry,
) -> None:
    """Claim and run jobs until `stop` is set. The current job is always finished."""
    logger.info("%s ready", worker_id)
    while not stop.is_set():
        try:
            job = claim_job(sessions, worker_id)
            if job is None:
                stop.wait(settings.job_poll_interval_s)
                continue
            run_job(sessions, job, settings, registry)
        except Exception:
            # Usually the database being unreachable. A claimed job stays
            # "running" and is picked up again by stale recovery.
            logger.exception("job loop error; retrying")
            stop.wait(settings.job_poll_interval_s)
    logger.info("%s stopped", worker_id)


def run_worker(
    sessions: SessionFactory,
    settings: Settings,
    concurrency: int,
    registry: Registry,
) -> None:
    """Run `concurrency` worker threads until SIGINT or SIGTERM.

    Must be called from the main thread (signal handlers).
    """
    # The handler only records the signal: touching an Event or logging from a
    # signal handler can deadlock the thread it interrupted.
    received: list[int] = []

    def on_signal(signum: int, frame: FrameType | None) -> None:
        received.append(signum)

    previous = {
        sig: signal.signal(sig, on_signal) for sig in (signal.SIGINT, signal.SIGTERM)
    }
    stop = threading.Event()
    process_id = f"{socket.gethostname()}:{os.getpid()}"
    threads = [
        threading.Thread(
            target=worker_loop,
            args=(sessions, f"{process_id}:w{number}", stop, settings, registry),
            name=f"w{number}",
        )
        for number in range(1, concurrency + 1)
    ]
    logger.info(
        "worker started: pid=%s concurrency=%s kinds=%s recurring=%s",
        os.getpid(),
        concurrency,
        ",".join(sorted(registry.handlers)),
        ",".join(sorted(registry.recurring)) or "none",
    )
    for thread in threads:
        thread.start()

    recovery_every = min(settings.job_lock_timeout_s / 4, 30.0)
    next_recovery = 0.0
    try:
        while not received:
            if time.monotonic() >= next_recovery:
                next_recovery = time.monotonic() + recovery_every
                try:
                    recover_stale_jobs(sessions, settings.job_lock_timeout_s)
                    ensure_recurring(sessions, registry, settings)
                except Exception:
                    logger.exception("queue maintenance failed; will try again")
            time.sleep(0.2)
        logger.info(
            "received %s: finishing current jobs, then stopping",
            signal.Signals(received[0]).name,
        )
    finally:
        stop.set()
        for thread in threads:
            thread.join()
        for sig, old_handler in previous.items():
            signal.signal(sig, old_handler)
        logger.info("worker stopped cleanly")
