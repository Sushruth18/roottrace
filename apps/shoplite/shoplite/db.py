"""Postgres connection pooling."""

from psycopg.conninfo import make_conninfo
from psycopg_pool import AsyncConnectionPool

from shoplite.config import Settings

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
