"""Job kinds and their handlers. `register_handlers()` at the bottom wires them up.

A handler receives a JobContext, opens its own short sessions and commits them
itself. Raising any exception means "failed": the loop retries with backoff.
Handlers may run more than once for the same job (see app/workers/__init__.py),
and must return within RT_JOB_LOCK_TIMEOUT_S.

Owners and dates are from the roadmap.
"""

from __future__ import annotations

import hmac
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update

from app.actions.configmap import (
    ConfigMapResolutionError,
    resolve_historical_configmap_change,
)
from app.actions.fencing import (
    Observation,
    ReasonGoneFenced,
    action_configmap_patch_fence,
    action_patch_fence,
    action_restart_fence,
    default_observe_action,
    is_fenced_error,
    is_observe_error,
)
from app.actions.hashing import compute_action_hash
from app.actions.reason import (
    REASON_GONE_CODE,
    find_reason_gone,
    reason_gone,
    record_refusal,
    service_changed,
    version_already_removed,
)
from app.ai.gemini_client import circuit_state
from app.config import Settings, get_settings
from app.core import audit, events
from app.db.models import Action, Job
from app.db.session import SessionFactory
from app.ingest.alert_poller import AlertPoller
from app.telemetry import TelemetrySource, get_telemetry_source
from app.workers.jobs import enqueue

logger = logging.getLogger(__name__)

MAX_SLEEP_S = 60.0


@dataclass(frozen=True)
class JobContext:
    job_id: int
    kind: str
    payload: dict[str, Any]
    attempt: int  # 1 on the first run
    sessions: SessionFactory
    worker_id: str = ""
    approval_token: str | None = field(default=None, repr=False, compare=False)
    lease_token: str | None = field(default=None, repr=False, compare=False)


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


# ------------------------------------------------------------------ health checks

_VALID_CIRCUIT_STATES = ("closed", "open", "half_open")


def _map_telemetry_health(raw: dict[str, str]) -> dict[str, str]:
    """Map TelemetrySource.health() keys/values to the /api/health schema."""
    key_map = {
        "prometheus": "prometheus",
        "loki": "loki",
        "jaeger": "jaeger",
        "k8s": "kubernetes",
    }
    mapped: dict[str, str] = {}
    for api_key, source_key in key_map.items():
        value = raw.get(source_key)
        if value == "available":
            mapped[api_key] = "ok"
        elif value == "unreachable":
            mapped[api_key] = "unreachable"
        else:
            mapped[api_key] = "unchecked"
    return mapped


def health_check_handler(
    settings: Settings,
    source_factory: Callable[[Settings], TelemetrySource] | None = None,
    circuit_state_fn: Callable[[], dict[str, Any]] | None = None,
) -> Handler:
    """The recurring "health_check" job (MS).

    Probes live telemetry stores (Prometheus, Loki, Jaeger, Kubernetes) when
    `telemetry_source == "live"` and always reads the worker's Gemini circuit
    breaker state, persisting the snapshot on the job's payload for /api/health.
    """

    def health_check(ctx: JobContext) -> None:
        if not settings.health_check_enabled:  # a job left from an earlier run
            return

        payload: dict[str, str] = {
            "prometheus": "unchecked",
            "loki": "unchecked",
            "jaeger": "unchecked",
            "k8s": "unchecked",
            "gemini_circuit": "unknown",
        }

        if settings.telemetry_source == "live":
            make_source = source_factory or get_telemetry_source
            src = make_source(settings)
            try:
                if getattr(src, "mode", None) == "live":
                    payload.update(_map_telemetry_health(dict(src.health())))
            finally:
                close = getattr(src, "close", None)
                if callable(close):
                    close()

        read_circuit = circuit_state_fn or circuit_state
        try:
            state = read_circuit().get("state")
        except Exception:  # noqa: BLE001
            state = None
        payload["gemini_circuit"] = (
            state if state in _VALID_CIRCUIT_STATES else "unknown"
        )

        with ctx.sessions.begin() as session:
            session.execute(
                update(Job).where(Job.id == ctx.job_id).values(payload=payload)
            )

    return health_check


# ------------------------------------------------------------------ actions


def _default_executor() -> Any:
    from executor.__main__ import build_executor

    return build_executor()


