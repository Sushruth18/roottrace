import pytest

from shoplite.config import Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Keep the developer's shell from leaking settings into tests."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
