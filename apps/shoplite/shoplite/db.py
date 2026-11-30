"""Postgres connection pooling."""

import logging

import psycopg
from fastapi import Request
from fastapi.responses import JSONResponse
from psycopg.conninfo import make_conninfo
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from shoplite.config import Settings

logger = logging.getLogger("shoplite.db")

DB_SERVICES = frozenset({"catalog", "inventory", "order"})


def pool_max_size(settings: Settings) -> int:
    if settings.service_name == "inventory":
        return settings.inventory_pool_size
    return settings.db_pool_size


def create_pool(settings: Settings) -> AsyncConnectionPool | None:
    """Return an unopened pool, or None for services that have no database."""
    if settings.service_name not in DB_SERVICES:
        return None

    conninfo = make_conninfo(
        host=settings.db_host,
        port=settings.db_port,
        dbname=settings.db_name,
        user=settings.db_user,
        password=settings.db_password.get_secret_value(),
        connect_timeout=3,
        application_name=settings.service_name,
    )
    return AsyncConnectionPool(
        conninfo,
        min_size=1,
        max_size=pool_max_size(settings),
        timeout=settings.db_pool_timeout_ms / 1000,
        check=AsyncConnectionPool.check_connection,
        name=f"{settings.service_name}-db",
        open=False,
    )


async def ping(pool: AsyncConnectionPool) -> None:
    async with pool.connection() as conn:
        await conn.execute("SELECT 1")


async def handle_pool_timeout(request: Request, exc: PoolTimeout) -> JSONResponse:
    """No connection became free within DB_POOL_TIMEOUT_MS."""
    pool = request.app.state.db
    stats = pool.get_stats()
    logger.error(
        "database connection pool exhausted",
        extra={
            "operation": f"{request.method} {request.url.path}",
            "timeout_ms": request.app.state.settings.db_pool_timeout_ms,
            "pool_max": pool.max_size,
            "pool_size": stats.get("pool_size"),
            "requests_waiting": stats.get("requests_waiting"),
            "error": str(exc),
        },
    )
    return JSONResponse({"detail": "database connection pool exhausted"}, status_code=503)


async def handle_database_error(request: Request, exc: psycopg.OperationalError) -> JSONResponse:
    logger.error(
        "database operation failed",
        extra={"operation": f"{request.method} {request.url.path}", "error": str(exc)},
    )
    return JSONResponse({"detail": "database unavailable"}, status_code=503)