def dry_run_action_handler(
    settings: Settings,
    executor_factory: Callable[[], Any] | None = None,
) -> Handler:
    """Run SK's Executor.dry_run(action) for a queued ``dry_run_action`` job."""
    del settings

    def dry_run_action(ctx: JobContext) -> None:
        action_id = uuid.UUID(str(ctx.payload["action_id"]))
        history = None
        pre_gone = None
        with ctx.sessions() as session:
            action = session.get(Action, action_id)
            if action is None or action.status != "proposed":
                return
            is_configmap = action.action_id == "revert_configmap"
            if is_configmap:
                pre_gone = find_reason_gone(session, action)
                if pre_gone is None:
                    try:
                        history = resolve_historical_configmap_change(session, action)
                    except ConfigMapResolutionError:
                        return

        if is_configmap and pre_gone is not None:
            with ctx.sessions.begin() as write_session:
                locked = write_session.scalars(
                    select(Action)
                    .where(Action.id == action_id)
                    .with_for_update()
                ).one_or_none()
                if locked is None or locked.status != "proposed":
                    return
                locked.status = "blocked"
                locked.dry_run_diff = {
                    "refused": pre_gone.rule,
                    "reason": pre_gone.message,
                }
                locked.result = {
                    "outcome": "refused",
                    "code": REASON_GONE_CODE,
                    "reason": pre_gone.message,
                }
                record_refusal(
                    write_session,
                    locked,
                    pre_gone,
                    attempted="dry_run",
                    previous_status="proposed",
                )
                events.publish(
                    write_session,
                    locked.incident_id,
                    events.ACTION_UPDATED,
                    events.action_updated_payload(str(locked.id), locked.status),
                )
            return

        executor = (executor_factory or _default_executor)()
        preview = (
            executor.dry_run(action, history=history)
            if is_configmap
            else executor.dry_run(action)
        )

        with ctx.sessions.begin() as session:
            locked = session.scalars(
                select(Action).where(Action.id == action_id).with_for_update()
            ).one_or_none()
            if locked is None or locked.status != "proposed":
                return
            locked.dry_run_diff = preview.ui_diff()
            if is_configmap:
                gone = reason_gone(session, locked) if preview.ok else None
                if gone is not None:
                    locked.status = "blocked"
                    locked.dry_run_diff = {
                        "refused": gone.rule,
                        "reason": gone.message,
                    }
                    locked.result = {
                        "outcome": "refused",
                        "code": REASON_GONE_CODE,
                        "reason": gone.message,
                    }
                    record_refusal(
                        session,
                        locked,
                        gone,
                        attempted="dry_run",
                        previous_status="proposed",
                    )
                elif preview.ok:
                    locked.action_hash = preview.action_hash or compute_action_hash(
                        locked
                    )
                    locked.status = "dry_run_done"
            else:
                gone = (
                    version_already_removed(session, locked, preview.expected)
                    or service_changed(session, locked)
                    if preview.ok
                    else None
                )
                if gone is not None:
                    locked.dry_run_diff = {"refused": gone.rule, "reason": gone.message}
                    record_refusal(
                        session,
                        locked,
                        gone,
                        attempted="dry_run",
                        previous_status=locked.status,
                    )
                elif preview.ok:
                    locked.action_hash = preview.action_hash or compute_action_hash(
                        locked
                    )
                    locked.status = "dry_run_done"
            # On refusal, status remains "proposed" for rollback (or "blocked" when
            # reason_gone blocked revert_configmap) so approval is refused.
            events.publish(
                session,
                locked.incident_id,
                events.ACTION_UPDATED,
                events.action_updated_payload(str(locked.id), locked.status),
            )

    return dry_run_action


