"""Fakes shared by the eval tests. Only the dev bundle is ever read."""

import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from app.ai.gemini_client import APIError, TransportResult
from app.ai.llm_config import GeminiSettings
from app.telemetry.models import LogEntry

DEV_RUN = "r-20261204-001"
ROOT = Path(__file__).resolve().parents[2]
DEV_BUNDLE = ROOT / "eval" / "bundles" / f"{DEV_RUN}.json.gz"
T0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)

ANSWER = json.loads(
    (ROOT / "backend/app/ai/fixtures/s7_example_answer.json").read_text("utf-8")
)


def settings(tmp_path: Path) -> GeminiSettings:
    return GeminiSettings(
        api_key="test",
        model_investigate="gemini-3.6-flash",
        model_light="gemini-3.5-flash-lite",
        call_log_path=tmp_path / "calls.jsonl",
    )


class Transport:
    """One script entry per request: an HTTP code, "bad", "timeout", "reset" (the
    connection fails), or an answer (default)."""

    def __init__(self, *script) -> None:
        self.script = list(script)
        self.requests = []

    def send(self, request):
        self.requests.append(request)
        step = self.script.pop(0) if self.script else None
        if isinstance(step, int):
            raise APIError(step, {"error": {"code": step, "message": "no"}})
        if step == "timeout":
            raise httpx.TimeoutException("slow")
        if step == "reset":
            raise httpx.ConnectError("reset")
        text = "not json" if step == "bad" else json.dumps(step or ANSWER)
        return TransportResult(text, "STOP", 5000, 700, 100)


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def copies_of_the_dev_bundle(folder: Path, *run_ids: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for run_id in run_ids:
        shutil.copyfile(DEV_BUNDLE, folder / f"{run_id}.json.gz")
    return folder


def entry(second: int, message: str, **fields) -> LogEntry:
    at = T0 + timedelta(seconds=second)
    line = {"ts": at.isoformat(), "level": "ERROR", "message": message, **fields}
    return LogEntry(ts=at, labels={}, line=json.dumps(line))
