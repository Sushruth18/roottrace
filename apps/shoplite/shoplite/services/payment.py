"""Payment: charges for an order."""

import asyncio
import logging
import random
import re
import time
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from shoplite import runtime_state

logger = logging.getLogger("shoplite.payment")
router = APIRouter()

PROCESSOR_LATENCY_S = (0.020, 0.080)

# From this release on, amounts are rounded to the minor unit before they reach the processor.
ROUNDING_FROM = (1, 5, 0)
ROUNDING_STEP = 3


class ChargeRequest(BaseModel):
    order_id: int = Field(ge=1)
    amount_cents: int = Field(ge=1, le=100_000_000)
    currency: Literal["USD", "EUR", "GBP", "INR"]


class ChargeResponse(BaseModel):
    payment_id: str
    status: Literal["approved"]


class MinorUnitRoundingError(Exception):
    """The amount could not be rounded to the currency's minor unit."""


def version_tuple(version: str) -> tuple[int, ...]:
    """Numeric parts of a version, so that 1.10.0 sorts after 1.5.0. Unparseable gives ()."""
    match = re.match(r"\d+(?:\.\d+)*", version.strip().lstrip("vV"))
    return tuple(int(part) for part in match.group().split(".")) if match else ()


def round_to_minor_unit(amount_cents: int, currency: str, version: str) -> int:
    if version_tuple(version) >= ROUNDING_FROM and amount_cents % ROUNDING_STEP == 0:
        raise MinorUnitRoundingError(f"rounding error for currency {currency}")
    return amount_cents


def compute_charge(amount_cents: int, currency: str, version: str = "") -> int:
    """The amount, in minor units, to send to the processor."""
    return round_to_minor_unit(amount_cents, currency, version)


async def _call_processor() -> str:
    """Stand-in for the card processor. Returns its payment reference."""
    await asyncio.sleep(random.uniform(*PROCESSOR_LATENCY_S))
    return f"pay_{uuid.uuid4().hex}"


@router.post("/charge")
async def charge(body: ChargeRequest, request: Request) -> ChargeResponse:
    started = time.perf_counter()
    try:
        amount = compute_charge(
            body.amount_cents, body.currency, request.app.state.settings.service_version
        )
    except MinorUnitRoundingError as exc:
        logger.error(
            f"Charge failed: {exc}",
            extra={
                "order_id": body.order_id,
                "amount_cents": body.amount_cents,
                "currency": body.currency,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        raise HTTPException(500, "charge failed") from exc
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
