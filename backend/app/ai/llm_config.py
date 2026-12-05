"""Gemini settings from the environment, plus per-model limits and prices (TOML).

GeminiSettings.from_env() with no argument reads os.environ plus the repo-root .env
(the environment wins, as in app/config.py). The .env values are read into a dict;
os.environ is not changed. Nothing here logs a value.

No Google GenAI SDK import here; only gemini_client.py imports it.
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

AI_DIR = Path(__file__).resolve().parent
REPO_ROOT = AI_DIR.parents[2]
LIMITS_PATH = AI_DIR / "limits.toml"
PRICES_PATH = AI_DIR / "prices.toml"
DEFAULT_CALL_LOG = REPO_ROOT / ".cache" / "llm_calls.jsonl"
ENV_FILE = REPO_ROOT / ".env"


class GeminiConfigError(RuntimeError):
    """Missing or invalid Gemini configuration. Messages never contain the API key."""


@dataclass(frozen=True)
class ModelLimits:
    rpm: int
    rpd: int
    demo_reserve: int


@dataclass(frozen=True)
class ModelPrice:
    input_usd_per_mtok: float | None
    output_usd_per_mtok: float | None


@dataclass(frozen=True)
class GeminiSettings:
    """Gemini client settings. The API key is excluded from repr."""

    api_key: str = field(repr=False)
    model_investigate: str
    model_light: str
    timeout_ms: int = 30_000
    max_output_tokens: int = 4096
    thinking_level: str = "low"  # gemini-3.8-flash rejects "minimal"
    call_log_path: Path = DEFAULT_CALL_LOG
    # One call on model_light when the primary model is unavailable (investigator).
    fallback_enabled: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> GeminiSettings:
        if env is None:
            env = {**_dotenv(ENV_FILE), **os.environ}

        def required(name: str) -> str:
            value = env.get(name, "").strip()
            if not value:
                raise GeminiConfigError(f"{name} is not set")
            return value

        def positive_int(name: str, default: int) -> int:
            raw = env.get(name, "").strip()
            if not raw:
                return default
            try:
                value = int(raw)
            except ValueError:
                raise GeminiConfigError(f"{name} must be an integer") from None
            if value <= 0:
                raise GeminiConfigError(f"{name} must be positive")
            return value

        log_path = env.get("RT_LLM_CALL_LOG", "").strip()
        return cls(
            api_key=env.get("GEMINI_API_KEY", "").strip(),
            model_investigate=required("RT_MODEL_INVESTIGATE"),
            model_light=required("RT_MODEL_LIGHT"),
            timeout_ms=positive_int("RT_GEMINI_TIMEOUT_MS", 30_000),
            max_output_tokens=positive_int("RT_GEMINI_MAX_OUTPUT_TOKENS", 4096),
            thinking_level=env.get("RT_GEMINI_THINKING_LEVEL", "").strip().lower()
            or "low",
            call_log_path=Path(log_path) if log_path else DEFAULT_CALL_LOG,
            fallback_enabled=env.get("RT_GEMINI_FALLBACK", "").strip().lower()
            == "true",
        )

    def model_for(self, role: str) -> str:
        if role == "investigate":
            return self.model_investigate
        if role == "light":
            return self.model_light
        raise GeminiConfigError(
            f"unknown model role {role!r} (use 'investigate' or 'light')"
        )


def _dotenv(path: Path) -> dict[str, str]:
    """Non-empty values from a .env file; {} if it is missing. Never logs values."""
    if not path.is_file():
        return {}
    return {k: v for k, v in dotenv_values(path).items() if v}


def _read_toml(path: Path) -> dict:
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as err:
        raise GeminiConfigError(
            f"cannot read {path.name}: {type(err).__name__}"
        ) from None


def load_limits(path: Path = LIMITS_PATH) -> dict[str, ModelLimits]:
    limits: dict[str, ModelLimits] = {}
    for model, table in _read_toml(path).items():
        try:
            entry = ModelLimits(
                rpm=int(table["rpm"]),
                rpd=int(table["rpd"]),
                demo_reserve=int(table["demo_reserve"]),
            )
        except (KeyError, TypeError, ValueError):
            raise GeminiConfigError(
                f"{path.name}: {model} needs integer rpm, rpd and demo_reserve"
            ) from None
        if entry.rpm <= 0 or entry.rpd <= 0 or not 0 <= entry.demo_reserve < entry.rpd:
            raise GeminiConfigError(
                f"{path.name}: {model} needs rpm > 0, rpd > 0, 0 <= demo_reserve < rpd"
            )
        limits[model] = entry
    return limits


def limits_for(model: str, limits: Mapping[str, ModelLimits]) -> ModelLimits:
    try:
        return limits[model]
    except KeyError:
        raise GeminiConfigError(
            f"no rate limits for model {model!r}; add it to backend/app/ai/limits.toml"
        ) from None


def _price(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise GeminiConfigError(f"price {value!r} is not a number") from None


def load_prices(path: Path = PRICES_PATH) -> dict[str, ModelPrice]:
    return {
        model: ModelPrice(
            input_usd_per_mtok=_price(table.get("input_usd_per_mtok")),
            output_usd_per_mtok=_price(table.get("output_usd_per_mtok")),
        )
        for model, table in _read_toml(path).items()
    }