def _handle_fenced_execution(
    sessions: SessionFactory,
    action_id: uuid.UUID,
    lease_token: str,
    *,
    settings: Settings,
    exc: BaseException,
) -> None:
    """Resolve a Fenced exception strictly according to current ownership & patch_sent_at."""
    reason = str(exc).replace("\x00", "")[:500] or "execution fenced"
    with sessions.begin() as write_session:
        locked = write_session.scalars(
            select(Action).where(Action.id == action_id).with_for_update()
        ).one_or_none()
        if locked is None:
            return
        if (
            locked.status != "executing"
            or locked.lease_token is None
            or not hmac.compare_digest(locked.lease_token, lease_token)
        ):
            # Case B: ownership lost or status changed; preserve newer state & lease.
            logger.warning(
                "execute_action %s fenced after state/lease change (status=%s); preserving existing state",
                action_id,
                locked.status,
            )
            return

        locked.lease_token = None
        if locked.patch_sent_at is None and locked.restart_sent_at is None:
            # Case A: still our lease and no PATCH intent committed -> safe refusal.
            locked.status = "failed"
            locked.result = {
                "outcome": "refused",
                "code": (
                    REASON_GONE_CODE
                    if isinstance(exc, ReasonGoneFenced)
                    else "fenced_lock_contention"
                ),
                "reason": reason,
            }
        else:
            # Case C: patch_sent_at or restart_sent_at already set -> do not mark failed/refused; reconcile.
            locked.result = {
                "outcome": "indeterminate",
                "code": "fenced_after_patch",
                "reason": reason,
            }
            enqueue(
                write_session,
                "reconcile_action",
                {"action_id": str(locked.id)},
                dedupe_key=f"reconcile:{locked.id}",
                max_attempts=settings.job_max_attempts,
            )

        events.publish(
            write_session,
            locked.incident_id,
            events.ACTION_UPDATED,
            events.action_updated_payload(str(locked.id), locked.status),
        )


