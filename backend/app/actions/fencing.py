"""Database-backed execution fencing and observation contract types for MS."""

from __future__ import annotations

import hmac
import importlib
import logging
import uuid
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from types import TracebackType
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session

from app.actions.reason import reason_gone
from app.db.models import Action, Job
from app.db.session import SessionFactory

logger = logging.getLogger(__name__)


class Fenced(RuntimeError):
    """Raised when the worker has lost its lease before issuing a Kubernetes PATCH."""


class ReasonGoneFenced(Fenced):
    """Raised when the action's reason went away before its PATCH: nothing was sent."""


class ObserveError(RuntimeError):
    """Raised when cluster observation fails and cluster state is unknown."""


@dataclass(frozen=True)
class Observation:
    """Cluster state snapshot returned by SK's observe_action(action)."""

    applied: bool
    current: bool
    revision: int | None
    images: dict[str, str]
    rollout_complete: bool
    observed_at: datetime
    configmap_uid_matches: bool | None = None
    configmap_rv: str | None = None
    configmap_values_match: bool | None = None
    configmap_unchanged_prestate: bool | None = None
    deployment_restarted_by_action: bool | None = None
    restarted_at: str | None = None


class ExecutorLike(Protocol):
    def dry_run(self, raw: Any) -> Any: ...

    def execute(
        self,
        raw: Any,
        token: str | None,
        *,
        fence: AbstractContextManager[None] | None = None,
    ) -> Any: ...


def _load_executor_symbol(mod_names: tuple[str, ...], name: str) -> Any:
    """Resolve an optional symbol from SK's executor package once merged."""
    for mod_name in mod_names:
        try:
            module = importlib.import_module(mod_name)
        except Exception as exc:  # noqa: BLE001
            logger.debug(
                "executor module %s unavailable (%s)", mod_name, type(exc).__name__
            )
            continue
        candidate = getattr(module, name, None)
        if candidate is not None:
            return candidate
    return None


def _resolve_executor_attr(name: str, default: type[Exception]) -> type[Exception]:
    """Use SK's exception class from backend/executor/ once present on SK's branch."""
    candidate = _load_executor_symbol(
        ("executor", "executor.models", "executor.service"), name
    )
    if isinstance(candidate, type) and issubclass(candidate, BaseException):
        return candidate
    return default


def resolve_fenced_cls() -> type[Exception]:
    return _resolve_executor_attr("Fenced", Fenced)


def resolve_observe_error_cls() -> type[Exception]:
    return _resolve_executor_attr("ObserveError", ObserveError)


def resolve_k8s_error_cls() -> type[Exception] | None:
    candidate = _load_executor_symbol(("executor.k8s",), "K8sError")
    if isinstance(candidate, type) and issubclass(candidate, BaseException):
        return candidate
    return None


def _is_definitive_non_mutating_k8s_error(exc: BaseException | None) -> bool:
    if exc is None:
        return False
    k8s_cls = resolve_k8s_error_cls()
    if k8s_cls is None or not isinstance(exc, k8s_cls):
        return False
    status = getattr(exc, "status", None)
    return (
        isinstance(status, int)
        and not isinstance(status, bool)
        and status in _DEFINITIVE_NON_MUTATING_STATUSES
    )


def is_fenced_error(exc: BaseException) -> bool:
    return isinstance(exc, (Fenced, resolve_fenced_cls())) or (
        type(exc).__name__ == "Fenced"
    )


def is_observe_error(exc: BaseException) -> bool:
    return isinstance(exc, (ObserveError, resolve_observe_error_cls())) or (
        type(exc).__name__ == "ObserveError"
    )


def _is_nowait_lock_error(exc: DBAPIError) -> bool:
    sqlstate = getattr(exc.orig, "sqlstate", None)
    if sqlstate == "55P03":  # lock_not_available
        return True
    msg = str(exc).lower()
    return "could not obtain lock" in msg or "locknotavailable" in msg


def default_observe_action(action: Action) -> Observation:
    """Call SK's executor.observe_action(action) once available on SK's branch."""
    fn = _load_executor_symbol(("executor", "executor.service"), "observe_action")
    if callable(fn):
        return fn(action)
    raise resolve_observe_error_cls()(
        "executor.observe_action is not yet available in this checkout"
    )


def _lock_action_nowait(session: Session, action_id: uuid.UUID) -> Action | None:
    return session.scalars(
        select(Action).where(Action.id == action_id).with_for_update(nowait=True)
    ).one_or_none()


