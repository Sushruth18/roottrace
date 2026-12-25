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
from app.db.models import Action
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
