"""Order: places orders. Calls inventory and payment; owns the orders table."""

import logging
import time
from typing import Literal

import httpx
import psycopg
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from shoplite import runtime_state
from shoplite.clients import UpstreamError, UpstreamTimeout, error_detail
from shoplite.config import Settings
from shoplite.telemetry import db_span

logger = logging.getLogger("shoplite.order")
router = APIRouter()

CURRENCY = "USD"
PAYMENT_ATTEMPTS = 2  # one retry, only when no HTTP response came back

INSERT_ORDER = """
INSERT INTO orders (user_id, sku, quantity, amount_cents, status)
VALUES (%s, %s, %s, %s, 'pending')
RETURNING id
"""
SET_STATUS = "UPDATE orders SET status = %s WHERE id = %s"


class OrderRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=64)
    sku: str = Field(min_length=1, max_length=32)
    quantity: int = Field(ge=1, le=10)


class OrderResponse(BaseModel):
    order_id: int
    status: Literal["paid"]
    amount_cents: int


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)


def _call_failure(exc: UpstreamError) -> str:
    if isinstance(exc, UpstreamTimeout):
        return f"timeout calling {exc.upstream}"
    return f"{exc.cause} calling {exc.upstream}"


async def _reserve(request: Request, order: OrderRequest) -> int:
    """Reserve stock and return the unit price inventory quotes."""
    inventory = request.app.state.upstreams["inventory"]
    context = {"operation": "reserve", "upstream": "inventory", "sku": order.sku}
    started = time.perf_counter()
    try:
        response: httpx.Response = await inventory.request(
            "POST", "/reserve", json={"sku": order.sku, "quantity": order.quantity}
        )
    except UpstreamError as exc:
        message = _call_failure(exc)
        logger.error(
            message,
            extra=context
            | {
                "error": exc.cause,
                "timeout_ms": inventory.timeout_ms,
                "duration_ms": _elapsed_ms(started),
            },
        )
        raise HTTPException(500, message) from exc

    if response.status_code in (404, 409):
        raise HTTPException(response.status_code, error_detail(response))
    if response.status_code != 200:
        logger.error(
            f"inventory returned HTTP {response.status_code}",
            extra=context
            | {
                "status": response.status_code,
                "error": error_detail(response),
                "duration_ms": _elapsed_ms(started),
            },
        )
        raise HTTPException(502, "inventory request failed")
    return response.json()["unit_price_cents"]


async def _set_status(pool, order_id: int, status: str) -> None:
    async with pool.connection() as conn:
        with db_span("UPDATE", "orders"):
            await conn.execute(SET_STATUS, (status, order_id))


async def _mark_failed(pool, order_id: int) -> None:
    """Best effort: the caller is already returning an error that must not be replaced."""
    try:
        await _set_status(pool, order_id, "failed")
    except psycopg.Error as exc:
        logger.error(
            "could not mark order as failed", extra={"order_id": order_id, "error": str(exc)}
        )


async def _charge(request: Request, order_id: int, amount_cents: int) -> None:
    payment = request.app.state.upstreams["payment"]
    body = {"order_id": order_id, "amount_cents": amount_cents, "currency": CURRENCY}
    context = {"operation": "charge", "upstream": "payment", "order_id": order_id}
    started = time.perf_counter()

    for attempt in range(1, PAYMENT_ATTEMPTS + 1):
        try:
            response = await payment.request("POST", "/charge", json=body)
            break
        except UpstreamError as exc:  # timeout or connection error
            details = context | {
                "error": exc.cause,
                "timeout_ms": payment.timeout_ms,
                "attempt": attempt,
                "duration_ms": _elapsed_ms(started),
            }
            if attempt < PAYMENT_ATTEMPTS:
                logger.warning("payment call failed, retrying", extra=details)
                continue
            message = _call_failure(exc)
            logger.error(message, extra=details)
            await _mark_failed(request.app.state.db, order_id)
            raise HTTPException(500, message) from exc

    if not response.is_success:
        logger.error(
            f"payment returned HTTP {response.status_code}",
            extra=context
            | {
                "status": response.status_code,
                "error": error_detail(response),
                "duration_ms": _elapsed_ms(started),
            },
        )
        await _mark_failed(request.app.state.db, order_id)
        raise HTTPException(502, "payment request failed")


@router.post("/orders", status_code=201)
async def create_order(order: OrderRequest, request: Request) -> OrderResponse:
    amount_cents = await _reserve(request, order) * order.quantity
    pool = request.app.state.db
    # No connection is held while payment is being called.
    async with pool.connection() as conn:
        with db_span("INSERT", "orders"):
            cursor = await conn.execute(
                INSERT_ORDER, (order.user_id, order.sku, order.quantity, amount_cents)
            )
            order_id = (await cursor.fetchone())[0]

    await _charge(request, order_id, amount_cents)
    await _set_status(pool, order_id, "paid")
    runtime_state.keep_receipt(order.model_dump_json().encode())
    logger.info("order paid", extra={"order_id": order_id, "amount_cents": amount_cents})
    return OrderResponse(order_id=order_id, status="paid", amount_cents=amount_cents)


def preflight(settings: Settings) -> bool:
    """Take up a receipt setting saved in STATE_DIR before a restart. Never refuses."""
    runtime_state.restore_receipts(settings.state_dir)
    return True
