"""Call policy for Gemini: attempt budget, circuit breaker, rpm bucket and daily cap.

No Google GenAI SDK import here. Times are epoch seconds passed in by the caller,
so tests drive everything with a fake clock.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from backend.app.ai.llm_calls import LlmCallSink
from backend.app.ai.llm_config import ModelLimits

Reason = Literal[
    "http_error",
    "timeout",
    "transport_error",
    "invalid_output",
    "circuit_open",
    "quota_daily",
    "quota_rpm",
    "budget_exhausted",
    "bad_request",
]

PACIFIC = ZoneInfo("America/Los_Angeles")


class GeminiUnavailable(Exception):
    """Final failure of a Gemini call. Carries no prompt, response or raw error text."""

    def __init__(self, reason: Reason, http_code: int | None, attempts: int) -> None:
        self.reason = reason
        self.http_code = http_code
        self.attempts = attempts
        super().__init__(f"reason={reason} http_code={http_code} attempts={attempts}")


class AttemptBudget:
    """HTTP attempts allowed for one investigation, shared by all its Gemini calls.

    Only an HTTP request actually sent spends 1. Calls blocked by the circuit,
    the daily cap or the rpm limit spend nothing.
    """

    def __init__(self, max_attempts: int = 3, use_demo_reserve: bool = False) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self.max_attempts = max_attempts
        self.use_demo_reserve = use_demo_reserve
        self._used = 0
        self._lock = threading.Lock()

    @property
    def used(self) -> int:
        with self._lock:
            return self._used

    @property
    def remaining(self) -> int:
        with self._lock:
            return self.max_attempts - self._used

    def try_spend(self) -> bool:
        """Spend one attempt just before sending. False if none are left."""
        with self._lock:
            if self._used >= self.max_attempts:
                return False
            self._used += 1
            return True


def _iso(ts: float | None) -> str | None:
    return None if ts is None else datetime.fromtimestamp(ts, UTC).isoformat()


class CircuitBreaker:
    """Process-wide breaker. Thread-safe.

    `threshold` consecutive failed attempts (retryable HTTP codes, timeouts,
    transport errors) open it for `open_seconds`; while open, calls are refused
    without an HTTP request. After that one probe is allowed: success closes it,
    failure reopens it. Any answer from the API (including invalid output and
    400/403) counts as success: the service is reachable.
    """

    def __init__(self, threshold: int = 3, open_seconds: float = 120.0) -> None:
        self.threshold = threshold
        self.open_seconds = open_seconds
        self._lock = threading.Lock()
        self._failures = 0
        self._open_until: float | None = None
        self._probe_in_flight = False

    def allow(self, now: float) -> bool:
        with self._lock:
            if self._open_until is None:
                return True
            if now < self._open_until or self._probe_in_flight:
                return False
            self._probe_in_flight = True  # half-open: this caller is the probe
            return True

    def is_open(self, now: float) -> bool:
        """True while calls are refused outright (open and not yet due for a probe)."""
        with self._lock:
            return self._open_until is not None and now < self._open_until

    def cancel(self) -> None:
        """Caller passed allow() but sent nothing (e.g. quota block): free the probe slot."""
        with self._lock:
            self._probe_in_flight = False

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._open_until = None
            self._probe_in_flight = False

    def record_failure(self, now: float) -> None:
        with self._lock:
            if self._open_until is not None:  # failed probe
                self._open_until = now + self.open_seconds
                self._probe_in_flight = False
                return
            self._failures += 1
            if self._failures >= self.threshold:
                self._open_until = now + self.open_seconds

    def state(self, now: float) -> dict[str, str | None]:
        with self._lock:
            if self._open_until is None:
                return {"state": "closed", "open_until": None}
            if now < self._open_until:
                return {"state": "open", "open_until": _iso(self._open_until)}
            return {"state": "half_open", "open_until": _iso(self._open_until)}


def last_pacific_midnight(now: float) -> datetime:
    """Start of the current Gemini quota day (midnight America/Los_Angeles), in UTC."""
    local = datetime.fromtimestamp(now, PACIFIC)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone(UTC)


class _Bucket:
    def __init__(self, rpm: int, now: float) -> None:
        self.capacity = float(rpm)
        self.rate = rpm / 60.0
        self.tokens = float(rpm)
        self.updated = now

    def refill(self, now: float) -> None:
        elapsed = max(0.0, now - self.updated)
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
        self.updated = now


class RateLimiter:
    """Per-model rpm token bucket plus the daily cap, under one lock.

    The daily check counts sent attempts in the sink since the last Pacific
    midnight plus slots already granted but not yet recorded, so two threads
    cannot both take the last call.
    """

    def __init__(self, max_wait_s: float = 30.0) -> None:
        self.max_wait_s = max_wait_s
        self._lock = threading.Lock()
        self._buckets: dict[str, _Bucket] = {}
        self._pending: dict[str, int] = {}

    def acquire(
        self,
        model: str,
        limits: ModelLimits,
        sink: LlmCallSink,
        use_demo_reserve: bool,
        now: float,
    ) -> float:
        """Reserve one call slot. Returns seconds to wait before sending.

        Raises GeminiUnavailable(quota_daily | quota_rpm) without reserving.
        Every successful acquire must be followed by release(model).
        """
        with self._lock:
            cap = limits.rpd if use_demo_reserve else limits.rpd - limits.demo_reserve
            try:
                sent = sink.count_attempts(model, last_pacific_midnight(now))
            except Exception:  # noqa: BLE001 -- cannot count -> fail closed
                raise GeminiUnavailable("quota_daily", None, 0) from None
            if sent + self._pending.get(model, 0) >= cap:
                raise GeminiUnavailable("quota_daily", None, 0)

            bucket = self._buckets.get(model)
            if bucket is None:
                bucket = self._buckets[model] = _Bucket(limits.rpm, now)
            bucket.refill(now)
            wait = 0.0 if bucket.tokens >= 1 else (1 - bucket.tokens) / bucket.rate
            if wait > self.max_wait_s:
                raise GeminiUnavailable("quota_rpm", None, 0)
            bucket.tokens -= 1  # may go negative: the next caller waits longer
            self._pending[model] = self._pending.get(model, 0) + 1
            return wait

    def release(self, model: str, sent: bool = True) -> None:
        """The granted attempt is now recorded in the sink, or (sent=False) was never sent."""
        with self._lock:
            self._pending[model] = max(0, self._pending.get(model, 0) - 1)
            bucket = self._buckets.get(model)
            if not sent and bucket is not None:
                bucket.tokens = min(bucket.capacity, bucket.tokens + 1)
