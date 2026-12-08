"""The only module that imports the Google GenAI SDK (see CLAUDE.md).

Two layers:
- make_client() / generate_json(): the original one-shot helpers, unchanged
  (used by scripts/check_structured_output.py).
- GeminiClient.generate(): the production path. Bounded retries (shared
  AttemptBudget), one repair attempt for invalid output, a process-wide circuit
  breaker, per-model rpm bucket and daily cap, and one LlmCall record per HTTP
  attempt. SDK retries stay off (HttpRetryOptions(attempts=1)).

Policy pieces live in llm_policy.py, records in llm_calls.py, settings in
llm_config.py; none of those import the SDK.
"""

from __future__ import annotations

import logging
import os
import random
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Protocol, TypeVar

import httpx

try:  # The SDK may run on httpx2 (a fork of httpx); it is optional.
    import httpx2
except ImportError:
    httpx2 = None
from google import genai
from google.genai import types
from google.genai.errors import APIError
from pydantic import BaseModel, ValidationError

from app.ai.llm_calls import (
    CallStatus,
    FailedCall,
    InjectedCall,
    JsonlSink,
    LlmCall,
    LlmCallSink,
    Purpose,
    estimate_cost,
)
from app.ai.llm_config import (
    GeminiConfigError,
    GeminiSettings,
    ModelLimits,
    ModelPrice,
    limits_for,
    load_limits,
    load_prices,
)
from app.ai.llm_policy import (
    AttemptBudget,
    CircuitBreaker,
    GeminiUnavailable,
    RateLimiter,
    Reason,
)
from app.ai.redaction import redact
from app.ai.schemas import InvestigationResult

__all__ = [
    "APIError",
    "AttemptBudget",
    "GeminiClient",
    "GeminiConfigError",
    "GeminiUnavailable",
    "GenerateRequest",
    "GenerateResult",
    "RealTransport",
    "Transport",
    "TransportResult",
    "circuit_state",
    "generate_json",
    "make_client",
    "sdk_http_options",
]

logger = logging.getLogger("roottrace.ai.gemini")

GenerateResult = types.GenerateContentResponse

_TIMEOUT_MS = 120_000


# --------------------------------------------------------------------------- #
# Original Day-1 helpers (unchanged; used by check_structured_output.py)
# --------------------------------------------------------------------------- #