def execute_action_handler(
    settings: Settings,
    executor_factory: Callable[[], Any] | None = None,
) -> Handler:
    """Run SK's Executor.execute(action, token, fence=fence) with lease fencing."""

    def execute_action(ctx: JobContext) -> None:
        token = ctx.approval_token
        lease_token = ctx.lease_token
        action_id = uuid.UUID(str(ctx.payload["action_id"]))

        with ctx.sessions() as session:
            job = session.get(Job, ctx.job_id) if ctx.worker_id else None
            if ctx.worker_id and (
                job is None
                or job.status != "running"
                or job.locked_by != ctx.worker_id
                or job.attempts != ctx.attempt
            ):
                logger.warning(
                    "execute_action %s: job lock lost before execution", action_id
                )
                return
            action = session.get(Action, action_id)
            if action is None or action.status != "executing":
                return
            if (
                not isinstance(lease_token, str)
                or not lease_token
                or action.lease_token is None
                or not hmac.compare_digest(action.lease_token, lease_token)
            ):
                logger.warning(
                    "execute_action %s: lease_token invalid before execution", action_id
                )
                return

        if not isinstance(token, str) or not token.strip():
            with ctx.sessions.begin() as write_session:
                locked = write_session.scalars(
                    select(Action).where(Action.id == action_id).with_for_update()
                ).one_or_none()
                if (
                    locked is not None
                    and locked.status == "executing"
                    and locked.lease_token is not None
                    and hmac.compare_digest(locked.lease_token, lease_token)
                ):
                    locked.status = "failed"
                    locked.lease_token = None
                    locked.result = {
                        "outcome": "refused",
                        "code": "approval_token_missing",
                        "reason": "approval token unavailable for execution",
                    }
                    events.publish(
                        write_session,
                        locked.incident_id,
                        events.ACTION_UPDATED,
                        events.action_updated_payload(str(locked.id), locked.status),
                    )
            return

        is_configmap = action.action_id == "revert_configmap"
        job_kw = (
            {
                "job_id": ctx.job_id,
                "worker_id": ctx.worker_id,
                "attempt": ctx.attempt,
            }
            if ctx.worker_id and ctx.job_id > 0
            else {}
        )
        fence = (
            action_configmap_patch_fence(ctx.sessions, action_id, lease_token, **job_kw)
            if is_configmap
            else action_patch_fence(ctx.sessions, action_id, lease_token)
        )
        restart_fence = (
            action_restart_fence(ctx.sessions, action_id, lease_token, **job_kw)
            if is_configmap
            else None
        )
        executor = (executor_factory or _default_executor)()
        try:
            result = (
                executor.execute(action, token, fence=fence, restart_fence=restart_fence)
                if is_configmap
                else executor.execute(action, token, fence=fence)
            )
        except BaseException as exc:
            if is_fenced_error(exc):
                _handle_fenced_execution(
                    ctx.sessions,
                    action_id,
                    lease_token,
                    settings=settings,
                    exc=exc,
                )
                return
            if isinstance(exc, Exception):
                with ctx.sessions.begin() as write_session:
                    locked = write_session.scalars(
                        select(Action).where(Action.id == action_id).with_for_update()
                    ).one_or_none()
                    if (
                        locked is not None
                        and locked.status == "executing"
                        and locked.lease_token is not None
                        and hmac.compare_digest(locked.lease_token, lease_token)
                    ):
                        locked.lease_token = None
                        locked.result = {
                            "outcome": "indeterminate",
                            "code": "execution_error",
                            "reason": (
                                "Execution interrupted. Inspect the reconciliation result."
                                if is_configmap else f"{type(exc).__name__}: {exc}".replace("\x00", "")[:500]
                            ),
                        }
                        enqueue(
                            write_session,
                            "reconcile_action",
                            {"action_id": str(locked.id)},
                            dedupe_key=f"reconcile:{locked.id}",
                            max_attempts=settings.job_max_attempts,
                        )
                        events.publish(
                            write_session,
                            locked.incident_id,
                            events.ACTION_UPDATED,
                            events.action_updated_payload(
                                str(locked.id), locked.status
                            ),
                        )
            raise
        finally:
            token = None

        from executor.verify_job import enqueue_verification

        outcome = getattr(result, "outcome", None)
        result_dict = result.to_dict() if hasattr(result, "to_dict") else dict(result)

        with ctx.sessions.begin() as session:
            locked_job = (
                session.scalars(
                    select(Job).where(Job.id == ctx.job_id).with_for_update()
                ).one_or_none()
                if ctx.worker_id
                else None
            )
            locked_action = session.scalars(
                select(Action).where(Action.id == action_id).with_for_update()
            ).one_or_none()
            if locked_action is None:
                return
            lock_lost = bool(ctx.worker_id) and (
                locked_job is None
                or locked_job.status != "running"
                or locked_job.locked_by != ctx.worker_id
                or locked_job.attempts != ctx.attempt
            )
            lease_matches = (
                locked_action.status == "executing"
                and locked_action.lease_token is not None
                and hmac.compare_digest(locked_action.lease_token, lease_token)
            )
            if lock_lost or not lease_matches:
                # Preserve existing/reconciled worker_lost_lock or newer owner's state.
                logger.warning(
                    "execute_action %s lost lease or state changed (action_status=%s); preserving existing state",
                    action_id,
                    locked_action.status,
                )
                return

            locked_action.lease_token = None
            # The executor may refuse first, in its own words (the Deployment is not
            # what was approved). If the reason is gone, that is what to tell.
            gone = (
                find_reason_gone(session, locked_action)
                if outcome == "refused"
                and locked_action.patch_sent_at is None
                and locked_action.restart_sent_at is None
                else None
            )
            if gone is not None:
                result_dict = {
                    "outcome": "refused",
                    "code": REASON_GONE_CODE,
                    "reason": gone.message,
                }
            locked_action.result = result_dict
            if outcome == "succeeded":
                locked_action.status = "executed"
                locked_action.executed_at = datetime.now(UTC)
                enqueue_verification(session, locked_action.id)
            elif outcome == "indeterminate":
                locked_action.status = "executing"
                enqueue(
                    session,
                    "reconcile_action",
                    {"action_id": str(locked_action.id)},
                    dedupe_key=f"reconcile:{locked_action.id}",
                    max_attempts=settings.job_max_attempts,
                )
            elif outcome == "refused":
                locked_action.status = "failed"
            else:
                locked_action.status = "failed"
                locked_action.executed_at = datetime.now(UTC)

            events.publish(
                session,
                locked_action.incident_id,
                events.ACTION_UPDATED,
                events.action_updated_payload(
                    str(locked_action.id), locked_action.status
                ),
            )

    return execute_action


def _audit_reconciliation(session, action: Action) -> None:
    """The worker decision, distinct from the executor's read-only observation."""
    result = action.result or {}
    audit.record(
        session, actor="system", event="action.reconciled",
        entity="action", entity_id=str(action.id),
        payload={
            "action_id": action.action_id, "target": action.target,
            "new_status": action.status,
            **{key: result.get(key) for key in (
                "outcome", "code", "configmap_restored", "restart_confirmed", "needs_inspection"
            )},
        },
    )


