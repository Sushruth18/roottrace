"""Backend settings, read from RT_* environment variables and the repo-root `.env`.

Only non-AI settings live here. Model IDs, the Gemini API key, rate limits and
budgets are TG's: see `backend/app/ai/llm_config.py`. Do not add them here.

Never add a setting that points at `eval/ground_truth/`: RootTrace must not be
able to read it.
"""

from __future__ import annotations

import logging
import re
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
ENV_FILE = REPO_ROOT / ".env"

_TELEMETRY_SOURCE_RE = re.compile(r"live|bundle:[A-Za-z0-9][A-Za-z0-9._-]*")


class Settings(BaseSettings):
    """All fields map to `RT_<NAME>`; empty values count as unset."""

    model_config = SettingsConfigDict(
        env_prefix="RT_",
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",  # .env also holds keys that belong to other modules
        # Validation errors must not echo values: some of them are secrets.
        hide_input_in_errors=True,
    )

    env: Literal["dev", "test", "prod"] = "dev"

    # Secret because the URL carries the password. `make rt-db` writes it to .env.
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://roottrace@localhost:5434/roottrace"
    )

    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)  # the Vite proxy target
    # Comma-separated in the environment, e.g. "http://a:5173,http://b:5173".
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]

    prometheus_url: str = "http://localhost:9090"
    loki_url: str = "http://localhost:3100"
    jaeger_url: str = "http://localhost:16686"

    # "live" or "bundle:<run_id>" (replay of a frozen bundle).
    telemetry_source: str = "live"
    # Relative paths are taken from the repo root.
    bundle_dir: Path = Path("eval/bundles")

    # Kubernetes, read with the roottrace-reader identity (deploy/rbac/, make rbac-up).
    # Token-based kubeconfig; relative paths are taken from the repo root.
    k8s_kubeconfig: Path = Path("secrets/roottrace-reader.kubeconfig")
    k8s_namespace: str = "shop"
    # Per-request timeout for Prometheus, Loki, Jaeger and the Kubernetes API.
    telemetry_timeout_s: float = Field(default=10.0, gt=0, le=120)

    # The change watcher (python -m app.ingest.change_watcher), its own process.
    watch_namespace: str = "shop"
    # The API server closes each watch after this many seconds; the watcher reconnects.
    watch_timeout_s: int = Field(default=300, ge=5, le=3600)

    # Required in prod. In dev/test a random value is generated per process, so two
    # processes do NOT share it: set both in .env once the executor verifies tokens.
    session_secret: SecretStr | None = None
    approval_hmac_key: SecretStr | None = None
    approval_ttl_seconds: int = Field(default=600, gt=0)
    # Local demos only: lets the development identity (app/api/deps.py, not a login)
    # approve and reject code fixes. Approving runs drafted code in Docker.
    code_fix_dev_approval: bool = False

    # Job loop (app/workers). A handler must finish within job_lock_timeout_s,
    # otherwise the job is treated as abandoned and run again.
    job_poll_interval_s: float = Field(default=1.0, gt=0)
    job_lock_timeout_s: float = Field(default=300.0, gt=0)
    job_max_attempts: int = Field(default=3, ge=1)
    job_backoff_base_s: float = Field(default=2.0, ge=0)
    job_backoff_max_s: float = Field(default=60.0, ge=0)

    # Alert grouping (app/ingest/alerts.py): a new alert joins an unresolved incident
    # that received an alert within the window and has a service within this many hops.
    group_window_s: float = Field(default=300.0, gt=0)
    group_max_hops: int = Field(default=2, ge=0)
    # Enqueue "investigate" jobs from alert intake. Off until the handler exists.
    auto_investigate: bool = False

    # The worker's recurring "poll_alerts" job (app/ingest/alert_poller.py).
    poll_alerts_enabled: bool = True
    poll_alerts_every_s: float = Field(default=10.0, gt=0)
    # The worker's recurring "health_check" job (app/workers/handlers.py).
    health_check_enabled: bool = True
    health_check_every_s: float = Field(default=15.0, gt=0)
    # For a Prometheus alert whose severity label is missing or not one of these.
    alert_default_severity: Literal["info", "warning", "critical"] = "warning"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            value = [item.strip() for item in value.split(",") if item.strip()]
        if isinstance(value, list) and "*" in value:
            # The API allows credentials, so every origin must be listed.
            raise ValueError("RT_CORS_ORIGINS must list origins, not '*'")
        return value

    @field_validator("database_url")
    @classmethod
    def _require_psycopg(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith("postgresql+psycopg://"):
            raise ValueError("RT_DATABASE_URL must start with postgresql+psycopg://")
        return value

    @field_validator("telemetry_source")
    @classmethod
    def _check_telemetry_source(cls, value: str) -> str:
        if not _TELEMETRY_SOURCE_RE.fullmatch(value):
            raise ValueError("RT_TELEMETRY_SOURCE must be 'live' or 'bundle:<run_id>'")
        return value

    @field_validator("bundle_dir")
    @classmethod
    def _resolve_bundle_dir(cls, value: Path) -> Path:
        resolved = (value if value.is_absolute() else REPO_ROOT / value).resolve()
        if "ground_truth" in resolved.parts:
            raise ValueError("RT_BUNDLE_DIR must not point into ground truth")
        return resolved

    @field_validator("k8s_kubeconfig")
    @classmethod
    def _resolve_kubeconfig(cls, value: Path) -> Path:
        value = value.expanduser()
        return (value if value.is_absolute() else REPO_ROOT / value).resolve()

    @model_validator(mode="after")
    def _fill_secrets(self) -> Settings:
        for name in ("session_secret", "approval_hmac_key"):
            if getattr(self, name) is not None:
                continue
            variable = f"RT_{name.upper()}"
            if self.env == "prod":
                raise ValueError(f"{variable} is required when RT_ENV=prod")
            logger.warning(
                "%s is not set; using a random value for this process only", variable
            )
            setattr(self, name, SecretStr(secrets.token_hex(32)))
        return self


@lru_cache
def get_settings() -> Settings:
    """Process-wide settings. Tests call `get_settings.cache_clear()`."""
    return Settings()
