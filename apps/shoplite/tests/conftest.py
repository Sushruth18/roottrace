import contextlib
import os

import pytest
from fastapi.testclient import TestClient

from shoplite import main, runtime_state
from shoplite.config import Settings
from shoplite.db import DB_SERVICES

# The image and run_local.py set this; tests need it before the first app is instrumented.
os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "http")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Keep the developer's shell from leaking settings into tests."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


@pytest.fixture(autouse=True)
def fresh_runtime_state():
    runtime_state.reset()
    yield
    runtime_state.reset()


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows
        self.rowcount = len(rows)

    async def fetchone(self):
        return self.rows[0] if self.rows else None

    async def fetchall(self):
        return self.rows


class FakePool:
    """Stands in for the pool and its connections. `respond(sql, params)` returns rows."""

    max_size = 3

    def __init__(self, respond):
        self.respond = respond
        self.statements = []  # (sql with collapsed whitespace, params)

    async def open(self, wait=False):
        pass

    async def close(self):
        pass

    def get_stats(self):
        return {"pool_size": 3, "requests_waiting": 1}

    @contextlib.asynccontextmanager
    async def connection(self):
        yield self

    async def execute(self, sql, params=None):
        sql = " ".join(sql.split())
        self.statements.append((sql, params))
        return FakeCursor(self.respond(sql, params))


@pytest.fixture
def start(monkeypatch):
    """start(service, respond) -> (client, pool): a running app with a stubbed database."""
    clients = []

    def _start(service, respond=lambda sql, params: []):
        pool = FakePool(respond) if service in DB_SERVICES else None
        monkeypatch.setattr(main, "create_pool", lambda settings: pool)
        client = TestClient(main.create_app(Settings(service_name=service)))
        client.__enter__()
        clients.append(client)
        return client, pool

    yield _start
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def errors(caplog):
    """errors() -> the ERROR records logged so far."""
    return lambda: [record for record in caplog.records if record.levelname == "ERROR"]
