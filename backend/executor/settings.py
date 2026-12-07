"""The executor's two settings, from RT_* variables and the repo-root `.env`.

Separate from app.config.Settings on purpose: that one fills a missing HMAC key with a
random value per process, and the executor must refuse to run without the real one.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.config import ENV_FILE, REPO_ROOT


class ExecutorSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RT_",
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    approval_hmac_key: SecretStr | None = None
    # The roottrace-executor identity (make rbac-up / rbac-tokens). Never the reader's.
    executor_kubeconfig: Path = Path("secrets/roottrace-executor.kubeconfig")

    @field_validator("executor_kubeconfig")
    @classmethod
    def _resolve(cls, value: Path) -> Path:
        value = value.expanduser()
        return (value if value.is_absolute() else REPO_ROOT / value).resolve()