class ActionExecutionFence(AbstractContextManager[None]):
    """Reusable database-backed fence around the Kubernetes PATCH step.

    Acquires ``SELECT ... FOR UPDATE NOWAIT``, validates ownership/status/lease,
    ``patch_sent_at IS NULL`` and that the action's reason still stands
    (``app.actions.reason``), keeps the row locks active while the caller
    sends the Kubernetes PATCH, sets ``patch_sent_at = now()`` and commits on
    clean return, and rolls back leaving ``patch_sent_at`` NULL on exception.
    Never held open during rollout waiting.
    """

    def __init__(
        self,
        sessions: SessionFactory,
        action_id: uuid.UUID,
        lease_token: str,
        *,
        fenced_cls: type[Exception] | None = None,
    ) -> None:
        self._sessions = sessions
        self._action_id = action_id
        self._lease_token = lease_token
        self._fenced_cls = fenced_cls or resolve_fenced_cls()
        self._session: Session | None = None
        self._action: Action | None = None

    def __enter__(self) -> None:
        if not isinstance(self._lease_token, str) or not self._lease_token:
            raise self._fenced_cls("missing execution lease_token")
        session = self._sessions()
        try:
            session.begin()
            try:
                action = _lock_action_nowait(session, self._action_id)
            except OperationalError as exc:
                if _is_nowait_lock_error(exc):
                    raise self._fenced_cls(
                        f"action {self._action_id} row lock unavailable (NOWAIT contention)"
                    ) from exc
                raise

            if action is None or action.id != self._action_id:
                raise self._fenced_cls(f"action {self._action_id} not found")
            if action.status != "executing":
                raise self._fenced_cls(
                    f"action {self._action_id} is {action.status!r}, expected 'executing'"
                )
            if action.lease_token is None or not hmac.compare_digest(
                action.lease_token, self._lease_token
            ):
                raise self._fenced_cls(
                    f"lease_token mismatch for action {self._action_id}"
                )
            if action.patch_sent_at is not None:
                raise self._fenced_cls(
                    f"action {self._action_id} already has patch_sent_at set"
                )
            # Last, and only for a PATCH not yet sent. Its locks are held until __exit__,
            # so a rejection waits for the PATCH instead of slipping in beside it.
            gone = reason_gone(session, action)
            if gone is not None:
                raise ReasonGoneFenced(gone.message)
            self._session = session
            self._action = action
        except BaseException:
            session.rollback()
            session.close()
            raise

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        session = self._session
        action = self._action
        self._session = None
        self._action = None
        if session is None:
            return
        try:
            if exc_type is None and action is not None:
                action.patch_sent_at = func.now()
                session.commit()
            else:
                session.rollback()
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()


def action_patch_fence(
    sessions: SessionFactory,
    action_id: uuid.UUID,
    lease_token: str,
    *,
    fenced_cls: type[Exception] | None = None,
) -> ActionExecutionFence:
    return ActionExecutionFence(
        sessions,
        action_id,
        lease_token,
        fenced_cls=fenced_cls,
    )


_DEFINITIVE_NON_MUTATING_STATUSES = frozenset({400, 401, 403, 404, 409, 422})


