"""LLM call records: one per HTTP attempt to Gemini, plus blocked calls.

Records hold counts, codes and timings: never the API key, prompt or response text.
The one text kept is the start of an API error message, redacted, in the JSONL log
only (FailedCall). Messages of other exceptions are never kept.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import ClassVar, Literal, Protocol

from app.ai.llm_config import REPO_ROOT, GeminiConfigError, ModelPrice

Purpose = Literal["investigate", "followup", "report", "baseline_b1"]
CallStatus = Literal[
    "ok",
    "http_error",
    "timeout",
    "transport_error",
    "invalid_output",
    "blocked_circuit",
    "blocked_quota",
]

# Statuses for which an HTTP request was actually sent. Only these count toward
# the daily cap; blocked_circuit and blocked_quota never reached Gemini.
SENT_STATUSES: frozenset[str] = frozenset(
    {"ok", "http_error", "timeout", "transport_error", "invalid_output"}
)


@dataclass(frozen=True)
class LlmCall:
    id: str
    investigation_id: str | None
    purpose: Purpose
    model: str
    attempt: int
    status: CallStatus
    http_code: int | None
    latency_ms: int | None
    input_tokens: int | None
    output_tokens: int | None
    thinking_tokens: int | None
    est_cost_usd: float | None
    pack_bytes: int
    created_at: datetime  # UTC
    # Not a field: every field here is a column of llm_calls (see InjectedCall).
    injected: ClassVar[bool] = False

    def to_json_dict(self) -> dict:
        data = asdict(self)
        data["created_at"] = self.created_at.isoformat()
        return data


class InjectedCall(LlmCall):
    """A forced failure (faults.py): nothing reached Gemini."""

    injected: ClassVar[bool] = True


@dataclass(frozen=True)
class FailedCall(LlmCall):
    """An error the API explained. A subclass, so that the message reaches the JSONL
    log and is not a column of llm_calls."""

    error_message: str  # redacted and cut by the client


class LlmCallSink(Protocol):
    def record(self, call: LlmCall) -> None: ...

    def count_attempts(self, model: str, since: datetime) -> int:
        """Attempts for `model` at or after `since` that sent an HTTP request.

        Counts ok, http_error, timeout, transport_error and invalid_output
        (SENT_STATUSES). Blocked records (blocked_circuit, blocked_quota) are
        excluded: they never reached Gemini.
        """
        ...


def estimate_cost(
    price: ModelPrice | None,
    input_tokens: int | None,
    output_tokens: int | None,
    thinking_tokens: int | None,
) -> float | None:
    """USD estimate; None (never 0) when a price or a token count is unknown."""
    if (
        price is None
        or price.input_usd_per_mtok is None
        or price.output_usd_per_mtok is None
    ):
        return None
    if input_tokens is None or output_tokens is None:
        return None
    billed_output = output_tokens + (thinking_tokens or 0)
    return (
        input_tokens * price.input_usd_per_mtok
        + billed_output * price.output_usd_per_mtok
    ) / 1_000_000


class InMemorySink:
    """Thread-safe in-process sink (tests, short scripts)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.calls: list[LlmCall] = []

    def record(self, call: LlmCall) -> None:
        with self._lock:
            self.calls.append(call)

    def count_attempts(self, model: str, since: datetime) -> int:
        """See LlmCallSink.count_attempts: sent attempts only, blocked excluded."""
        with self._lock:
            return sum(
                1
                for c in self.calls
                if c.model == model
                and c.status in SENT_STATUSES
                and c.created_at >= since
            )


class JsonlSink:
    """Appends one JSON line per call. Survives restarts, so the daily cap does too.

    The path must be outside the repo or under the git-ignored .cache/ folder.
    """

    def __init__(self, path: Path | str) -> None:
        resolved = Path(path).expanduser().resolve()
        cache_dir = (REPO_ROOT / ".cache").resolve()
        if resolved.is_relative_to(REPO_ROOT) and not resolved.is_relative_to(
            cache_dir
        ):
            raise GeminiConfigError(
                "RT_LLM_CALL_LOG must be under .cache/ (git-ignored) or outside the repo"
            )
        self.path = resolved
        self._lock = threading.Lock()

    def record(self, call: LlmCall) -> None:
        if call.injected:  # this file is the ledger of the daily cap
            return
        line = json.dumps(call.to_json_dict(), sort_keys=True) + "\n"
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line)

    def iter_records(self) -> Iterator[dict]:
        with self._lock:
            if not self.path.exists():
                return iter(())
            lines = self.path.read_text(encoding="utf-8").splitlines()
        records = []
        for line in lines:
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return iter(records)

    def count_attempts(self, model: str, since: datetime) -> int:
        """See LlmCallSink.count_attempts: sent attempts only, blocked excluded."""
        count = 0
        for rec in self.iter_records():
            if rec.get("model") != model or rec.get("status") not in SENT_STATUSES:
                continue
            try:
                created = datetime.fromisoformat(rec["created_at"])
            except (KeyError, TypeError, ValueError):
                continue
            if created >= since:
                count += 1
        return count
