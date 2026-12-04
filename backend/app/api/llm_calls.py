"""Gemini call log (read only).

GET  /api/llm-calls?investigation_id=
    Returns matching LlmCall rows and aggregated totals.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import LlmCall
from app.db.session import get_session
from app.investigations.schemas import LlmCallOut

router = APIRouter(tags=["llm-calls"])

SessionDep = Annotated[Session, Depends(get_session)]


class LlmCallTotalsOut(BaseModel):
    calls: int
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    est_cost_usd: float | None


class LlmCallsResponse(BaseModel):
    llm_calls: list[LlmCallOut]
    totals: LlmCallTotalsOut


@router.get("/llm-calls")
def list_llm_calls(
    session: SessionDep,
    investigation_id: str | None = None,
) -> LlmCallsResponse:
    query = select(LlmCall)
    if investigation_id is not None:
        if not investigation_id.strip():
            raise HTTPException(400, "investigation_id must not be empty")
        query = query.where(LlmCall.investigation_id == investigation_id)
    query = query.order_by(LlmCall.created_at, LlmCall.attempt, LlmCall.id)
    rows = list(session.scalars(query))

    costs = [row.est_cost_usd for row in rows if row.est_cost_usd is not None]
    totals = LlmCallTotalsOut(
        calls=len(rows),
        input_tokens=sum(row.input_tokens or 0 for row in rows),
        output_tokens=sum(row.output_tokens or 0 for row in rows),
        thinking_tokens=sum(row.thinking_tokens or 0 for row in rows),
        est_cost_usd=round(sum(costs), 8) if costs else None,
    )
    calls_out = [
        LlmCallOut(
            id=row.id,
            purpose=row.purpose,
            model=row.model,
            attempt=row.attempt,
            status=row.status,
            http_code=row.http_code,
            latency_ms=row.latency_ms,
            input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            thinking_tokens=row.thinking_tokens,
            est_cost_usd=row.est_cost_usd,
            pack_bytes=row.pack_bytes,
            created_at=row.created_at,
        )
        for row in rows
    ]
    return LlmCallsResponse(llm_calls=calls_out, totals=totals)
