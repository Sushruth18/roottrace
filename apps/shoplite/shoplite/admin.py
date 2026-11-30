"""Operator-facing application, served on ADMIN_PORT. No access log, no telemetry."""

from fastapi import FastAPI

from shoplite.config import Settings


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
    return app
