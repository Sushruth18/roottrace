"""API skeleton."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import __version__
from app.config import Settings
from app.db.models import Job
from app.main import create_app
from app.workers.handlers import Registry, health_check_handler
from app.workers.loop import claim_job, ensure_recurring, run_job


@pytest.fixture
def client(make_settings: Callable[..., Settings], sessions):
    with TestClient(create_app(make_settings(env="dev"))) as test_client:
        yield test_client


def _insert_job(
    sessions,
    *,
    kind: str,
    status: str = "done",
    payload: dict | None = None,
    finished_at: datetime | None = None,
) -> None:
    with sessions.begin() as session:
        session.add(
            Job(
                kind=kind,
                payload=payload or {},
                status=status,
                max_attempts=3,
                finished_at=finished_at,
            )
        )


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
        "gemini_circuit": "unknown",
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
    assert response.json() == {
        "db": "error",
        "prometheus": "unchecked",
        "loki": "unchecked",
        "jaeger": "unchecked",
        "k8s": "unchecked",
        "telemetry_source": "live",
        "gemini_circuit": "unknown",
        "version": __version__,
    }


def test_health_reads_latest_worker_health_check_report(client, sessions):
    now = datetime.now(UTC)
    _insert_job(
        sessions,
        kind="health_check",
        payload={
            "prometheus": "unreachable",
            "loki": "ok",
            "jaeger": "ok",
            "k8s": "ok",
            "gemini_circuit": "closed",
        },
        finished_at=now - timedelta(seconds=20),
    )
    _insert_job(
        sessions,
        kind="health_check",
        payload={
            "prometheus": "ok",
            "loki": "unreachable",
            "jaeger": "ok",
            "k8s": "unreachable",
            "gemini_circuit": "open",
        },
        finished_at=now - timedelta(seconds=2),
    )

    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {
        "db": "ok",
        "prometheus": "ok",
        "loki": "unreachable",
        "jaeger": "ok",
        "k8s": "unreachable",
        "telemetry_source": "live",
        "gemini_circuit": "open",
        "version": __version__,
    }


def test_health_prefers_health_check_over_poll_alerts_and_falls_back(client, sessions):
    now = datetime.now(UTC)
    _insert_job(
        sessions,
        kind="poll_alerts",
        payload={"prometheus": "unreachable"},
        finished_at=now - timedelta(seconds=5),
    )

    fallback = client.get("/api/health").json()
    assert fallback["prometheus"] == "unreachable"
    assert fallback["loki"] == "unchecked"
    assert fallback["jaeger"] == "unchecked"
    assert fallback["k8s"] == "unchecked"
    assert fallback["gemini_circuit"] == "unknown"

    _insert_job(
        sessions,
        kind="health_check",
        payload={
            "prometheus": "ok",
            "loki": "ok",
            "jaeger": "unreachable",
            "k8s": "ok",
            "gemini_circuit": "closed",
        },
        finished_at=now - timedelta(seconds=1),
    )

    preferred = client.get("/api/health").json()
    assert preferred["prometheus"] == "ok"
    assert preferred["loki"] == "ok"
    assert preferred["jaeger"] == "unreachable"
    assert preferred["k8s"] == "ok"
    assert preferred["gemini_circuit"] == "closed"


def test_health_ignores_stale_and_failed_worker_reports(client, sessions):
    now = datetime.now(UTC)
    _insert_job(
        sessions,
        kind="health_check",
        status="done",
        payload={
            "prometheus": "ok",
            "loki": "ok",
            "jaeger": "ok",
            "k8s": "ok",
            "gemini_circuit": "closed",
        },
        finished_at=now - timedelta(seconds=120),
    )
    _insert_job(
        sessions,
        kind="health_check",
        status="failed",
        payload={
            "prometheus": "ok",
            "loki": "ok",
            "jaeger": "ok",
            "k8s": "ok",
            "gemini_circuit": "closed",
        },
        finished_at=now - timedelta(seconds=1),
    )

    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {
        "db": "ok",
        "prometheus": "unchecked",
        "loki": "unchecked",
        "jaeger": "unchecked",
        "k8s": "unchecked",
        "telemetry_source": "live",
        "gemini_circuit": "unknown",
        "version": __version__,
    }


def test_health_worker_handler_live_mode_maps_telemetry_and_circuit(
    sessions, make_settings
):
    class FakeLiveSource:
        mode = "live"

        def __init__(self) -> None:
            self.closed = False

        def health(self) -> dict[str, str]:
            return {
                "prometheus": "available",
                "loki": "unreachable",
                "jaeger": "available",
                "kubernetes": "unreachable",
            }

        def close(self) -> None:
            self.closed = True

    settings = make_settings(env="dev", health_check_every_s=15.0)
    fake_source = FakeLiveSource()
    registry = Registry()
    registry.add(
        "health_check",
        health_check_handler(
            settings,
            source_factory=lambda _: fake_source,
            circuit_state_fn=lambda: {"state": "half_open", "open_until": None},
        ),
        every_s=settings.health_check_every_s,
    )

    ensure_recurring(sessions, registry, settings)
    claimed = claim_job(sessions, "test:w1")
    assert claimed is not None
    run_job(sessions, claimed, settings, registry)

    assert fake_source.closed is True
    with sessions() as session:
        all_jobs = list(session.scalars(select(Job).order_by(Job.id)))
    assert len(all_jobs) == 2
    done, queued = all_jobs
    assert done.status == "done"
    assert done.payload == {
        "prometheus": "ok",
        "loki": "unreachable",
        "jaeger": "ok",
        "k8s": "unreachable",
        "gemini_circuit": "half_open",
    }
    assert (queued.status, queued.dedupe_key) == ("queued", "recurring:health_check")

    with TestClient(create_app(settings)) as test_client:
        response = test_client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {
        "db": "ok",
        "prometheus": "ok",
        "loki": "unreachable",
        "jaeger": "ok",
        "k8s": "unreachable",
        "telemetry_source": "live",
        "gemini_circuit": "half_open",
        "version": __version__,
    }


def test_health_worker_handler_bundle_mode_leaves_telemetry_unchecked(
    sessions, make_settings
):
    def fail_if_called(_settings: Settings):
        raise AssertionError("live telemetry source must not be called in bundle mode")

    settings = make_settings(env="dev", telemetry_source="bundle:demo-run")
    registry = Registry()
    registry.add(
        "health_check",
        health_check_handler(
            settings,
            source_factory=fail_if_called,
            circuit_state_fn=lambda: {
                "state": "open",
                "open_until": "2026-12-07T00:05:00Z",
            },
        ),
        every_s=settings.health_check_every_s,
    )

    ensure_recurring(sessions, registry, settings)
    claimed = claim_job(sessions, "test:w1")
    assert claimed is not None
    run_job(sessions, claimed, settings, registry)

    with TestClient(create_app(settings)) as test_client:
        response = test_client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {
        "db": "ok",
        "prometheus": "unchecked",
        "loki": "unchecked",
        "jaeger": "unchecked",
        "k8s": "unchecked",
        "telemetry_source": "bundle:demo-run",
        "gemini_circuit": "open",
        "version": __version__,
    }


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
