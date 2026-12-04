"""Job kinds and their handlers. `register_handlers()` at the bottom wires them up.

A handler receives a JobContext, opens its own short sessions and commits them
itself. Raising any exception means "failed": the loop retries with backoff.
Handlers may run more than once for the same job (see app/workers/__init__.py),
and must return within RT_JOB_LOCK_TIMEOUT_S.

Owners and dates are from the roadmap.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import update

from app.config import Settings, get_settings
from app.db.models import Job
from app.db.session import SessionFactory
from app.ingest.alert_poller import AlertPoller

MAX_SLEEP_S = 60.0


@dataclass(frozen=True)
class JobContext:
    job_id: int
    kind: str
    payload: dict[str, Any]
    attempt: int  # 1 on the first run
    sessions: SessionFactory


Handler = Callable[[JobContext], None]


@dataclass
class Registry:
    """The job kinds a worker knows, and which of them repeat."""

    handlers: dict[str, Handler] = field(default_factory=dict)
    recurring: dict[str, float] = field(default_factory=dict)  # kind -> seconds

    def add(self, kind: str, handler: Handler, *, every_s: float | None = None) -> None:
        """Register `handler` for `kind`.

        With `every_s` the worker keeps one job of this kind going: the next one
        is queued `every_s` seconds after the previous one finishes (done or
        failed), under the dedupe key "recurring:<kind>". Its payload is empty.
        """
        if kind in self.handlers:
            raise ValueError(f"duplicate handler for job kind {kind!r}")
        if every_s is not None and every_s <= 0:
            raise ValueError("every_s must be positive")
        self.handlers[kind] = handler
        if every_s is not None:
            self.recurring[kind] = every_s


# ------------------------------------------------------------------ testing only


def testing_only_noop(ctx: JobContext) -> None:
    """TESTING ONLY. Does nothing."""


def testing_only_sleep(ctx: JobContext) -> None:
    """TESTING ONLY. Sleeps payload["seconds"] (default 1, capped at 60)."""
    seconds = float(ctx.payload.get("seconds", 1.0))
    time.sleep(min(max(seconds, 0.0), MAX_SLEEP_S))


# ------------------------------------------------------------------ alert polling


def poll_alerts_handler(poller: AlertPoller) -> Handler:
    """The recurring "poll_alerts" job (MS). See app/ingest/alert_poller.py.

    An unreachable Prometheus is not a failure: the job ends "done". A live poll
    leaves {"prometheus": "ok" | "unreachable"} in its own job's payload, which is
    how GET /api/health, in another process, learns about it.
    """

    def poll_alerts(ctx: JobContext) -> None:
        if not poller.settings.poll_alerts_enabled:  # a job left from an earlier run
            return
        result = poller.poll(ctx.sessions)
        if result is None or poller.source.mode != "live":
            return
        status = "ok" if result.unavailable is None else "unreachable"
        with ctx.sessions.begin() as session:
            session.execute(
                update(Job)
                .where(Job.id == ctx.job_id)
                .values(payload={"prometheus": status})
            )

    return poll_alerts


# ------------------------------------------------------------------ stubs


def watch_changes(ctx: JobContext) -> None:
    """Watch Kubernetes and write change_events (rollout, configmap, scale, restart).

    Who: SK (backend/app/ingest/change_watcher.py). When: Dec 4.

    The roadmap calls this long-running, but a handler must not run forever here:
    it would be re-run as stale after RT_JOB_LOCK_TIMEOUT_S (two watchers), keep
    a worker thread busy and block shutdown. Either watch for a bounded time
    (below the lock timeout), return, and register it with a small `every_s`; or
    run the watcher outside the job queue.
    """
    raise NotImplementedError("watch_changes: SK, Dec 4")


def investigate(ctx: JobContext) -> None:
    """Investigate one incident: collect, score, pack, Gemini, verify.

    Who: TG (backend/app/ai, backend/app/rca). When: Dec 4; MS wires the
    incidents/investigations API and SSE the same day.
    Enqueue with dedupe_key="investigate:<incident_id>": at most one running
    investigation per incident. Move investigations.status through collecting,
    scoring, gemini, verifying, then done, degraded or failed, and publish
    investigation.step. Telemetry is read only through SK's TelemetrySource.
    """
    raise NotImplementedError("investigate: TG, Dec 4")


def retry_degraded(ctx: JobContext) -> None:
    """Re-run a degraded investigation, once, 2 minutes after it finished.

    Who: TG. When: Dec 4-7. Enqueue it with run_after = now + 2 minutes. The
    dedupe key only prevents two at the same time: "once" must be checked here.
    """
    raise NotImplementedError("retry_degraded: TG, Dec 4-7")


def verify_action(ctx: JobContext) -> None:
    """After an action ran: check every 30 s, for up to 5 minutes, for recovery.

    Who: SK. When: Dec 8. Reads only; writing to Kubernetes stays in
    backend/executor/. This is not an `every_s` job (it ends): each check enqueues
    the next with run_after = now + 30 s and a new dedupe key, for example
    "verify:<action id>:<check number>". Event: action.verified.
    """
    raise NotImplementedError("verify_action: SK, Dec 8")


# ------------------------------------------------------------------ wiring


def register_handlers(settings: Settings | None = None) -> Registry:
    """THE PLACE to wire up job kinds. `python -m app.workers` calls it once.

    Replace a stub by importing the real handler here (or by filling it in above).
    A recurring kind gets its first job when the worker starts, under the dedupe key
    "recurring:<kind>", so only one is ever queued or running.
    """
    settings = settings or get_settings()
    registry = Registry()
    registry.add("noop", testing_only_noop)
    registry.add("sleep", testing_only_sleep)
    registry.add(
        "poll_alerts",
        poll_alerts_handler(AlertPoller(settings)),
        every_s=settings.poll_alerts_every_s if settings.poll_alerts_enabled else None,
    )
    registry.add("watch_changes", watch_changes)
    registry.add("investigate", investigate)
    registry.add("retry_degraded", retry_degraded)
    registry.add("verify_action", verify_action)
    return registry
