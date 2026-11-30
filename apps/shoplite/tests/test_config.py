import pytest
from pydantic import ValidationError

from shoplite.config import DEFAULT_VERSIONS, Settings
from shoplite.db import DB_SERVICES, create_pool


@pytest.mark.parametrize("service", DEFAULT_VERSIONS)
def test_defaults_per_service(monkeypatch, service):
    monkeypatch.setenv("SERVICE_NAME", service)
    settings = Settings()
    assert settings.service_version == DEFAULT_VERSIONS[service]
    assert settings.db_user == f"shoplite_{service}"
    assert (settings.port, settings.admin_port) == (8000, 9000)
    assert settings.gateway_downstream_timeout_ms == 2000
    assert settings.payment_timeout_ms == 1500
    assert settings.inventory_pool_size == 3
    assert settings.state_dir == "/var/run/shoplite"
    assert settings.pod  # hostname fallback


def test_environment_overrides(monkeypatch):
    monkeypatch.setenv("SERVICE_NAME", "payment")
    monkeypatch.setenv("SERVICE_VERSION", "1.5.0")
    monkeypatch.setenv("POD_NAME", "payment-abc")
    monkeypatch.setenv("DB_PASSWORD", "s3cret")
    settings = Settings()
    assert settings.service_version == "1.5.0"
    assert settings.pod == "payment-abc"
    assert "s3cret" not in repr(settings)


def test_empty_variable_means_default(monkeypatch):
    monkeypatch.setenv("SERVICE_NAME", "catalog")
    monkeypatch.setenv("SERVICE_VERSION", "")
    assert Settings().service_version == "2.3.0"


@pytest.mark.parametrize("env", [{}, {"SERVICE_NAME": "billing"}])
def test_service_name_is_required_and_known(monkeypatch, env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("service", DEFAULT_VERSIONS)
def test_only_database_services_get_a_pool(service):
    pool = create_pool(Settings(service_name=service))
    if service not in DB_SERVICES:
        assert pool is None
    else:
        assert pool.max_size == (3 if service == "inventory" else 5)