class DurableStepFence(AbstractContextManager[None]):
    """Crash-safe two-phase fence for a single external Kubernetes PATCH step.

    1) Intent TX: acquires ``FOR UPDATE NOWAIT``, checks lease, prior marker
       preconditions, and ``reason_gone()``, then commits ``<marker_field> = now()``
       BEFORE the Kubernetes PATCH is sent.
    2) Dispatch TX: reacquires ``FOR UPDATE NOWAIT``, revalidates ``lease_token`` and
       ``reason_gone()`` (clearing the marker only if ``reason_gone`` fires before
       sending), and holds the row lock across the single Kubernetes PATCH call.
    3) Exit: keeps the marker on 2xx, 5xx, timeout, connection drop, or crash;
       clears the marker ONLY on a definitive non-mutating 4xx K8sError when this
       worker still holds the lease.
    """

    def __init__(
        self,
        sessions: SessionFactory,
        action_id: uuid.UUID,
        lease_token: str,
        *,
        marker_field: str,
        require_prior_patch: bool = False,
        job_id: int | None = None,
        worker_id: str | None = None,
        attempt: int | None = None,
        fenced_cls: type[Exception] | None = None,
    ) -> None:
        if marker_field not in ("patch_sent_at", "restart_sent_at"):
            raise ValueError(f"unsupported marker_field {marker_field!r}")
        self._sessions = sessions
        self._action_id = action_id
        self._lease_token = lease_token
        self._marker_field = marker_field
        self._require_prior_patch = require_prior_patch
        self._job_id = job_id
        self._worker_id = worker_id
        self._attempt = attempt
        self._fenced_cls = fenced_cls or resolve_fenced_cls()
        self._dispatch_session: Session | None = None
        self._action: Action | None = None

    def _validate_job_lock_nowait(self, session: Session) -> None:
        if self._job_id is None or not self._worker_id:
            return
        try:
            job = session.scalars(
                select(Job).where(Job.id == self._job_id).with_for_update(nowait=True)
            ).one_or_none()
        except OperationalError as exc:
            if _is_nowait_lock_error(exc):
                raise self._fenced_cls(
                    f"job {self._job_id} row lock unavailable (NOWAIT contention)"
                ) from exc
            raise
        if (
            job is None
            or job.status != "running"
            or job.locked_by != self._worker_id
            or job.attempts != self._attempt
        ):
            raise self._fenced_cls(
                f"worker {self._worker_id!r} lost ownership of execute_action job {self._job_id}"
            )

    def _validate_base(self, action: Action | None) -> Action:
        if action is None or action.id != self._action_id:
            raise self._fenced_cls(f"action {self._action_id} not found")
        if action.status != "executing":
            raise self._fenced_cls(
                f"action {self._action_id} is {action.status!r}, expected 'executing'"
            )
        if action.lease_token is None or not hmac.compare_digest(
            action.lease_token, self._lease_token
        ):
            raise self._fenced_cls(
                f"lease_token mismatch for action {self._action_id}"
            )
        return action

    def __enter__(self) -> None:
        if not isinstance(self._lease_token, str) or not self._lease_token:
            raise self._fenced_cls("missing execution lease_token")

        # Phase 1: Durable intent reservation & commit BEFORE external K8s PATCH.
        intent_session = self._sessions()
        try:
            intent_session.begin()
            self._validate_job_lock_nowait(intent_session)
            try:
                action = _lock_action_nowait(intent_session, self._action_id)
            except OperationalError as exc:
                if _is_nowait_lock_error(exc):
                    raise self._fenced_cls(
                        f"action {self._action_id} row lock unavailable (NOWAIT contention)"
                    ) from exc
                raise

            action = self._validate_base(action)
            if self._require_prior_patch and action.patch_sent_at is None:
                raise self._fenced_cls(
                    f"action {self._action_id} cannot restart before patch_sent_at is set"
                )
            if getattr(action, self._marker_field) is not None:
                raise self._fenced_cls(
                    f"action {self._action_id} already has {self._marker_field} set"
                )
            gone = reason_gone(intent_session, action)
            if gone is not None:
                raise ReasonGoneFenced(gone.message)

            setattr(action, self._marker_field, func.now())
            intent_session.commit()
        except BaseException:
            intent_session.rollback()
            raise
        finally:
            intent_session.close()

        # Phase 2: Short dispatch transaction revalidating job & lease & reason_gone.
        dispatch_session = self._sessions()
        try:
            dispatch_session.begin()
            self._validate_job_lock_nowait(dispatch_session)
            try:
                locked = _lock_action_nowait(dispatch_session, self._action_id)
            except OperationalError as exc:
                if _is_nowait_lock_error(exc):
                    raise self._fenced_cls(
                        f"action {self._action_id} dispatch lock unavailable (NOWAIT contention)"
                    ) from exc
                raise

            locked = self._validate_base(locked)
            if getattr(locked, self._marker_field) is None:
                raise self._fenced_cls(
                    f"action {self._action_id} lost {self._marker_field} before dispatch"
                )
            gone = reason_gone(dispatch_session, locked)
            if gone is not None:
                # No external PATCH has been sent yet; clear our unattempted marker cleanly.
                setattr(locked, self._marker_field, None)
                dispatch_session.commit()
                raise ReasonGoneFenced(gone.message)

            self._dispatch_session = dispatch_session
            self._action = locked
        except BaseException:
            dispatch_session.rollback()
            dispatch_session.close()
            raise

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        session = self._dispatch_session
        action = self._action
        self._dispatch_session = None
        self._action = None
        if session is None:
            return
        try:
            if exc_type is None:
                session.commit()
            elif (
                _is_definitive_non_mutating_k8s_error(exc_val)
                and action is not None
                and action.lease_token is not None
                and hmac.compare_digest(action.lease_token, self._lease_token)
            ):
                setattr(action, self._marker_field, None)
                session.commit()
            else:
                # Uncertain error / non-K8s error / 5xx / timeout / crash: keep committed intent marker.
                session.rollback()
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()


def action_configmap_patch_fence(
    sessions: SessionFactory,
    action_id: uuid.UUID,
    lease_token: str,
    *,
    job_id: int | None = None,
    worker_id: str | None = None,
    attempt: int | None = None,
    fenced_cls: type[Exception] | None = None,
) -> DurableStepFence:
    return DurableStepFence(
        sessions,
        action_id,
        lease_token,
        marker_field="patch_sent_at",
        require_prior_patch=False,
        job_id=job_id,
        worker_id=worker_id,
        attempt=attempt,
        fenced_cls=fenced_cls,
    )


def action_restart_fence(
    sessions: SessionFactory,
    action_id: uuid.UUID,
    lease_token: str,
    *,
    job_id: int | None = None,
    worker_id: str | None = None,
    attempt: int | None = None,
    fenced_cls: type[Exception] | None = None,
) -> DurableStepFence:
    return DurableStepFence(
        sessions,
        action_id,
        lease_token,
        marker_field="restart_sent_at",
        require_prior_patch=True,
        job_id=job_id,
        worker_id=worker_id,
        attempt=attempt,
        fenced_cls=fenced_cls,
    )
