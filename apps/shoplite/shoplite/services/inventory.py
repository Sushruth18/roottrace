"""Inventory: stock levels and reservations. Owns the inventory table."""

import asyncio
import contextlib
import logging

from fastapi import APIRouter, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from shoplite import runtime_state
from shoplite.config import Settings
from shoplite.telemetry import db_span

logger = logging.getLogger("shoplite.inventory")
router = APIRouter()

REPLENISH_INTERVAL_S = 30
REPLENISH_BELOW = 100
REPLENISH_TO = 1000

# One statement, so concurrent reservations cannot oversell.
RESERVE = """
UPDATE inventory AS i
   SET stock = i.stock - %(quantity)s, updated_at = now()
  FROM products AS p
 WHERE i.sku = %(sku)s AND p.sku = i.sku AND i.stock >= %(quantity)s
RETURNING p.price_cents
"""
EXISTS = "SELECT 1 FROM inventory WHERE sku = %s"
REPLENISH = "UPDATE inventory SET stock = %s, updated_at = now() WHERE stock < %s"


class ReserveRequest(BaseModel):
    sku: str = Field(min_length=1, max_length=32)
    quantity: int = Field(ge=1, le=10)


class Reservation(BaseModel):
    sku: str
    quantity: int
    unit_price_cents: int


@router.post("/reserve")
async def reserve(body: ReserveRequest, request: Request) -> Reservation:
    async with request.app.state.db.connection() as conn:
        delay = runtime_state.current().query_delay_s
        if delay:
            with db_span("SELECT"):
                await conn.execute("SELECT pg_sleep(%s)", (delay,))
        with db_span("UPDATE", "inventory"):
            cursor = await conn.execute(RESERVE, {"sku": body.sku, "quantity": body.quantity})
            row = await cursor.fetchone()
        known = row is not None
        if not known:
            # Nothing updated: tell a missing product apart from a short one.
            with db_span("SELECT", "inventory"):
                cursor = await conn.execute(EXISTS, (body.sku,))
                known = await cursor.fetchone() is not None

    if row is not None:
        return Reservation(sku=body.sku, quantity=body.quantity, unit_price_cents=row[0])
    if not known:
        logger.warning("reservation rejected: unknown sku", extra={"sku": body.sku})
        raise HTTPException(404, "unknown sku")
    logger.warning(
        "reservation rejected: insufficient stock",
        extra={"sku": body.sku, "quantity": body.quantity},
    )
    raise HTTPException(409, "insufficient stock")


async def replenish_stock(pool) -> int:
    """Raise every low stock level. Returns the number of products topped up."""
    async with pool.connection() as conn:
        cursor = await conn.execute(REPLENISH, (REPLENISH_TO, REPLENISH_BELOW))
        return cursor.rowcount


async def _replenish_periodically(pool) -> None:
    while True:
        await asyncio.sleep(REPLENISH_INTERVAL_S)
        try:
            count = await replenish_stock(pool)
        except Exception:
            logger.exception("stock replenishment failed")  # retried next interval
            continue
        if count:
            logger.info("stock replenished", extra={"products": count})


def preflight(settings: Settings) -> bool:
    if runtime_state.marker_active(settings.state_dir):
        logger.error("failed to load stock index: segment checksum mismatch")
        return False
    runtime_state.clear_marker(settings.state_dir)
    return True


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(_replenish_periodically(app.state.db))
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
