"""Evidence (read only).

GET  /api/evidence?investigation_id=&type=&service=
    List stored evidence items with their verification status.
GET  /api/evidence/{evidence_id}?investigation_id=
    Fetch one evidence item; investigation_id is required (400 without it).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.core import domain
from app.db.models import EvidenceItem, HypothesisEvidence
from app.db.session import get_session

router = APIRouter(tags=["evidence"])

SessionDep = Annotated[Session, Depends(get_session)]
EvidenceType = Literal[domain.EVIDENCE_TYPES]
ServiceName = Literal[domain.SERVICES]

_VERIFICATION_RANK = {
    "verified": 0,
    "contradicted": 1,
    "hallucinated": 2,
    "unverified": 3,
}


class EvidenceItemOut(BaseModel):
    id: str
    investigation_id: str
    type: str
    service: str | None
    ts_start: datetime | None
    ts_end: datetime | None
    summary: dict[str, Any]
    query: str
    source_url: str | None
    verification: str | None = None


def _parse_investigation_uuid(raw: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except ValueError as err:
        raise HTTPException(400, "invalid investigation_id") from err


def _verification_map(
    session: Session, items: list[EvidenceItem]
) -> dict[tuple[uuid.UUID, str], str]:
    if not items:
        return {}
    keys = [(item.investigation_id, item.id) for item in items]
    rows = session.execute(
        select(
            HypothesisEvidence.investigation_id,
            HypothesisEvidence.evidence_id,
            HypothesisEvidence.verification,
        ).where(
            tuple_(
                HypothesisEvidence.investigation_id, HypothesisEvidence.evidence_id
            ).in_(keys)
        )
    ).all()
    best: dict[tuple[uuid.UUID, str], str] = {}
    for inv_id, eid, verification in rows:
        key = (inv_id, eid)
        current = best.get(key)
        if current is None or _VERIFICATION_RANK.get(
            verification, 99
        ) < _VERIFICATION_RANK.get(current, 99):
            best[key] = verification
    return best


def _to_out(item: EvidenceItem, verification: str | None) -> EvidenceItemOut:
    return EvidenceItemOut(
        id=item.id,
        investigation_id=str(item.investigation_id),
        type=item.type,
        service=item.service,
        ts_start=item.ts_start,
        ts_end=item.ts_end,
        summary=dict(item.summary),
        query=item.query or "",
        source_url=item.source_url,
        verification=verification,
    )


@router.get("/evidence")
def list_evidence(
    session: SessionDep,
    investigation_id: str | None = None,
    type: EvidenceType | None = None,
    service: ServiceName | None = None,
) -> list[EvidenceItemOut]:
    query = select(EvidenceItem)
    if investigation_id is not None:
        if not investigation_id:
            raise HTTPException(400, "investigation_id must not be empty")
        query = query.where(
            EvidenceItem.investigation_id == _parse_investigation_uuid(investigation_id)
        )
    if type is not None:
        query = query.where(EvidenceItem.type == type)
    if service is not None:
        query = query.where(EvidenceItem.service == service)
    query = query.order_by(EvidenceItem.investigation_id, EvidenceItem.id)
    items = list(session.scalars(query))
    verifications = _verification_map(session, items)
    return [
        _to_out(item, verifications.get((item.investigation_id, item.id)))
        for item in items
    ]


@router.get("/evidence/{evidence_id}")
def get_evidence_item(
    evidence_id: str,
    session: SessionDep,
    investigation_id: str | None = None,
) -> EvidenceItemOut:
    if not investigation_id:
        raise HTTPException(400, "investigation_id is required")
    inv_uuid = _parse_investigation_uuid(investigation_id)
    item = session.get(EvidenceItem, (inv_uuid, evidence_id))
    if item is None:
        raise HTTPException(404, "evidence item not found")
    verifications = _verification_map(session, [item])
    return _to_out(item, verifications.get((item.investigation_id, item.id)))