def _reconcile_configmap_locked(
    session: Any,
    locked: Action,
    *,
    obs: Observation,
    prior_code: str | None,
    enqueue_verification: Callable[[Any, Any], Any],
) -> None:
    """Read-only reconciliation for two-step revert_configmap actions (cases A-L)."""
    patch_sent = locked.patch_sent_at is not None
    restart_sent = locked.restart_sent_at is not None
    observed_at = obs.observed_at
    cm_uid_ok = obs.configmap_uid_matches is True
    cm_restored = cm_uid_ok and (obs.configmap_values_match is True)
    cm_unchanged = cm_uid_ok and (obs.configmap_unchanged_prestate is True)
    restarted = bool(obs.deployment_restarted_by_action)
    current_restart = bool(obs.current)
    rollout_complete = bool(obs.rollout_complete)

    if not patch_sent and not restart_sent:
        if cm_unchanged and not restarted:
            locked.status = "failed"
            locked.lease_token = None
            locked.result = {
                "outcome": "failed",
                "needs_inspection": False,
                "code": prior_code or "reconcile_not_sent",
                "reconciled": True,
                "configmap_restored": False,
                "restart_confirmed": False,
                "observed_at": observed_at.isoformat(),
                "reason": "neither ConfigMap patch nor Deployment restart was sent",
            }
            return
        locked.status = "failed"
        locked.lease_token = None
        locked.result = {
            "outcome": "needs_inspection",
            "needs_inspection": True,
            "code": "reconcile_unexpected_cluster_state",
            "reconciled": True,
            "configmap_restored": cm_restored,
            "restart_confirmed": restarted,
            "configmap_rv": obs.configmap_rv,
            "observed_at": observed_at.isoformat(),
            "reason": "cluster state changed despite missing execution markers; manual inspection required",
        }
        return

    if patch_sent and not restart_sent:
        if cm_unchanged and not restarted:
            locked.status = "failed"
            locked.lease_token = None
            locked.result = {
                "outcome": "needs_inspection",
                "needs_inspection": True,
                "code": prior_code or "reconcile_patch_uncertain",
                "reconciled": True,
                "configmap_restored": False,
                "restart_confirmed": False,
                "configmap_rv": obs.configmap_rv,
                "observed_at": observed_at.isoformat(),
                "reason": "ConfigMap patch intent was recorded with uncertain outcome even though ConfigMap currently appears unchanged; manual inspection required",
            }
            return
        if cm_restored and not restarted:
            locked.status = "failed"
            locked.lease_token = None
            locked.result = {
                "outcome": "needs_inspection",
                "needs_inspection": True,
                "code": "reconcile_partial_configmap_only",
                "reconciled": True,
                "configmap_restored": True,
                "restart_confirmed": False,
                "configmap_rv": obs.configmap_rv,
                "observed_at": observed_at.isoformat(),
                "reason": "ConfigMap was restored but Deployment restart was not sent; manual inspection required",
            }
            return
        locked.status = "failed"
        locked.lease_token = None
        locked.result = {
            "outcome": "needs_inspection",
            "needs_inspection": True,
            "code": prior_code or "reconcile_needs_inspection",
            "reconciled": True,
            "configmap_restored": cm_restored,
            "restart_confirmed": restarted,
            "configmap_rv": obs.configmap_rv,
            "observed_at": observed_at.isoformat(),
            "reason": "cluster state is inconsistent with recorded ConfigMap patch intent; manual inspection required",
        }
        return

    if patch_sent and restart_sent and cm_restored and restarted and current_restart and rollout_complete:
        locked.status = "executed"
        locked.executed_at = observed_at
        locked.lease_token = None
        body: dict[str, Any] = {
            "outcome": "succeeded",
            "reconciled": True,
            "configmap_restored": True,
            "restart_confirmed": True,
            "applied": True,
            "current": True,
            "rollout_complete": True,
            "revision": obs.revision,
            "images": dict(obs.images),
            "restarted_at": obs.restarted_at,
            "configmap_rv": obs.configmap_rv,
            "observed_at": observed_at.isoformat(),
        }
        if prior_code == "worker_lost_lock":
            body["prior_code"] = "worker_lost_lock"
        locked.result = body
        enqueue_verification(session, locked.id)
        return

    locked.status = "failed"
    locked.lease_token = None
    locked.result = {
        "outcome": "needs_inspection",
        "needs_inspection": True,
        "code": prior_code or "reconcile_needs_inspection",
        "reconciled": True,
        "configmap_restored": cm_restored,
        "restart_confirmed": restarted,
        "applied": restarted,
        "current": current_restart,
        "rollout_complete": rollout_complete,
        "revision": obs.revision,
        "configmap_rv": obs.configmap_rv,
        "observed_at": observed_at.isoformat(),
        "reason": "cluster state does not cleanly confirm completed ConfigMap restoration and Deployment restart; manual inspection required",
    }


