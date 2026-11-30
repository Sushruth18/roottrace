"""Payment: charges for an order."""

import asyncio
import logging
import random
import time
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from shoplite import runtime_state

logger = logging.getLogger("shoplite.payment")
router = APIRouter()

PROCESSOR_LATENCY_S = (0.020, 0.080)


class ChargeRequest(BaseModel):
    order_id: int = Field(ge=1)
    amount_cents: int = Field(ge=1, le=100_000_000)
    currency: Literal["USD", "EUR", "GBP", "INR"]


class ChargeResponse(BaseModel):
    payment_id: str
    status: Literal["approved"]


def compute_charge(amount_cents: int, currency: str) -> int:
    """The amount, in minor units, to send to the processor."""
    return amount_cents


async def _call_processor() -> str:
    """Stand-in for the card processor. Returns its payment reference."""
    await asyncio.sleep(random.uniform(*PROCESSOR_LATENCY_S))
    return f"pay_{uuid.uuid4().hex}"


@router.post("/charge")
async def charge(body: ChargeRequest) -> ChargeResponse:
    started = time.perf_counter()
    amount = compute_charge(body.amount_cents, body.currency)
    payment_id = await _call_processor()
    if random.random() < runtime_state.current().error_rate:
        logger.error(
            "charge failed: processor returned HTTP 502",
            extra={
                "order_id": body.order_id,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        raise HTTPException(500, "charge failed")
    logger.info(
        "charge approved",
        extra={
            "order_id": body.order_id,
            "payment_id": payment_id,
            "amount_cents": amount,
            "currency": body.currency,
        },
    )
    return ChargeResponse(payment_id=payment_id, status="approved")
