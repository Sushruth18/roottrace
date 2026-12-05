"""API skeleton."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import __version__
from app.config import Settings
from app.db.models import Job
from app.main import create_app


@pytest.fixture
def client(make_settings: Callable[..., Settings], sessions):
    with TestClient(create_app(make_settings(env="dev"))) as test_client:
        yield test_client


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {
        "db": "ok",
        "prometheus": "unchecked",
        "loki": "unchecked",
        "jaeger": "unchecked",
        "k8s": "unchecked",
        "telemetry_source": "live",
        "gemini_circuit": "closed",
        "version": __version__,
    }


def test_health_reports_an_unreachable_database():
    settings = Settings(
        env="test",
        database_url="postgresql+psycopg://nobody@127.0.0.1:1/none",
        session_secret="x" * 32,
        approval_hmac_key="y" * 32,
    )
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["db"] == "error"


def test_noop_endpoint_enqueues_a_job(client, sessions):
    response = client.post("/api/internal/jobs/noop")
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    with sessions() as session:
        job = session.scalars(select(Job)).one()
    assert (job.id, job.kind) == (response.json()["job_id"], "noop")


@pytest.mark.parametrize("env", ["test", "prod"])
def test_noop_endpoint_exists_in_dev_only(make_settings, env):
    with TestClient(create_app(make_settings(env=env))) as client:
        response = client.post("/api/internal/jobs/noop")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_errors_are_json(client):
    assert client.get("/api/nothing").json() == {
        "error": {"code": "not_found", "message": "Not Found"}
    }
    response = client.delete("/api/health")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"


def test_unhandled_error_hides_details(make_settings):
    app = create_app(make_settings())
    router = APIRouter()

    @router.get("/api/explode")
    def explode(number: int = 0):
        raise RuntimeError("internal detail that must not leak")

    app.include_router(router)
    with TestClient(app) as client:
        response = client.get(
            "/api/explode", headers={"Origin": "http://localhost:5173"}
        )
        invalid = client.get("/api/explode?number=abc")

    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "internal_error", "message": "internal server error"}
    }
    assert "detail" not in response.text and "Traceback" not in response.text
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"


def test_cors_allows_only_configured_origins(client):
    def preflight(origin: str):
        return client.options(
            "/api/health",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
        )

    allowed = preflight("http://localhost:5173")
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in preflight("http://evil.test").headers