def reconcile_action_handler(
    settings: Settings,
    observer_fn: Callable[[Action], Observation] | None = None,
) -> Handler:
    """Inspect the cluster via SK's observe_action(action) and reconcile state."""

    def reconcile_action(ctx: JobContext) -> None:
        action_id = uuid.UUID(str(ctx.payload["action_id"]))
        with ctx.sessions() as session:
            action = session.get(Action, action_id)
            if action is None:
                return
            prior_status = action.status
            prior_result = (
                dict(action.result) if isinstance(action.result, dict) else None
            )
            prior_code = (prior_result or {}).get("code")
            prior_outcome = (prior_result or {}).get("outcome")
            prior_lease = action.lease_token
            eligible = prior_status == "executing" or (
                prior_status == "failed"
                and (
                    prior_code == "worker_lost_lock"
                    or prior_outcome in ("indeterminate", "unknown")
                )
            )
            if action.action_id == "revert_configmap" and (
                (prior_result or {}).get("reconciled") or
                (prior_status == "failed" and (prior_result or {}).get("needs_inspection"))
            ):
                return
            if not eligible or prior_lease is not None:
                return
            is_configmap = action.action_id == "revert_configmap"
            expected_to_images = dict(
                ((action.dry_run_diff or {}).get("expected") or {}).get("to_images")
                or {}
            )

        observe = observer_fn or default_observe_action
        try:
            obs = observe(action)
        except BaseException as exc:
            if not is_observe_error(exc):
                raise
            with ctx.sessions.begin() as session:
                locked = session.scalars(
                    select(Action).where(Action.id == action_id).with_for_update()
                ).one_or_none()
                if (
                    locked is not None
                    and locked.status == prior_status
                    and (not is_configmap or locked.result == prior_result)
                    and locked.lease_token is None
                ):
                    preserved = (
                        dict(locked.result) if isinstance(locked.result, dict) else {}
                    )
                    if prior_code == "worker_lost_lock":
                        preserved["code"] = "worker_lost_lock"
                        if prior_result and "reason" in prior_result:
                            preserved["reason"] = prior_result["reason"]
                    preserved["outcome"] = "unknown"
                    preserved["observe_error"] = str(exc).replace("\x00", "")[:500]
                    if ctx.attempt >= settings.job_max_attempts:
                        # No retry is left to move it out of "executing".
                        locked.status = "failed"
                        preserved["needs_inspection"] = True
                    locked.result = preserved
                    if is_configmap and locked.status == "failed" and preserved.get("needs_inspection"):
                        _audit_reconciliation(session, locked)
                    events.publish(
                        session,
                        locked.incident_id,
                        events.ACTION_UPDATED,
                        events.action_updated_payload(str(locked.id), locked.status),
                    )
            raise

        from executor.verify_job import enqueue_verification

        applied = bool(obs.applied)
        current = bool(obs.current)
        rollout_complete = bool(obs.rollout_complete)
        obs_images = dict(obs.images)
        images_match = bool(expected_to_images) and obs_images == expected_to_images
        observed_at = obs.observed_at

        with ctx.sessions.begin() as session:
            locked = session.scalars(
                select(Action).where(Action.id == action_id).with_for_update()
            ).one_or_none()
            if locked is None:
                return
            locked_code = (
                locked.result.get("code") if isinstance(locked.result, dict) else None
            )
            if (
                locked.status != prior_status
                or locked.lease_token is not None
                or (prior_status == "failed" and locked_code != prior_code)
                or (is_configmap and locked.result != prior_result)
            ):
                logger.warning(
                    "reconcile_action %s skipped due to concurrent state change (%s)",
                    action_id,
                    locked.status,
                )
                return

            if is_configmap:
                _reconcile_configmap_locked(
                    session,
                    locked,
                    obs=obs,
                    prior_code=prior_code,
                    enqueue_verification=enqueue_verification,
                )
                _audit_reconciliation(session, locked)
            elif applied and current and images_match and rollout_complete:
                locked.status = "executed"
                locked.executed_at = observed_at
                locked.lease_token = None
                body: dict[str, Any] = {
                    "outcome": "succeeded",
                    "reconciled": True,
                    "applied": True,
                    "current": True,
                    "rollout_complete": True,
                    "revision": obs.revision,
                    "images": obs_images,
                    "observed_at": observed_at.isoformat(),
                }
                if prior_code == "worker_lost_lock":
                    body["prior_code"] = "worker_lost_lock"
                locked.result = body
                enqueue_verification(session, locked.id)
            elif not applied:
                locked.status = "failed"
                locked.lease_token = None
                locked.result = {
                    "outcome": "failed",
                    "needs_inspection": True,
                    "code": prior_code or "reconcile_annotation_absent",
                    "reconciled": True,
                    "applied": False,
                    "revision": obs.revision,
                    "images": obs_images,
                    "observed_at": observed_at.isoformat(),
                    "reason": "action annotation is absent on the cluster; manual inspection required",
                }
            else:
                locked.status = "failed"
                locked.lease_token = None
                locked.result = {
                    "outcome": "needs_inspection",
                    "needs_inspection": True,
                    "code": prior_code or "reconcile_needs_inspection",
                    "reconciled": True,
                    "applied": True,
                    "current": current,
                    "rollout_complete": rollout_complete,
                    "revision": obs.revision,
                    "images": obs_images,
                    "expected_to_images": expected_to_images,
                    "observed_at": observed_at.isoformat(),
                    "reason": "cluster state does not cleanly confirm completed rollback; manual inspection required",
                }

            events.publish(
                session,
                locked.incident_id,
                events.ACTION_UPDATED,
                events.action_updated_payload(str(locked.id), locked.status),
            )

    return reconcile_action


