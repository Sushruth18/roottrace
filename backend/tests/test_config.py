"""Settings and the local-database .env helper. No database needed."""

from __future__ import annotations

import logging
import os
import subprocess

import pytest
from pydantic import ValidationError

from app.config import REPO_ROOT, Settings
from app.db import devdb


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("RT_"):
            monkeypatch.delenv(name)


def load(**overrides) -> Settings:
    return Settings(_env_file=None, **overrides)


def test_defaults():
    settings = load()
    assert (settings.env, settings.api_port) == ("dev", 8000)
    assert settings.cors_origins == ["http://localhost:5173"]
    assert settings.telemetry_source == "live"
    assert settings.bundle_dir == REPO_ROOT / "eval" / "bundles"
    assert (settings.group_window_s, settings.group_max_hops) == (300, 2)
    assert settings.auto_investigate is False
    assert (settings.poll_alerts_enabled, settings.poll_alerts_every_s) == (True, 10)
    assert settings.approval_ttl_seconds == 600
    assert settings.alert_default_severity == "warning"


def test_dev_generates_secrets_with_a_warning(caplog):
    with caplog.at_level(logging.WARNING, logger="app.config"):
        first, second = load(), load()
    assert "RT_SESSION_SECRET is not set" in caplog.text
    assert "RT_APPROVAL_HMAC_KEY is not set" in caplog.text
    value = first.approval_hmac_key.get_secret_value()
    assert value != second.approval_hmac_key.get_secret_value()
    assert value not in caplog.text and value not in repr(first)


def test_prod_requires_secrets():
    with pytest.raises(ValidationError, match="RT_SESSION_SECRET is required"):
        load(env="prod")
    load(env="prod", session_secret="a" * 32, approval_hmac_key="b" * 32)


def test_environment_variables(monkeypatch):
    monkeypatch.setenv("RT_CORS_ORIGINS", "http://a.test, http://b.test")
    monkeypatch.setenv("RT_TELEMETRY_SOURCE", "bundle:r-20261204-001")
    monkeypatch.setenv("RT_API_PORT", "")  # empty means unset
    settings = load()
    assert settings.cors_origins == ["http://a.test", "http://b.test"]
    assert settings.telemetry_source == "bundle:r-20261204-001"
    assert settings.api_port == 8000


@pytest.mark.parametrize(
    "overrides",
    [
        {"database_url": "postgresql://u:hunter2@h/db"},
        {"telemetry_source": "bundle:../x"},
        {"telemetry_source": "replay"},
        {"cors_origins": "*"},
        {"group_window_s": 0},
        {"group_max_hops": -1},
        {"poll_alerts_every_s": 0},
        {"alert_default_severity": "page"},
        {"bundle_dir": "eval/ground_truth"},
        {"bundle_dir": "eval/bundles/../ground_truth"},
    ],
)
def test_invalid_values_are_rejected_without_echoing_them(overrides):
    with pytest.raises(ValidationError) as error:
        load(**overrides)
    assert "hunter2" not in str(error.value)


@pytest.fixture
def env_dir(tmp_path, monkeypatch):
    (tmp_path / ".env.example").write_text(
        "# comment\nOTHER=1\nRT_DB_PASSWORD=\nRT_DATABASE_URL=\n"
    )
    monkeypatch.setattr(devdb, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(devdb, "ENV_FILE", tmp_path / ".env")
    ignored = subprocess.CompletedProcess(args=[], returncode=0)
    monkeypatch.setattr(devdb.subprocess, "run", lambda *a, **k: ignored)
    return tmp_path


def test_env_file_is_created_with_a_random_password(env_dir, capsys):
    password, url = devdb.ensure_env()
    text = (env_dir / ".env").read_text()
    assert len(password) >= 32 and password in url
    assert f"RT_DB_PASSWORD={password}\n" in text and "OTHER=1\n" in text
    assert password not in capsys.readouterr().out
    assert (env_dir / ".env").stat().st_mode & 0o077 == 0
    assert devdb.ensure_env() == (password, url)  # stable on rerun


def test_existing_env_file_is_only_appended_to(env_dir):
    (env_dir / ".env").write_text("GEMINI_API_KEY=keep-me\n")
    devdb.ensure_env()
    lines = (env_dir / ".env").read_text().splitlines()
    assert lines[0] == "GEMINI_API_KEY=keep-me"
    assert [line.split("=")[0] for line in lines[1:]] == [
        "RT_DB_PASSWORD",
        "RT_DATABASE_URL",
    ]
