"""Operator-facing server on ADMIN_PORT: loopback only, and it writes no logs."""

import asyncio
import contextvars
import dataclasses
import logging
import os
import time
from collections.abc import Awaitable

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.background import BackgroundTask

from shoplite import runtime_state
from shoplite.config import Settings

HOST = "127.0.0.1"  # never BIND_HOST
SILENT = logging.CRITICAL + 10
EXIT_DELAY_S = 0.5  # lets the caller read the answer before the process goes


class _Update(BaseModel):
    """Accepted keys. Subclasses add their own; the base accepts none."""

    model_config = ConfigDict(extra="forbid", strict=True)


class _InventoryUpdate(_Update):
    query_delay_s: float = Field(0.0, ge=0, le=10, allow_inf_nan=False)


class _OrderUpdate(_Update):
    receipt_kb: int = Field(0, ge=0, le=4096)
    receipt_hold_s: int = Field(600, ge=1, le=3600)


class _IndexReload(BaseModel):
    """inventory, POST /index/reload: the stock index is unreadable for hold_s seconds,
    restarts included, and the process exits."""

    model_config = ConfigDict(extra="forbid", strict=True)
    hold_s: int = Field(300, ge=1, le=3600)


class _PaymentUpdate(_Update):
    error_rate: float = Field(0.0, ge=0, le=1, allow_inf_nan=False)


_MODELS: dict[str, type[_Update]] = {
    "inventory": _InventoryUpdate,
    "order": _OrderUpdate,
    "payment": _PaymentUpdate,
}


def _snapshot(settings: Settings) -> dict:
    keys = _MODELS.get(settings.service_name, _Update).model_fields
    values = dataclasses.asdict(runtime_state.current())
    if "receipt_kb" in keys and not runtime_state.receipts_active():
        values["receipt_kb"] = 0  # the setting has run out
    return {key: values[key] for key in keys}


def _apply(settings: Settings, changes: dict) -> None:
    if "receipt_kb" in changes or "receipt_hold_s" in changes:
        now = runtime_state.current()
        kb = changes.pop("receipt_kb", now.receipt_kb if runtime_state.receipts_active() else 0)
        hold_s = changes.pop("receipt_hold_s", now.receipt_hold_s)
        runtime_state.start_receipts(settings.state_dir, kb, hold_s)  # the file first
    runtime_state.update(**changes)


def _exit_process() -> None:
    os._exit(1)  # no clean-up and no log line, as when a process dies


async def _exit_soon() -> None:
    await asyncio.sleep(EXIT_DELAY_S)
    _exit_process()


class _BareErrors:
    """Answers a bare 500 for anything unhandled, so nothing reaches the server's logger."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        except Exception:
            response = JSONResponse({"detail": "internal error"}, status_code=500)
            await response(scope, receive, send)


def create_admin_app(settings: Settings) -> FastAPI:
    app = FastAPI(
        title=f"{settings.service_name}-admin",
        version=settings.service_version,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        # FastAPI traces and records errors by itself once a provider is configured.
        telemetry={"tracing": False, "metrics": False, "logs": False},
    )
    app.state.settings = settings
    app.add_middleware(_BareErrors)
    model = _MODELS.get(settings.service_name, _Update)

    @app.get("/state")
    async def read_state() -> dict:
        return _snapshot(settings)

    @app.post("/state")
    async def merge_state(request: Request):
        try:
            update = model.model_validate_json(await request.body())
        except ValidationError as exc:
            errors = exc.errors(include_url=False, include_input=False, include_context=False)
            return JSONResponse({"detail": errors}, status_code=422)
        _apply(settings, update.model_dump(exclude_unset=True))
        return _snapshot(settings)

    @app.delete("/state")
    async def reset_state() -> dict:
        for name in runtime_state.MARKERS:
            runtime_state.clear_marker(settings.state_dir, name)
        runtime_state.reset()
        return _snapshot(settings)

    if settings.service_name == "inventory":

        @app.post("/index/reload", status_code=202)
        async def reload_index(request: Request):
            try:
                body = _IndexReload.model_validate_json(await request.body() or b"{}")
            except ValidationError as exc:
                errors = exc.errors(include_url=False, include_input=False, include_context=False)
                return JSONResponse({"detail": errors}, status_code=422)
            expires_at = runtime_state.set_marker(settings.state_dir, body.hold_s)
            return JSONResponse(
                {"hold_s": body.hold_s, "expires_in_s": round(expires_at - time.time(), 1)},
                status_code=202,
                background=BackgroundTask(_exit_soon),
            )

    return app


# Silencing. uvicorn's loggers are shared with the main server, so levels and handlers
# cannot be used. Instead, records made inside the admin server's task are dropped;
# its connections and requests inherit that context.
_in_admin = contextvars.ContextVar("shoplite_in_admin", default=False)


class _OutsideAdmin(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not _in_admin.get()


_filter = _OutsideAdmin()
# uvicorn.access is listed too: uvicorn writes access lines whenever that logger has
# handlers, whatever access_log says.
_NAMES = ("uvicorn.error", "uvicorn.access", "uvicorn.asgi", "asyncio", "fastapi", "py.warnings")
for _name in _NAMES:
    logging.getLogger(_name).addFilter(_filter)


async def run_silently(serving: Awaitable[None]) -> None:
    """Await the admin server's coroutine. Must be the whole of its own task."""
    _in_admin.set(True)
    await serving


class AdminConfig(uvicorn.Config):
    def configure_logging(self) -> None:
        # uvicorn would apply log_level to the process-wide loggers and silence the
        # main server too. run_silently() does the silencing for this server alone.
        pass


def admin_config(settings: Settings) -> uvicorn.Config:
    return AdminConfig(
        create_admin_app(settings),
        host=HOST,
        port=settings.admin_port,
        access_log=False,
        log_level=SILENT,
        log_config=None,
        lifespan="off",
    )
