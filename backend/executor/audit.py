"""One audit record per executor call (dry_run, execute, observe), and two per verification (start, result). DbAuditSink appends it to RootTrace's
hash-chained audit_log through app.core.audit; LogAuditSink only logs it.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core import audit
from app.db.models import AuditLog
from app.db.session import SessionFactory

logger = logging.getLogger("executor.audit")

ACTOR = "executor"
ENTITY = "action"
EVENT_DRY_RUN = "action.dry_run"
EVENT_EXECUTED = "action.executed"
EVENT_BLOCKED = "action.blocked"  # every refusal
EVENT_VERIFICATION_STARTED = "action.verification_started"
EVENT_VERIFIED = "action.verified"
EVENT_VERIFICATION_FAILED = "action.verification_failed"  # not_verified or unknown
EVENT_OBSERVED = "action.observed"  # a read-only look for reconcile_action

OP_VERIFY_START = "verify_start"
OP_VERIFY = "verify"
OP_OBSERVE = "observe"


@dataclass(frozen=True)
class AuditRecord:
    at: datetime
    operation: str  # dry_run | execute | observe | verify_start | verify
    action_id: str
    type: str
    target: str  # namespace/Kind/name
    outcome: str
    code: str | None = None
    reason: str | None = None
    approver: str | None = None  # only from a token that passed every check
    action_hash: str | None = None
    actor: str = ACTOR
    configmap_restored: bool | None = None
    restart_confirmed: bool | None = None
    needs_inspection: bool | None = None

    @property
    def event(self) -> str:
        if self.operation == OP_OBSERVE:
            return EVENT_OBSERVED  # reads only: never "blocked" or "executed"
        if self.outcome == "refused":
            return EVENT_BLOCKED
        if self.operation == OP_VERIFY_START:
            return EVENT_VERIFICATION_STARTED
        if self.operation == OP_VERIFY:
            if self.outcome == "verified":
                return EVENT_VERIFIED
            return EVENT_VERIFICATION_FAILED
        return EVENT_DRY_RUN if self.operation == "dry_run" else EVENT_EXECUTED

    def payload(self) -> dict[str, str | bool | None]:
        """The audit_log payload; at, actor and entity_id have their own columns."""
        body = asdict(self)
        for key in ("at", "actor", "action_id"):
            del body[key]
        if self.type != "revert_configmap" or self.operation != "execute":
            for key in ("configmap_restored", "restart_confirmed", "needs_inspection"):
                del body[key]
        return body


class AuditSink(Protocol):
    def ready(self) -> bool:
        """Can a record be written now? Nothing is executed when it cannot."""
        ...

    def write(self, record: AuditRecord) -> None:
        """Store one record durably, or raise."""
        ...


class LogAuditSink:
    def ready(self) -> bool:
        return True

    def write(self, record: AuditRecord) -> None:
        body = asdict(record) | {"at": audit.utc_iso(record.at), "event": record.event}
        logger.info("audit %s", json.dumps(body, sort_keys=True))


class DbAuditSink:
    """Logs the record first, so it is not lost if the database write fails."""

    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions
        self._log = LogAuditSink()

    def ready(self) -> bool:
        try:
            with self._sessions() as session:
                session.execute(select(AuditLog.id).limit(1)).close()
        except (SQLAlchemyError, OSError) as exc:
            logger.error("audit log unreachable: %s", type(exc).__name__)
            return False
        return True

    def write(self, record: AuditRecord) -> None:
        self._log.write(record)
        with self._sessions() as session:
            audit.record(
                session,
                actor=record.actor,
                event=record.event,
                entity=ENTITY,
                entity_id=record.action_id,
                payload=record.payload(),
                at=record.at,
            )
            session.commit()