def make_client() -> genai.Client:
    """Client with SDK retries disabled. Reads GEMINI_API_KEY from the environment."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set (put it in .env)")
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=_TIMEOUT_MS,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )


def generate_json(
    client: genai.Client,
    *,
    model: str,
    system_instruction: str,
    contents: str,
    response_json_schema: dict[str, Any],
    max_output_tokens: int = 4096,
    thinking_level: str = "low",
) -> GenerateResult:
    """Exactly one generate_content call with JSON structured output. No retries.

    thinking_level defaults to 'low' (blueprint): thinking tokens share the
    max_output_tokens budget, so higher levels risk truncated JSON.
    """
    return client.models.generate_content(
        model=model,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_json_schema=response_json_schema,
            max_output_tokens=max_output_tokens,
            thinking_config=types.ThinkingConfig(thinking_level=thinking_level.upper()),
        ),
    )


# --------------------------------------------------------------------------- #
# Transport seam
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class GenerateRequest:
    model: str
    system_instruction: str
    contents: str
    response_json_schema: dict[str, Any]
    max_output_tokens: int
    thinking_level: str


@dataclass(frozen=True)
class TransportResult:
    text: str | None
    finish_reason: str | None  # e.g. "STOP", "MAX_TOKENS"
    input_tokens: int | None = None
    output_tokens: int | None = None
    thinking_tokens: int | None = None


class Transport(Protocol):
    """One HTTP request to Gemini. Raises APIError, httpx/httpx2 timeout or transport errors."""

    def send(self, request: GenerateRequest) -> TransportResult: ...


def sdk_http_options(timeout_ms: int) -> types.HttpOptions:
    """SDK retries off: attempts=1 (never 0). Our retries are in GeminiClient."""
    return types.HttpOptions(
        timeout=timeout_ms,
        retry_options=types.HttpRetryOptions(attempts=1),
    )


def _thinking_level(level: str) -> types.ThinkingLevel:
    name = level.strip().upper()
    if (
        name == "THINKING_LEVEL_UNSPECIFIED"
        or name not in types.ThinkingLevel.__members__
    ):
        raise GeminiConfigError(f"unsupported thinking_level {level!r}")
    return types.ThinkingLevel[name]


class RealTransport:
    """Transport backed by the Google GenAI SDK."""

    def __init__(self, settings: GeminiSettings) -> None:
        if not settings.api_key:
            raise GeminiConfigError("GEMINI_API_KEY is not set")
        self.http_options = sdk_http_options(settings.timeout_ms)
        self._client = genai.Client(
            api_key=settings.api_key, http_options=self.http_options
        )

    def send(self, request: GenerateRequest) -> TransportResult:
        response = self._client.models.generate_content(
            model=request.model,
            contents=request.contents,
            config=types.GenerateContentConfig(
                system_instruction=request.system_instruction,
                response_mime_type="application/json",
                response_json_schema=request.response_json_schema,
                max_output_tokens=request.max_output_tokens,
                thinking_config=types.ThinkingConfig(
                    thinking_level=_thinking_level(request.thinking_level)
                ),
                # No tools are sent; keep the SDK from ever running a function-call loop.
                automatic_function_calling=types.AutomaticFunctionCallingConfig(
                    disable=True
                ),
            ),
        )
        try:
            text = response.text
        except Exception:  # noqa: BLE001 -- odd parts/empty candidates count as invalid output
            text = None
        finish = None
        if response.candidates:
            reason = response.candidates[0].finish_reason
            finish = getattr(reason, "name", None) or (str(reason) if reason else None)
        usage = response.usage_metadata
        return TransportResult(
            text=text,
            finish_reason=finish,
            input_tokens=usage.prompt_token_count if usage else None,
            output_tokens=usage.candidates_token_count if usage else None,
            thinking_tokens=usage.thoughts_token_count if usage else None,
        )


# --------------------------------------------------------------------------- #
# Production client
# --------------------------------------------------------------------------- #

RETRYABLE_HTTP = frozenset({408, 429, 500, 503, 504})
BAD_REQUEST_HTTP = frozenset({400, 403})
ERROR_CHARS = 300  # of an API error message, kept in the JSONL log
_TIMEOUT_EXC: tuple[type[BaseException], ...] = (httpx.TimeoutException,)
_TRANSPORT_EXC: tuple[type[BaseException], ...] = (httpx.TransportError,)
if httpx2 is not None:
    _TIMEOUT_EXC += (httpx2.TimeoutException,)
    _TRANSPORT_EXC += (httpx2.TransportError,)

REPAIR_LINE = (
    "Your previous reply did not match the response schema. "
    "Reply again with only JSON that is valid against the response schema."
)

# Process-wide state (one Gemini quota per API key, one breaker per process).
_DEFAULT_BREAKER = CircuitBreaker()
_DEFAULT_RATE_LIMITER = RateLimiter()

T = TypeVar("T", bound=BaseModel)


def circuit_state(now: float | None = None) -> dict[str, str | None]:
    """{state: closed|open|half_open, open_until: ISO UTC or None} for /api/health."""
    return _DEFAULT_BREAKER.state(time.time() if now is None else now)


def backoff_seconds(retry_index: int, rng: random.Random) -> float:
    """min(20, 2 * 2**i) + uniform(0, 1), i from 0."""
    return min(20.0, 2.0 * 2**retry_index) + rng.uniform(0.0, 1.0)


@dataclass
class _Outcome:
    status: CallStatus
    http_code: int | None = None
    result: TransportResult | None = None
    parsed: BaseModel | None = None
    error_type: str | None = None
    error_message: str | None = None  # API errors only


def _error_message(err: APIError, api_key: str) -> str | None:
    """The start of what the API said. Secrets go first, then the cut."""
    if not err.message:
        return None
    text = str(err.message)
    if api_key:
        text = text.replace(api_key, "[REDACTED]")
    return redact(text).text[:ERROR_CHARS]


class GeminiClient:
    def __init__(
        self,
        settings: GeminiSettings,
        *,
        transport: Transport | None = None,
        sink: LlmCallSink | None = None,
        limits: Mapping[str, ModelLimits] | None = None,
        prices: Mapping[str, ModelPrice] | None = None,
        breaker: CircuitBreaker | None = None,
        rate_limiter: RateLimiter | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self.settings = settings
        self._limits = dict(load_limits() if limits is None else limits)
        # Fail fast: every configured model needs a limits entry.
        limits_for(settings.model_investigate, self._limits)
        limits_for(settings.model_light, self._limits)
        _thinking_level(settings.thinking_level)
        self._prices = dict(load_prices() if prices is None else prices)
        self._transport = (
            transport if transport is not None else RealTransport(settings)
        )
        self._sink = sink if sink is not None else JsonlSink(settings.call_log_path)
        self._breaker = breaker if breaker is not None else _DEFAULT_BREAKER
        self._rate = rate_limiter if rate_limiter is not None else _DEFAULT_RATE_LIMITER
        self._clock = clock
        self._sleep = sleep
        self._rng = rng if rng is not None else random.Random()

    @property
    def injected(self) -> bool:
        """True when the transport forces failures (faults.py) and sends nothing."""
        return getattr(self._transport, "injected", False)

    @property
    def _record_type(self) -> type[LlmCall]:
        return InjectedCall if self.injected else LlmCall

    def generate(
        self,
        *,
        role: str,
        system_instruction: str,
        contents: str,
        budget: AttemptBudget,
        purpose: Purpose,
        investigation_id: str | None = None,
        response_model: type[T] = InvestigationResult,  # type: ignore[assignment]
        response_json_schema: dict[str, Any] | None = None,
    ) -> T:
        """One structured-output generation, validated against `response_model`.

        role: "investigate" or "light" (model IDs come from settings).
        Raises GeminiUnavailable on any final failure.
        """
        model = self.settings.model_for(role)
        limits = limits_for(model, self._limits)
        schema = (
            response_json_schema
            if response_json_schema is not None
            else response_model.model_json_schema()  # raw form, as proven live
        )
        base = GenerateRequest(
            model=model,
            system_instruction=system_instruction,
            contents=contents,
            response_json_schema=schema,
            max_output_tokens=self.settings.max_output_tokens,
            thinking_level=self.settings.thinking_level,
        )
        ctx = {
            "model": model,
            "purpose": purpose,
            "investigation_id": investigation_id,
            "pack_bytes": len(contents.encode("utf-8")),
        }

        request = base
        sent = 0
        retries = 0
        repaired = False
        last_failure: tuple[Reason, int | None] | None = None

        while True:
            # ---- pre-checks: nothing below spends budget unless a request is sent
            if budget.remaining <= 0:
                reason, code = last_failure or ("budget_exhausted", None)
                raise GeminiUnavailable(reason, code, sent)
            if not self._breaker.allow(self._clock()):
                self._record_blocked(ctx, sent + 1, "blocked_circuit")
                raise GeminiUnavailable("circuit_open", None, sent)
            try:
                wait = self._rate.acquire(
                    model, limits, self._sink, budget.use_demo_reserve, self._clock()
                )
            except GeminiUnavailable as err:
                self._breaker.cancel()
                self._record_blocked(ctx, sent + 1, "blocked_quota")
                raise GeminiUnavailable(err.reason, None, sent) from None
            # Another call sharing this budget may have taken the last attempt.
            if not budget.try_spend():
                self._rate.release(model, sent=False)
                self._breaker.cancel()
                reason, code = last_failure or ("budget_exhausted", None)
                raise GeminiUnavailable(reason, code, sent)

            # ---- one HTTP attempt
            try:
                if wait > 0:
                    self._sleep(wait)
                sent += 1
                outcome, latency_ms, started = self._attempt(request, response_model)
                self._record_attempt(ctx, sent, outcome, latency_ms, started)
            finally:
                self._rate.release(model)

            # ---- decide
            if outcome.status == "ok":
                self._breaker.record_success()
                assert outcome.parsed is not None
                return outcome.parsed  # type: ignore[return-value]

            if outcome.status == "invalid_output":
                self._breaker.record_success()  # the service answered
                if repaired:
                    raise GeminiUnavailable("invalid_output", None, sent)
                repaired = True
                last_failure = ("invalid_output", None)
                # Same request plus a fixed line; the bad output is never sent back.
                request = replace(base, contents=f"{base.contents}\n\n{REPAIR_LINE}")
                continue

            if (
                outcome.status == "http_error"
                and outcome.http_code not in RETRYABLE_HTTP
            ):
                self._breaker.record_success()  # the service answered; our request is wrong
                reason: Reason = (
                    "bad_request"
                    if outcome.http_code in BAD_REQUEST_HTTP
                    else "http_error"
                )
                raise GeminiUnavailable(reason, outcome.http_code, sent)

            if outcome.error_type is not None:  # unexpected exception: not retried
                self._breaker.cancel()  # neutral; frees a half-open probe slot
                raise GeminiUnavailable("transport_error", None, sent)

            # retryable: 408/429/5xx, timeout, transport error
            self._breaker.record_failure(self._clock())
            last_failure = (outcome.status, outcome.http_code)  # type: ignore[assignment]
            # Sleep only if another attempt can follow (none after the last one).
            if budget.remaining > 0 and not self._breaker.is_open(self._clock()):
                self._sleep(backoff_seconds(retries, self._rng))
            retries += 1

    # ---------------------------------------------------------------- helpers

    def _attempt(
        self, request: GenerateRequest, response_model: type[BaseModel]
    ) -> tuple[_Outcome, int, float]:
        started = self._clock()
        try:
            result = self._transport.send(request)
        except APIError as err:
            outcome = _Outcome(
                "http_error",
                http_code=err.code,
                error_message=_error_message(err, self.settings.api_key),
            )
        except _TIMEOUT_EXC:
            outcome = _Outcome("timeout")
        except _TRANSPORT_EXC:
            outcome = _Outcome("transport_error")
        except Exception as err:  # noqa: BLE001 -- unexpected: keep the type, never its message
            outcome = _Outcome("transport_error", error_type=type(err).__name__)
        else:
            parsed = _parse(result, response_model)
            outcome = _Outcome(
                "ok" if parsed is not None else "invalid_output",
                result=result,
                parsed=parsed,
            )
        latency_ms = max(0, round((self._clock() - started) * 1000))
        return outcome, latency_ms, started

    def _record_attempt(
        self,
        ctx: dict,
        attempt: int,
        outcome: _Outcome,
        latency_ms: int,
        started: float,
    ) -> None:
        res = outcome.result
        in_tok = res.input_tokens if res else None
        out_tok = res.output_tokens if res else None
        think_tok = res.thinking_tokens if res else None
        if self.injected:  # zeros, where a real failure has no count at all
            in_tok = out_tok = think_tok = 0
        record_type, explained = self._record_type, {}
        if outcome.error_message and not self.injected:
            record_type = FailedCall
            explained = {"error_message": outcome.error_message}
        call = record_type(
            **explained,
            id=str(uuid.uuid4()),
            investigation_id=ctx["investigation_id"],
            purpose=ctx["purpose"],
            model=ctx["model"],
            attempt=attempt,
            status=outcome.status,
            http_code=outcome.http_code,
            latency_ms=latency_ms,
            input_tokens=in_tok,
            output_tokens=out_tok,
            thinking_tokens=think_tok,
            est_cost_usd=(
                0.0
                if self.injected
                else estimate_cost(
                    self._prices.get(ctx["model"]), in_tok, out_tok, think_tok
                )
            ),
            pack_bytes=ctx["pack_bytes"],
            created_at=datetime.fromtimestamp(started, UTC),
        )
        extra = f" error={outcome.error_type}" if outcome.error_type else ""
        logger.info(
            "gemini.call model=%s status=%s in=%s out=%s ms=%s attempt=%s code=%s%s",
            call.model,
            call.status,
            in_tok,
            out_tok,
            latency_ms,
            attempt,
            outcome.http_code,
            extra,
        )
        self._safe_record(call)

    def _record_blocked(self, ctx: dict, attempt: int, status: CallStatus) -> None:
        call = self._record_type(
            id=str(uuid.uuid4()),
            investigation_id=ctx["investigation_id"],
            purpose=ctx["purpose"],
            model=ctx["model"],
            attempt=attempt,
            status=status,
            http_code=None,
            latency_ms=None,
            input_tokens=None,
            output_tokens=None,
            thinking_tokens=None,
            est_cost_usd=None,
            pack_bytes=ctx["pack_bytes"],
            created_at=datetime.fromtimestamp(self._clock(), UTC),
        )
        logger.info(
            "gemini.call model=%s status=%s in=None out=None ms=0 attempt=%s code=None",
            call.model,
            status,
            attempt,
        )
        self._safe_record(call)

    def _safe_record(self, call: LlmCall) -> None:
        try:
            self._sink.record(call)
        except Exception as err:  # noqa: BLE001 -- a logging failure must not repeat a call
            logger.warning(
                "gemini.call_log_failed sink=%s error=%s",
                type(self._sink).__name__,
                type(err).__name__,
            )


def _parse(
    result: TransportResult, response_model: type[BaseModel]
) -> BaseModel | None:
    """Validated model, or None for empty text, MAX_TOKENS, bad JSON or schema mismatch."""
    if result.finish_reason == "MAX_TOKENS" or not result.text:
        return None
    try:
        return response_model.model_validate_json(result.text)
    except ValidationError:
        return None
