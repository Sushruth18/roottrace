import logging

import pytest
from fastapi.testclient import TestClient

from shoplite.admin import create_admin_app
from shoplite.config import DEFAULT_VERSIONS, Settings
from shoplite.db import DB_SERVICES
from shoplite.main import create_app


def settings_for(service: str) -> Settings:
    # Port 1: nothing listens there, so the database is unreachable.
    return Settings(service_name=service, db_host="127.0.0.1", db_port=1, db_pool_timeout_ms=200)


def access_records(caplog):
    return [record for record in caplog.records if record.name == "shoplite.access"]


@pytest.mark.parametrize("service", DEFAULT_VERSIONS)
def test_every_service_boots(service):
    with TestClient(create_app(settings_for(service))) as client:
        assert client.get("/healthz").status_code == 200
        ready = client.get("/readyz")
    if service in DB_SERVICES:
        assert ready.status_code == 503
        assert ready.json() == {"detail": "database unavailable"}
    else:
        assert ready.status_code == 200


def test_access_log_on_main_app(caplog):
    caplog.set_level(logging.INFO)
    with TestClient(create_app(settings_for("auth"))) as client:
        client.get("/healthz?token=abc")
    (record,) = access_records(caplog)
    assert (record.method, record.path, record.status) == ("GET", "/healthz", 200)
    assert record.duration_ms >= 0


def test_access_log_records_unhandled_errors(caplog):
    caplog.set_level(logging.INFO)
    app = create_app(settings_for("auth"))

    @app.get("/broken")
    def broken():
        raise RuntimeError("unexpected")

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/broken").status_code == 500
    (record,) = access_records(caplog)
    assert record.status == 500


def test_no_access_log_on_admin_app(caplog):
    caplog.set_level(logging.INFO)
    with TestClient(create_admin_app(settings_for("auth"))) as client:
        assert client.get("/anything").status_code == 404
    assert access_records(caplog) == []
