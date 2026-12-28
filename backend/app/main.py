"""API process: `python -m app.main` (or `make rt-api`)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import (
    actions,
    alerts,
    audit,
    auth,
    code,
    code_fix,
    evaluation,
    evidence,
    health,
    incidents,
    internal,
    investigations,
    llm_calls,
    reviews,
)
from app.api.errors import register_error_handlers
from app.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import make_engine, make_session_factory

AREAS = (
    health,
    alerts,
    incidents,
    investigations,
    evidence,
    reviews,
    actions,
    llm_calls,
    audit,
    evaluation,
    auth,
    code,
    code_fix,
    internal,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = make_engine(settings)  # connects lazily

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    dev = settings.env == "dev"
    app = FastAPI(
        title="RootTrace API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs" if dev else None,
        openapi_url="/api/openapi.json" if dev else None,
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    register_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    for area in AREAS:
        app.include_router(area.router, prefix="/api")
    if dev:
        app.include_router(internal.dev_router, prefix="/api")
    return app


def main() -> None:
    configure_logging()
    settings = get_settings()
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host=settings.api_host,
        port=settings.api_port,
    )


if __name__ == "__main__":
    main()
