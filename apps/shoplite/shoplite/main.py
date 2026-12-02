"""Entry point: `python -m shoplite.main` runs the service named by SERVICE_NAME."""

import asyncio
import contextlib
import logging
import signal
import sys

import psycopg
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from opentelemetry.sdk.metrics.export import MetricReader
from opentelemetry.sdk.trace.export import SpanExporter
from psycopg_pool import PoolTimeout

from shoplite.admin import admin_config, run_silently
from shoplite.clients import UpstreamError, create_upstreams
from shoplite.config import Settings
from shoplite.db import create_pool, handle_database_error, handle_pool_timeout, ping
from shoplite.logging import AccessLogMiddleware, configure_logging
from shoplite.services import auth, catalog, gateway, inventory, order, payment
from shoplite.startup_notices import log_startup_notice
from shoplite.telemetry import FRAMEWORK_TELEMETRY_OFF, setup_telemetry

# Named explicitly: under `python -m`, __name__ is "__main__".
logger = logging.getLogger("shoplite.main")

SERVICES = {
    "gateway": gateway,
    "auth": auth,
    "catalog": catalog,
    "order": order,
    "payment": payment,
    "inventory": inventory,
}


async def _upstream_error(request: Request, exc: UpstreamError) -> JSONResponse:
    logger.error(
        exc.message,
        extra={"upstream": exc.upstream, "status": exc.status_code, "path": request.url.path},
    )
    return JSONResponse({"detail": exc.message}, status_code=exc.status_code)


def create_app(
    settings: Settings | None = None,
    *,
    span_exporter: SpanExporter | None = None,
    metric_reader: MetricReader | None = None,
) -> FastAPI:
    """Build the main app. The exporter and reader let tests capture telemetry privately."""
    settings = settings or Settings()
    service = SERVICES[settings.service_name]

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.db = create_pool(settings)
        if app.state.db is not None:
            # Don't wait: the service starts even while the database is unreachable.
            await app.state.db.open(wait=False)
        app.state.upstreams = create_upstreams(settings)
        if app.state.telemetry is not None:
            for upstream in app.state.upstreams.values():
                app.state.telemetry.instrument_client(upstream.client)
        logger.info("service started", extra={"port": settings.port})
        log_startup_notice(settings.service_name)
        # A service module may define `lifespan` for its own state and background work.
        service_lifespan = getattr(service, "lifespan", None)
        try:
            async with service_lifespan(app) if service_lifespan else contextlib.nullcontext():
                yield
        finally:
            for upstream in app.state.upstreams.values():
                await upstream.aclose()
            if app.state.db is not None:
                await app.state.db.close()
            logger.info("service stopped")

    app = FastAPI(
        title=settings.service_name,
        version=settings.service_version,
        lifespan=lifespan,
        telemetry=FRAMEWORK_TELEMETRY_OFF,
    )
    app.state.settings = settings
    app.state.telemetry = None

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz(request: Request) -> JSONResponse:
        pool = request.app.state.db
        if pool is not None:
            try:
                await ping(pool)
            except psycopg.Error as exc:
                logger.warning("database unavailable", extra={"error": str(exc)})
                return JSONResponse({"detail": "database unavailable"}, status_code=503)
        return JSONResponse({"status": "ready"})

    app.include_router(service.router)
    app.add_exception_handler(UpstreamError, _upstream_error)
    app.add_exception_handler(PoolTimeout, handle_pool_timeout)
    app.add_exception_handler(psycopg.OperationalError, handle_database_error)
    app.add_middleware(AccessLogMiddleware)
    # Last, so the server span is outermost and the access log line falls inside it.
    app.state.telemetry = setup_telemetry(
        app, settings, span_exporter=span_exporter, metric_reader=metric_reader
    )
    return app


class _Server(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):
        # Two servers share the process; serve() handles signals once for both.
        yield


def _server(app: FastAPI, host: str, port: int) -> _Server:
    return _Server(uvicorn.Config(app, host=host, port=port, log_config=None, access_log=False))


async def _serve_one(server: _Server) -> None:
    try:
        await server.serve()
    except SystemExit:
        # uvicorn has logged why it could not start. Returning lets the other
        # server shut down cleanly instead of being cancelled.
        pass


async def serve(settings: Settings) -> bool:
    """Serve the main and admin apps until signalled. Returns False if startup failed."""
    main_server = _server(create_app(settings), settings.bind_host, settings.port)
    admin_server = _Server(admin_config(settings))
    servers = (main_server, admin_server)

    def stop(sig, frame) -> None:
        for server in servers:
            server.handle_exit(sig, frame)

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, stop)

    tasks = [
        asyncio.create_task(_serve_one(main_server)),
        asyncio.create_task(run_silently(_serve_one(admin_server))),
    ]
    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for server in servers:
        server.should_exit = True
    await asyncio.gather(*tasks)
    return all(server.started for server in servers)


def run() -> None:
    settings = Settings()
    configure_logging(
        settings.service_name, settings.service_version, settings.pod, settings.log_level
    )
    # log_config=None: a Config otherwise replaces the logging set up above.
    loop_factory = uvicorn.Config(app=None, log_config=None).get_loop_factory()
    # A service module may define `preflight` to refuse to start. It logs why.
    preflight = getattr(SERVICES[settings.service_name], "preflight", None)
    if preflight is not None and not preflight(settings):
        sys.exit(1)
    if not asyncio.run(serve(settings), loop_factory=loop_factory):
        sys.exit(1)


if __name__ == "__main__":
    run()
