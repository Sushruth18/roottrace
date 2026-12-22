"""Audit log (read only).

GET  /api/audit?entity=&actor=&q=&since=&limit=&before_id=
    Newest first (id descending); page backwards with before_id = the last id seen.
GET  /api/audit/verify
    Walk the hash chain and report the first broken entry.
Builds: MS, Dec 7, with the hash-chained audit log.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import GENESIS_PREV_HASH, compute_hash
from app.db.models import AuditLog
from app.db.session import get_session

router = APIRouter(tags=["audit"])

SessionDep = Annotated[Session, Depends(get_session)]

DEFAULT_LIMIT = 100
MAX_LIMIT = 500
VERIFY_BATCH = 500


class AuditEntryOut(BaseModel):
    """One audit_log row; the fields of AuditLogEntry in frontend/src/types/api.ts."""

    id: int
    at: datetime
    actor: str
    event: str
    entity: str
    entity_id: str
    payload: dict[str, Any]
    prev_hash: str | None
    hash: str
    actor_user_id: uuid.UUID | None


@router.get("/audit")
def list_audit(
    session: SessionDep,
    entity: str | None = None,
    actor: str | None = None,
    q: str | None = None,
    since: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    before_id: Annotated[int | None, Query(ge=1)] = None,
) -> list[AuditEntryOut]:
    query = select(AuditLog)
    if entity is not None:
        query = query.where(AuditLog.entity == entity)
    if actor is not None:
        query = query.where(AuditLog.actor == actor)
    if since is not None:
        if since.tzinfo is None:  # no offset given: UTC, as every stored `at` is
            since = since.replace(tzinfo=UTC)
        query = query.where(AuditLog.at >= since)
    if q:
        # Case-insensitive "contains", bound as a parameter. autoescape=True turns
        # %, _ and the escape character (/) in q into literals.
        query = query.where(
            or_(
                AuditLog.event.icontains(q, autoescape=True),
                AuditLog.entity_id.icontains(q, autoescape=True),
                cast(AuditLog.payload, Text).icontains(q, autoescape=True),
            )
        )
    if before_id is not None:
        query = query.where(AuditLog.id < before_id)
    query = query.order_by(AuditLog.id.desc()).limit(limit)
    return [
        AuditEntryOut.model_validate(row, from_attributes=True)
        for row in session.scalars(query)
    ]


class AuditVerifyOut(BaseModel):
    """What AuditVerifyResult in frontend/src/types/api.ts reads."""

    valid: bool
    checked_entries: int  # entries examined, the broken one included
    broken_at_id: int | None


def _is_intact(row: AuditLog, expected_prev_hash: str) -> bool:
    """The link to the previous row holds and the stored hash matches the row's content."""
    if row.prev_hash != expected_prev_hash:
        return False
    recomputed = compute_hash(
        row.prev_hash,
        at=row.at,
        actor=row.actor,
        event=row.event,
        entity=row.entity,
        entity_id=row.entity_id,
        payload=row.payload,
    )
    return row.hash == recomputed


@router.get("/audit/verify")
def verify_audit(session: SessionDep) -> AuditVerifyOut:
    """Walk the chain in id order and stop at the first row that does not check out.

    Read only: a read-only transaction, no advisory lock (writers are not blocked),
    no writes. The last id is fixed before the walk, so rows appended meanwhile are
    left for the next walk instead of being counted or mistaken for a break.
    """
    session.connection(execution_options={"postgresql_readonly": True})
    last_id = session.scalar(select(func.max(AuditLog.id)))
    if last_id is None:
        return AuditVerifyOut(valid=True, checked_entries=0, broken_at_id=None)

    checked = 0
    after_id = 0
    expected_prev_hash = GENESIS_PREV_HASH
    while True:
        batch = session.scalars(
            select(AuditLog)
            .where(AuditLog.id > after_id, AuditLog.id <= last_id)
            .order_by(AuditLog.id)
            .limit(VERIFY_BATCH)
        ).all()
        if not batch:
            return AuditVerifyOut(
                valid=True, checked_entries=checked, broken_at_id=None
            )
        for row in batch:
            checked += 1
            if not _is_intact(row, expected_prev_hash):
                return AuditVerifyOut(
                    valid=False, checked_entries=checked, broken_at_id=row.id
                )
            expected_prev_hash = row.hash
        after_id = batch[-1].id
        session.expunge_all()  # keep memory flat on a long log
