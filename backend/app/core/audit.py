"""Append-only hash-chained audit log writer."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core import domain
from app.db.models import AuditLog

GENESIS_PREV_HASH = "0" * 64
_AUDIT_LOCK_KEY = 0x52545F4155444954  # "RT_AUDIT": serialize hash-chain appends


def utc_iso(at: datetime) -> str:
    return at.astimezone(UTC).isoformat().replace("+00:00", "Z")


def canonical_audit_body(
    *,
    at: datetime,
    actor: str,
    event: str,
    entity: str,
    entity_id: str,
    payload: dict[str, Any],
) -> str:
    body = {
        "at": utc_iso(at),
        "actor": actor,
        "event": event,
        "entity": entity,
        "entity_id": entity_id,
        "payload": payload,
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":"))


def compute_hash(
    prev_hash: str,
    *,
    at: datetime,
    actor: str,
    event: str,
    entity: str,
    entity_id: str,
    payload: dict[str, Any],
) -> str:
    canonical = canonical_audit_body(
        at=at,
        actor=actor,
        event=event,
        entity=entity,
        entity_id=entity_id,
        payload=payload,
    )
    return hashlib.sha256((prev_hash + canonical).encode("utf-8")).hexdigest()


def record(
    session: Session,
    *,
    actor: str,
    event: str,
    entity: str,
    entity_id: str,
    payload: dict[str, Any],
    actor_user_id: uuid.UUID | None = None,
    at: datetime | None = None,
) -> AuditLog:
    """Append one hash-chained audit_log row in the caller's transaction.

    Acquires a transaction-wide advisory lock so concurrent writers cannot fork
    the chain. Does NOT commit.
    """
    if actor not in domain.AUDIT_ACTORS:
        raise ValueError(f"invalid audit actor {actor!r}")

    session.execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": _AUDIT_LOCK_KEY}
    ).close()

    last_hash = session.scalar(
        select(AuditLog.hash).order_by(AuditLog.id.desc()).limit(1)
    )
    prev_hash = last_hash if last_hash is not None else GENESIS_PREV_HASH

    ts = (at or datetime.now(UTC)).astimezone(UTC)
    digest = compute_hash(
        prev_hash,
        at=ts,
        actor=actor,
        event=event,
        entity=entity,
        entity_id=entity_id,
        payload=payload,
    )
    row = AuditLog(
        at=ts,
        actor=actor,
        event=event,
        entity=entity,
        entity_id=entity_id,
        payload=dict(payload),
        prev_hash=prev_hash,
        hash=digest,
        actor_user_id=actor_user_id,
    )
    session.add(row)
    session.flush()
    return row
