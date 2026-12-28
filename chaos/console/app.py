"""ShopLite console: FastAPI on 127.0.0.1:8090 (make console). See docs/console.md.

GET  /                         the page (static/index.html; no CDN, no build)
GET  /fonts/{name}             the page's two fonts (static/fonts/; nothing else is served)
GET  /api/status               per-service health, loadgen, alerts, active fault, alert profile
GET  /api/series?service=x     last 10 min of rps / 5xx ratio / p95 (15 s step); all without x
GET  /api/events               last 30 events and the demo timeline
GET  /api/faults               the buttons
POST /api/faults/{id}/inject   S7, S9, S4, S1, S3, S6, S8, catalog-rollout ({"params": {...}} optional)
POST /api/faults/clear         the active fault ({"id": "catalog-rollout"}: undo the rollout)
POST /api/baseline/check       what differs from deploy/shop and no-fault
POST /api/baseline/restore     put those back (only after a check)

Every POST needs the header X-Console: 1 (403 otherwise): a page on another origin cannot
send it without a CORS preflight, which this server never answers. Host must be 127.0.0.1 or
localhost. No telemetry: no OpenTelemetry, nothing scraped; RootTrace never reads this.
"""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .backend import InjectorBackend
from .catalog import FAULTS, public
from .controller import BadRequest, Conflict, Controller, NotFound
from .monitor import HTTP_SERVICES, Monitor
from .sources import SourceDown, Sources
from .state import StateStore

ROOT = Path(__file__).resolve().parents[2]
CONSOLE_DIR = ROOT / ".local" / "console"
STATIC = Path(__file__).resolve().parent / "static"
FONTS = ("archivo-latin-wdth-normal.woff2", "jetbrains-mono-latin-wght-normal.woff2")
log = logging.getLogger("console")
OptionalBody = Annotated[dict | None, Body()]


def setup_logging(log_dir: Path) -> None:
    """The console's own log: <log_dir>/console.log, nowhere else."""
    log_dir.mkdir(parents=True, exist_ok=True)
    path = (log_dir / "console.log").resolve()
    for handler in list(log.handlers):
        if isinstance(handler, logging.FileHandler) and Path(handler.baseFilename) != path:
            log.removeHandler(handler)
            handler.close()
    if not any(isinstance(h, logging.FileHandler) for h in log.handlers):
        handler = logging.FileHandler(path)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False


def require_console_header(request: Request) -> None:
    if request.headers.get("x-console") != "1":
        raise HTTPException(403, "POST needs the header X-Console: 1")


def _status_of(exc: Exception) -> int:
    return {Conflict: 409, NotFound: 404, BadRequest: 400}.get(type(exc), 500)


def create_app(*, sources: Sources | None = None, backend: Any = None,
               state_dir: Path = CONSOLE_DIR, runner=None, monitor: Monitor | None = None,
               allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost"),
               clock=time.time) -> FastAPI:
    setup_logging(state_dir)
    store = StateStore(state_dir / "state.json", clock=clock)
    sources = sources or Sources()
    backend = backend or InjectorBackend(state_dir / "runs")
    monitor = monitor or Monitor(sources, store, clock=clock)
    extra = {"runner": runner} if runner else {}
    controller = Controller(store, backend, monitor, clock=clock, **extra)

    def reconcile() -> None:
        try:
            controller.reconcile()
        except Exception:
            log.exception("reconcile failed")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        log.info("console started (state %s)", state_dir)
        reconcile()
        yield
        log.info("console stopped")

    app = FastAPI(title="ShopLite console", lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))
    app.state.controller = controller
    app.state.monitor = monitor
    app.state.store = store

    def act(call, *args) -> Any:
        try:
            return call(*args)
        except (Conflict, NotFound, BadRequest) as exc:
            raise HTTPException(_status_of(exc), str(exc)) from None

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers={"cache-control": "no-store"})

    @app.get("/fonts/{name}", include_in_schema=False)
    def font(name: str) -> FileResponse:
        if name not in FONTS:
            raise HTTPException(404, "no such font")
        return FileResponse(STATIC / "fonts" / name, media_type="font/woff2",
                            headers={"cache-control": "max-age=86400"})

    @app.get("/api/status")
    def status() -> dict:
        reconcile()
        return {**monitor.status(), **controller.active()}

    @app.get("/api/series")
    def series(service: str | None = None) -> dict:
        if service is not None and service not in HTTP_SERVICES:
            raise HTTPException(404, f"no HTTP service {service!r} (have {HTTP_SERVICES})")
        try:
            return monitor.series(service)
        except SourceDown as exc:
            raise HTTPException(503, str(exc)) from None

    @app.get("/api/events")
    def events() -> dict:
        return monitor.events()

    @app.get("/api/faults")
    def faults() -> dict:
        return {"faults": [public(f) for f in FAULTS], **controller.active()}

    posts = [Depends(require_console_header)]

    @app.post("/api/faults/clear", dependencies=posts, status_code=202)
    def clear(body: OptionalBody = None) -> dict:
        which = (body or {}).get("id")
        log.info("POST clear %s", which or "fault")
        return act(controller.clear, which)

    @app.post("/api/faults/{fault_id}/inject", dependencies=posts, status_code=202)
    def inject(fault_id: str, body: OptionalBody = None) -> dict:
        params = (body or {}).get("params")
        if params is not None and not isinstance(params, dict):
            raise HTTPException(400, "params must be an object")
        log.info("POST inject %s", fault_id)
        return act(controller.inject, fault_id, params)

    @app.post("/api/baseline/check", dependencies=posts)
    def baseline_check() -> dict:
        log.info("POST baseline check")
        return controller.baseline_check()

    @app.post("/api/baseline/restore", dependencies=posts, status_code=202)
    def baseline_restore() -> dict:
        log.info("POST baseline restore")
        return act(controller.baseline_restore)

    return app
