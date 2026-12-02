"""Engine, session factory and the FastAPI session dependency.

Sessions never commit by themselves: the caller commits, so that for example an
enqueued job and the rows it refers to become visible together.
"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings

SessionFactory = sessionmaker[Session]


def make_engine(settings: Settings | None = None, *, pool_size: int = 5) -> Engine:
    """Create an engine. No connection is opened until it is first used."""
    settings = settings or get_settings()
    return create_engine(
        settings.database_url.get_secret_value(),
        pool_size=pool_size,
        pool_pre_ping=True,
        # Keep bound values (job payloads, labels) out of error messages and logs.
        hide_parameters=True,
        connect_args={"connect_timeout": 5, "options": "-c timezone=utc"},
    )


def make_session_factory(engine: Engine) -> SessionFactory:
    # expire_on_commit=False: objects stay readable after commit.
    return sessionmaker(engine, expire_on_commit=False)


def get_session(request: Request) -> Iterator[Session]:
    """FastAPI dependency. The factory is put on `app.state` by `create_app()`."""
    factory: SessionFactory = request.app.state.session_factory
    with factory() as session:
        yield session
