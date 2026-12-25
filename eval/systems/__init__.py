"""Systems under test. Each answers one bundle with the same model and schema.

A system has: name, uses_gemini, max_attempts, estimate(source, raw, derived) ->
Estimate (offline) and answer(job, source, raw, derived, context) -> Outcome. One that
uses Gemini also has prompt_version and prompt_sha256(); one that does not has a title
and a rules_version.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from alerts import DerivedAlerts
from answer import AlertsUsed, Answer, Call, Tokens
from app.ai.gemini_client import GeminiClient
from app.ai.llm_calls import InMemorySink, LlmCall
from app.ai.llm_config import GeminiSettings
from app.ai.llm_policy import GeminiUnavailable
from app.ai.redaction import redact

NOT_SENT = "not sent (--no-gemini)"
ITEM_CHARS = 700  # of a cited item, kept in an answer for grading


def short(text: str) -> str:
    """Redacted and cut, for text kept in an answer."""
    return redact(text).text[:ITEM_CHARS]


@dataclass(frozen=True)
class Job:
    run_id: str
    system: str
    repetition: int


@dataclass(frozen=True)
class Context:
    settings: GeminiSettings
    role: str  # "light" | "investigate"
    client: GeminiClient
    records: InMemorySink  # the client writes here too
    attempts: int  # HTTP attempts this job may use
    before_send: Callable[[int], object]  # estimated input tokens; paces
    send: bool = True  # False: --no-gemini


@dataclass(frozen=True)
class Outcome:
    answer: Answer
    quota: bool = False  # stop the evaluation here


@dataclass(frozen=True)
class Estimate:
    tokens: int  # system instruction and contents
    lines: int | None = None
    trimmed: bool | None = None


def is_quota(err: GeminiUnavailable | None) -> bool:
    """The daily cap or the rate limit, ours or Gemini's: stop and resume later."""
    return err is not None and (
        err.reason in ("quota_daily", "quota_rpm") or err.http_code == 429
    )


def calls_of(calls: Sequence[LlmCall]) -> list[Call]:
    return [
        Call(
            model=c.model,
            attempt=c.attempt,
            status=c.status,
            http_code=c.http_code,
            latency_ms=c.latency_ms,
            input_tokens=c.input_tokens,
            output_tokens=c.output_tokens,
            thinking_tokens=c.thinking_tokens,
            est_cost_usd=c.est_cost_usd,
            injected=c.injected,
        )
        for c in calls
    ]


def tokens_of(calls: Sequence[Call], pack_est: int | None) -> Tokens:
    def total(name: str) -> int | None:
        known = [v for c in calls if (v := getattr(c, name)) is not None]
        return sum(known) if known else None

    return Tokens(
        input=total("input_tokens"),
        output=total("output_tokens"),
        thinking=total("thinking_tokens"),
        pack_est=pack_est,
    )


def alerts_used(derived: DerivedAlerts) -> AlertsUsed:
    return AlertsUsed(count=len(derived.alerts), derivation=derived.derivation)
