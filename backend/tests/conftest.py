"""Fixtures. Database tests use a throwaway database on roottrace-pg (`make rt-db`),
migrated with Alembic and dropped afterwards; they skip if it is not reachable.
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))  # `import app` (pyproject's pythonpath does too)

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from app.config import Settings, get_settings
from app.db.models import Base
from app.db.session import (
    SessionFactory,
    make_engine,
    make_session_factory,
)


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "live: needs the kind cluster and host ports; skipped when unreachable",
    )


def alembic_config(database_url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.attributes["database_url"] = database_url
    return config


def _admin_engine(url: URL) -> Engine:
    return create_engine(
        url.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": 3},
    )


@pytest.fixture(scope="session")
def server_url() -> URL:
    url = make_url(get_settings().database_url.get_secret_value())
    admin = _admin_engine(url)
    try:
        admin.connect().close()
    except OperationalError:
        pytest.skip(
            f"roottrace-pg is not reachable at {url.host}:{url.port}: run `make rt-db`"
        )
    finally:
        admin.dispose()
    return url


@contextmanager
def _temporary_database(server_url: URL) -> Iterator[str]:
    name = f"rt_test_{uuid.uuid4().hex[:12]}"
    admin = _admin_engine(server_url)
    with admin.connect() as connection:
        connection.execute(text(f"CREATE DATABASE {name}"))
    try:
        yield server_url.set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        admin.dispose()


@pytest.fixture
def empty_database_url(server_url: URL) -> Iterator[str]:
    """A new database with nothing in it (migration tests)."""
    with _temporary_database(server_url) as url:
        yield url


@pytest.fixture(scope="session")
def database_url(server_url: URL) -> Iterator[str]:
    """One migrated database for the whole test session."""
    with _temporary_database(server_url) as url:
        command.upgrade(alembic_config(url), "head")
        yield url


@pytest.fixture
def make_settings(database_url: str) -> Callable[..., Settings]:
    def make(**overrides: object) -> Settings:
        values: dict[str, object] = {
            "env": "test",
            "database_url": database_url,
            "session_secret": "x" * 32,
            "approval_hmac_key": "y" * 32,
            "job_poll_interval_s": 0.02,
            "job_max_attempts": 3,
        }
        return Settings(**(values | overrides))

    return make


@pytest.fixture
def settings(make_settings: Callable[..., Settings]) -> Settings:
    return make_settings()


@pytest.fixture
def sessions(settings: Settings) -> Iterator[SessionFactory]:
    """Session factory on the migrated database; tables are emptied afterwards."""
    engine = make_engine(settings, pool_size=10)
    yield make_session_factory(engine)
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    engine.dispose()