def verify_action(ctx: JobContext) -> None:
    """One recovery check after an executed action (SK): executor/verify_job.py."""
    from executor.verify_job import run_verify_job

    run_verify_job(ctx.sessions, ctx.payload)


# ------------------------------------------------------------------ stubs


def investigate_handler(settings: Settings) -> Handler:
    """Investigate one incident via TG's investigator (when available)."""

    def investigate(ctx: JobContext) -> None:
        from app.investigations.runner import run_investigate_job

        run_investigate_job(
            ctx.sessions, ctx.payload, job_id=ctx.job_id, settings=settings
        )

    return investigate


def close_incidents(ctx: JobContext) -> None:
    """Resolve incidents whose alerts all ended >= 10 minutes ago (MS)."""
    from app.investigations.service import close_stale_incidents

    with ctx.sessions.begin() as session:
        close_stale_incidents(session)


def retry_degraded(ctx: JobContext) -> None:
    """Re-run a degraded investigation, once, 2 minutes after it finished.

    Who: TG. When: Dec 4-7. Enqueue it with run_after = now + 2 minutes. The
    dedupe key only prevents two at the same time: "once" must be checked here.
    """
    raise NotImplementedError("retry_degraded: TG, Dec 4-7")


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
    registry.add(
        "health_check",
        health_check_handler(settings),
        every_s=(
            settings.health_check_every_s if settings.health_check_enabled else None
        ),
    )
    registry.add("dry_run_action", dry_run_action_handler(settings))
    registry.add("execute_action", execute_action_handler(settings))
    registry.add("reconcile_action", reconcile_action_handler(settings))
    registry.add("investigate", investigate_handler(settings))
    registry.add("close_incidents", close_incidents, every_s=60.0)
    registry.add("retry_degraded", retry_degraded)
    registry.add("verify_action", verify_action)
    return registry
