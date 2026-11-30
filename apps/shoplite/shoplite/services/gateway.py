"""Gateway: public entry point. Calls auth, catalog and order."""

import logging
import time
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from shoplite.clients import UpstreamError, UpstreamTimeout, error_detail

logger = logging.getLogger("shoplite.gateway")
router = APIRouter(prefix="/api")

MAX_TOKEN_LENGTH = 128


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)


class OrderRequest(BaseModel):
    # No price here: it comes from inventory. Unknown fields are ignored.
    sku: str = Field(min_length=1, max_length=32)
    quantity: int = Field(ge=1, le=10)


def _log_failure(
    upstream: str, operation: str, cause: str, status: int, started: float
) -> None:
    logger.error(
        f"{operation} failed: {upstream}: {cause}",
        extra={
            "upstream": upstream,
            "operation": operation,
            "error": cause,
            "status": status,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        },
    )


async def _call(
    request: Request, upstream: str, operation: str, method: str, path: str, **kwargs
) -> httpx.Response:
    """Call a downstream service. Success and 4xx responses are returned to the caller.

    Timeouts become 504; connection errors and 5xx responses become 502.
    """
    started = time.perf_counter()
    try:
        response = await request.app.state.upstreams[upstream].request(method, path, **kwargs)
    except UpstreamError as exc:
        status = 504 if isinstance(exc, UpstreamTimeout) else 502
        _log_failure(upstream, operation, exc.cause, status, started)
        raise HTTPException(status, exc.message) from exc

    if response.status_code >= 500:
        cause = f"HTTP {response.status_code} {error_detail(response)}"
        _log_failure(upstream, operation, cause, 502, started)
        raise HTTPException(502, f"{upstream} service error")
    return response


def _relay(response: httpx.Response) -> JSONResponse:
    return JSONResponse(response.json(), status_code=response.status_code)


def _unauthorized() -> HTTPException:
    return HTTPException(401, "missing or invalid token", headers={"WWW-Authenticate": "Bearer"})


async def current_user(
    request: Request, authorization: Annotated[str | None, Header()] = None
) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not 0 < len(token) <= MAX_TOKEN_LENGTH:
        raise _unauthorized()

    started = time.perf_counter()
    response = await _call(
        request, "auth", "verify_token", "POST", "/verify", json={"token": token}
    )
    if response.status_code == 401:
        raise _unauthorized()
    if response.status_code != 200:
        cause = f"HTTP {response.status_code} {error_detail(response)}"
        _log_failure("auth", "verify_token", cause, 502, started)
        raise HTTPException(502, "auth service error")
    return response.json()["user_id"]


@router.post("/login")
async def login(body: LoginRequest, request: Request) -> JSONResponse:
    return _relay(
        await _call(request, "auth", "login", "POST", "/login", json=body.model_dump())
    )


@router.get("/products")
async def list_products(
    request: Request, category: str | None = Query(None, max_length=40)
) -> JSONResponse:
    params = {"category": category} if category else {}
    return _relay(
        await _call(request, "catalog", "list_products", "GET", "/products", params=params)
    )


@router.post("/orders")
async def create_order(
    body: OrderRequest, request: Request, user_id: Annotated[str, Depends(current_user)]
) -> JSONResponse:
    payload = {"user_id": user_id, "sku": body.sku, "quantity": body.quantity}
    return _relay(await _call(request, "order", "create_order", "POST", "/orders", json=payload))
