"""GeminiSettings.from_env() reads the repo-root .env (the environment wins). No network."""

import os

import pytest

from app.ai import llm_config
from app.ai.llm_config import GeminiConfigError, GeminiSettings

FAKE_KEY = "fake-key-for-tests-only"
VARS = ("GEMINI_API_KEY", "RT_MODEL_INVESTIGATE", "RT_MODEL_LIGHT")


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text(
        f"GEMINI_API_KEY={FAKE_KEY}\n"
        "RT_MODEL_INVESTIGATE=model-big\n"
        "RT_MODEL_LIGHT=model-small\n"
        "RT_GEMINI_TIMEOUT_MS=\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(llm_config, "ENV_FILE", path)
    for name in VARS:
        monkeypatch.delenv(name, raising=False)
    return path


def test_reads_dotenv_without_touching_environ(env_file):
    settings = GeminiSettings.from_env()
    assert settings.api_key == FAKE_KEY
    assert settings.model_investigate == "model-big"
    assert settings.model_light == "model-small"
    assert settings.timeout_ms == 30_000  # empty value in .env counts as unset
    assert FAKE_KEY not in repr(settings)
    assert "GEMINI_API_KEY" not in os.environ


def test_environment_wins_over_dotenv(env_file, monkeypatch):
    monkeypatch.setenv("RT_MODEL_LIGHT", "from-env")
    assert GeminiSettings.from_env().model_light == "from-env"


def test_explicit_mapping_ignores_dotenv(env_file):
    with pytest.raises(GeminiConfigError, match="RT_MODEL_INVESTIGATE is not set"):
        GeminiSettings.from_env({})


def test_missing_dotenv_is_fine(tmp_path, monkeypatch):
    monkeypatch.setattr(llm_config, "ENV_FILE", tmp_path / "absent.env")
    for name in VARS:
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(GeminiConfigError) as info:
        GeminiSettings.from_env()
    assert FAKE_KEY not in str(info.value)
