"""obs-smoke: a throwaway HTTP service that proves the telemetry pipeline end to end.

Run under `opentelemetry-instrument` (see Dockerfile), it emits traces and the
http.server.request.duration histogram over OTLP, and prints one JSON log line per
request to stdout with the active trace_id, the same shape ShopLite uses.

    GET /ok            200
    GET /error         500
    GET /slow?ms=1200  200 after a delay
    GET /healthz       200, not traced
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone

import uvicorn
from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse
from opentelemetry import trace

SERVICE = os.environ.get("OTEL_SERVICE_NAME", "obs-smoke")
VERSION = os.environ.get("APP_VERSION", "0.1.0")
POD = os.environ.get("POD_NAME", "local")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ctx = trace.get_current_span().get_span_context()
        out = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": SERVICE,
            "version": VERSION,
            "pod": POD,
            "logger": record.name,
            "message": record.getMessage(),
            "trace_id": format(ctx.trace_id, "032x") if ctx.is_valid else "",
            "span_id": format(ctx.span_id, "016x") if ctx.is_valid else "",
        }
        out.update(getattr(record, "fields", {}))
        return json.dumps(out)


handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
log = logging.getLogger("obs_smoke")

app = FastAPI(title="obs-smoke")


def _done(path: str, status: int, started: float) -> None:
    level = logging.ERROR if status >= 500 else logging.INFO
    fields = {"method": "GET", "path": path, "status": status,
              "duration_ms": round((time.perf_counter() - started) * 1000, 1)}
    log.log(level, "request completed", extra={"fields": fields})


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok"}


@app.get("/ok")
async def ok() -> dict:
    started = time.perf_counter()
    _done("/ok", 200, started)
    return {"status": "ok"}


@app.get("/error")
async def error() -> JSONResponse:
    started = time.perf_counter()
    _done("/error", 500, started)
    return JSONResponse({"status": "error"}, status_code=500)


@app.get("/slow")
async def slow(ms: int = Query(1200, ge=0, le=10000)) -> dict:
    started = time.perf_counter()
    await asyncio.sleep(ms / 1000)
    _done("/slow", 200, started)
    return {"status": "ok", "slept_ms": ms}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, log_config=None, access_log=False)
