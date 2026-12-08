"""Offline tests for GeminiClient. Fake transport, clock, sleep and RNG; no network, no real sleep."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import logging
import random
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.ai import gemini_client
from app.ai.gemini_client import (
    REPAIR_LINE,
    AttemptBudget,
    GeminiClient,
    GeminiUnavailable,
    RealTransport,
    TransportResult,
)
from app.ai.llm_calls import InMemorySink, JsonlSink, LlmCall, estimate_cost
from app.ai.llm_config import (
    GeminiConfigError,
    GeminiSettings,
    ModelLimits,
    ModelPrice,
    load_limits,
)
from app.ai.llm_policy import CircuitBreaker, RateLimiter, last_pacific_midnight
from app.ai.schemas import InvestigationResult

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
VALID = (FIXTURES / "s7_example_answer.json").read_text(encoding="utf-8")
FAKE_KEY = "AIzaFAKE" + "k" * 31
FLASH = "gemini-3.8-flash"
FLASH_36 = "gemini-3.6-flash"
LITE = "gemini-3.5-flash-lite"
# 2026-12-01 10:00 PST
T0 = datetime(2026, 12, 1, 18, 0, tzinfo=UTC).timestamp()


# ------------------------------------------------------------------ fakes


class FakeClock:
    def __init__(self, t: float = T0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class FakeSleep:
    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)
        self.clock.advance(seconds)


def ok(text: str = VALID, finish: str = "STOP") -> TransportResult:
    return TransportResult(
        text=text,
        finish_reason=finish,
        input_tokens=100,
        output_tokens=50,
        thinking_tokens=10,
    )


def api_error(code: int) -> gemini_client.APIError:
    # The message embeds the key to prove it never leaks into records, logs or errors.
    return gemini_client.APIError(
        code,
        {
            "error": {
                "code": code,
                "message": f"upstream said {FAKE_KEY}",
                "status": "X",
            }
        },
    )


class FakeTransport:
    def __init__(self, *script) -> None:
        self.script = list(script)
        self.requests: list = []

    def send(self, request):
        self.requests.append(request)
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, str):
            return ok(item)
        return item

    @property
    def calls(self) -> int:
        return len(self.requests)


def settings(**overrides) -> GeminiSettings:
    base = {"api_key": FAKE_KEY, "model_investigate": FLASH, "model_light": LITE}
    return GeminiSettings(**{**base, **overrides})


class Harness:
    def __init__(
        self, *script, limits=None, prices=None, sink=None, clock=None
    ) -> None:
        self.clock = clock or FakeClock()
        self.sleep = FakeSleep(self.clock)
        self.sink = sink if sink is not None else InMemorySink()
        self.transport = FakeTransport(*script)
        self.breaker = CircuitBreaker()
        self.rate = RateLimiter()
        self.client = GeminiClient(
            settings(),
            transport=self.transport,
            sink=self.sink,
            limits=limits,
            prices=prices if prices is not None else {},
            breaker=self.breaker,
            rate_limiter=self.rate,
            clock=self.clock,
            sleep=self.sleep,
            rng=random.Random(0),
        )

    def generate(self, budget: AttemptBudget | None = None, role: str = "light"):
        return self.client.generate(
            role=role,
            system_instruction="sys",
            contents="pack",
            budget=budget or AttemptBudget(),
            purpose="investigate",
            investigation_id="inv-1",
        )

    def statuses(self) -> list[str]:
        return [c.status for c in self.sink.calls]


def prefill(
    sink: InMemorySink, model: str, n: int, at: datetime, status: str = "ok"
) -> None:
    for i in range(n):
        sink.record(
            LlmCall(
                id=f"pre-{i}",
                investigation_id=None,
                purpose="investigate",
                model=model,
                attempt=1,
                status=status,  # type: ignore[arg-type]
                http_code=None,
                latency_ms=1,
                input_tokens=None,
                output_tokens=None,
                thinking_tokens=None,
                est_cost_usd=None,
                pack_bytes=0,
                created_at=at,
            )
        )


def raises(h: Harness, budget: AttemptBudget | None = None, role: str = "light"):
    with pytest.raises(GeminiUnavailable) as info:
        h.generate(budget, role)
    return info.value


# ------------------------------------------------------------------ retries


def test_429_then_ok():
    h = Harness(api_error(429), VALID)
    assert isinstance(h.generate(), InvestigationResult)
    assert h.transport.calls == 2
    assert len(h.sleep.calls) == 1 and 2.0 <= h.sleep.calls[0] <= 3.0


def test_503_three_times_unavailable_after_exactly_three():
    h = Harness(api_error(503), api_error(503), api_error(503))
    err = raises(h)
    assert (err.reason, err.http_code, err.attempts) == ("http_error", 503, 3)
    assert h.transport.calls == 3
    # backoff i=0 then i=1; no sleep after the last attempt
    assert len(h.sleep.calls) == 2
    assert 2.0 <= h.sleep.calls[0] <= 3.0 and 4.0 <= h.sleep.calls[1] <= 5.0


@pytest.mark.parametrize("code", [400, 403])
def test_400_and_403_not_retried(code):
    h = Harness(api_error(code), VALID)
    err = raises(h)
    assert (err.reason, err.http_code, err.attempts) == ("bad_request", code, 1)
    assert h.transport.calls == 1 and h.sleep.calls == []


def test_other_non_retryable_code_raises_http_error_at_once():
    h = Harness(api_error(404), VALID)
    err = raises(h)
    assert (err.reason, err.http_code, err.attempts) == ("http_error", 404, 1)


@pytest.mark.parametrize(
    ("exc", "status"),
    [
        (httpx.ReadTimeout("t"), "timeout"),
        (httpx.ConnectError("c"), "transport_error"),
    ],
)
def test_httpx_errors_retried(exc, status):
    h = Harness(exc, VALID)
    assert isinstance(h.generate(), InvestigationResult)
    assert h.statuses() == [status, "ok"]


def test_timeouts_exhaust_budget_with_timeout_reason():
    h = Harness(httpx.ReadTimeout("t"), httpx.ReadTimeout("t"))
    err = raises(h, AttemptBudget(max_attempts=2))
    assert (err.reason, err.attempts) == ("timeout", 2)


def test_no_sleep_after_last_attempt():
    h = Harness(api_error(503))
    err = raises(h, AttemptBudget(max_attempts=1))
    assert err.attempts == 1 and h.sleep.calls == []


# ------------------------------------------------------------------ invalid output


def test_invalid_then_valid_repairs_without_echoing_bad_output():
    h = Harness("not json at all", VALID)
    assert isinstance(h.generate(), InvestigationResult)
    first, second = h.transport.requests
    assert second.contents == f"{first.contents}\n\n{REPAIR_LINE}"
    assert "not json at all" not in second.contents
    assert h.statuses() == ["invalid_output", "ok"] and h.sleep.calls == []


def test_invalid_twice_raises_after_exactly_two():
    h = Harness('{"summary": 1}', "[]", VALID)
    err = raises(h)
    assert (err.reason, err.attempts) == ("invalid_output", 2)
    assert h.transport.calls == 2


def test_none_text_is_invalid():
    h = Harness(TransportResult(text=None, finish_reason="STOP"), VALID)
    h.generate()
    assert h.statuses() == ["invalid_output", "ok"]


def test_max_tokens_is_invalid_even_with_parseable_text():
    h = Harness(ok(VALID, finish="MAX_TOKENS"), VALID)
    h.generate()
    assert h.statuses() == ["invalid_output", "ok"]


# ------------------------------------------------------------------ budget


def test_budget_shared_across_two_generate_calls():
    h = Harness(api_error(503), VALID, api_error(503), VALID)
    budget = AttemptBudget(max_attempts=3)
    h.generate(budget)  # spends 2
    err = raises(h, budget)  # spends the last one
    assert (err.reason, err.attempts) == ("http_error", 1)
    assert budget.used == 3 and h.transport.calls == 3
    err = raises(h, budget)
    assert (err.reason, err.attempts) == ("budget_exhausted", 0)
    assert h.transport.calls == 3


def test_blocked_calls_never_spend_budget():
    # circuit open
    h = Harness(api_error(503), api_error(503), api_error(503))
    raises(h, AttemptBudget(max_attempts=3))
    budget = AttemptBudget()
    assert raises(h, budget).reason == "circuit_open"
    assert budget.used == 0
    # daily quota
    q = Harness(VALID)
    prefill(q.sink, LITE, 500, datetime.fromtimestamp(T0, UTC))
    budget = AttemptBudget()
    assert raises(q, budget).reason == "quota_daily"
    assert budget.used == 0 and q.transport.calls == 0


# ------------------------------------------------------------------ circuit breaker


def _open_circuit(h: Harness) -> None:
    raises(h, AttemptBudget(max_attempts=3))
    assert h.breaker.state(h.clock())["state"] == "open"


def test_circuit_opens_after_three_then_makes_no_calls():
    h = Harness(api_error(503), api_error(503), api_error(503), VALID)
    _open_circuit(h)
    for _ in range(3):
        err = raises(h)
        assert (err.reason, err.attempts) == ("circuit_open", 0)
    assert h.transport.calls == 3
    assert h.statuses()[-3:] == ["blocked_circuit"] * 3


def test_half_open_success_closes():
    h = Harness(api_error(503), api_error(503), api_error(503), VALID)
    _open_circuit(h)
    h.clock.advance(121)
    assert h.breaker.state(h.clock())["state"] == "half_open"
    h.generate()
    assert h.breaker.state(h.clock()) == {"state": "closed", "open_until": None}


def test_half_open_failure_reopens():
    h = Harness(api_error(503), api_error(503), api_error(503), api_error(503))
    _open_circuit(h)
    h.clock.advance(121)
    err = raises(h, AttemptBudget(max_attempts=1))
    assert (err.reason, err.attempts) == ("http_error", 1)
    state = h.breaker.state(h.clock())
    assert state["state"] == "open"
    expected = datetime.fromtimestamp(h.clock() + 120, UTC).isoformat()
    assert state["open_until"] == expected


def test_400_does_not_trip_circuit():
    h = Harness(*[api_error(400)] * 5)
    for _ in range(5):
        assert raises(h).reason == "bad_request"
    assert h.breaker.state(h.clock())["state"] == "closed"


def test_circuit_state_shape():
    state = gemini_client.circuit_state()
    assert set(state) == {"state", "open_until"}


# ------------------------------------------------------------------ rpm and daily cap


def test_rpm_wait_over_30s_raises_without_calling():
    limits = {**load_limits(), LITE: ModelLimits(rpm=1, rpd=100, demo_reserve=0)}
    h = Harness(VALID, VALID, limits=limits)
    h.generate()
    budget = AttemptBudget()
    err = raises(h, budget)  # next token in 60 s > 30 s
    assert err.reason == "quota_rpm"
    assert h.transport.calls == 1 and budget.used == 0 and h.sleep.calls == []
    assert h.statuses()[-1] == "blocked_quota"


def test_rpm_wait_up_to_30s_sleeps():
    h = Harness(*[VALID] * 5)
    for _ in range(4):  # flash rpm 4: bucket starts full
        h.generate(role="investigate")
    h.generate(role="investigate")
    assert h.sleep.calls == [pytest.approx(15.0)]


@pytest.mark.parametrize(("reserve", "expect_ok"), [(False, False), (True, True)])
def test_daily_cap_demo_reserve(reserve, expect_ok):
    h = Harness(VALID)
    prefill(h.sink, FLASH, 15, datetime.fromtimestamp(T0, UTC))  # 20 - 5 reserve
    budget = AttemptBudget(use_demo_reserve=reserve)
    if expect_ok:
        h.generate(budget, role="investigate")
        assert h.transport.calls == 1
    else:
        assert raises(h, budget, role="investigate").reason == "quota_daily"
        assert h.transport.calls == 0


def test_daily_cap_reserve_also_runs_out():
    h = Harness(VALID)
    prefill(h.sink, FLASH, 20, datetime.fromtimestamp(T0, UTC))
    budget = AttemptBudget(use_demo_reserve=True)
    assert raises(h, budget, role="investigate").reason == "quota_daily"


def test_pacific_midnight_rollover():
    # 2026-12-01 23:59 PST = 2026-12-02 07:59 UTC
    clock = FakeClock(datetime(2026, 12, 2, 7, 59, tzinfo=UTC).timestamp())
    h = Harness(VALID, clock=clock)
    prefill(h.sink, FLASH, 15, datetime(2026, 12, 1, 18, 0, tzinfo=UTC))
    assert raises(h, role="investigate").reason == "quota_daily"
    clock.advance(90)  # 00:00:30 PST, new quota day
    h.generate(role="investigate")
    assert last_pacific_midnight(clock()) == datetime(2026, 12, 2, 8, 0, tzinfo=UTC)


def test_pacific_midnight_handles_dst():
    summer = datetime(2026, 7, 1, 12, 0, tzinfo=UTC).timestamp()  # PDT, UTC-7
    assert last_pacific_midnight(summer) == datetime(2026, 7, 1, 7, 0, tzinfo=UTC)


def test_failed_attempts_count_toward_cap_and_blocked_do_not():
    h = Harness(api_error(503), api_error(503), VALID)
    start = datetime.fromtimestamp(T0, UTC)
    prefill(h.sink, FLASH, 13, start)
    err = raises(h, role="investigate")  # 2 failed attempts reach 15, third is blocked
    assert (err.reason, err.attempts) == ("quota_daily", 2)
    assert h.statuses()[-3:] == ["http_error", "http_error", "blocked_quota"]
    since = last_pacific_midnight(h.clock())
    assert h.sink.count_attempts(FLASH, since) == 15
    raises(h, role="investigate")
    assert h.sink.count_attempts(FLASH, since) == 15  # blocked records excluded


def test_two_threads_cannot_both_take_last_daily_call():
    h = Harness()
    prefill(h.sink, FLASH, 14, datetime.fromtimestamp(T0, UTC))  # one call left
    entered, release = threading.Event(), threading.Event()
    calls = []

    class BlockingTransport:
        def send(self, request):
            calls.append(request)
            entered.set()
            release.wait(2)
            return ok()

    h.client._transport = BlockingTransport()
    results: dict[str, str] = {}

    def run(name: str) -> None:
        try:
            h.generate(role="investigate")
            results[name] = "ok"
        except GeminiUnavailable as err:
            results[name] = err.reason

    first = threading.Thread(target=run, args=("first",))
    first.start()
    assert entered.wait(2)
    second = threading.Thread(target=run, args=("second",))
    second.start()
    second.join(2)
    release.set()
    first.join(2)
    assert results == {"first": "ok", "second": "quota_daily"}
    assert len(calls) == 1


# ------------------------------------------------------------------ records, cost, logs


def test_one_record_per_attempt():
    h = Harness(api_error(429), "garbage", VALID)
    h.generate()
    calls = h.sink.calls
    assert [c.attempt for c in calls] == [1, 2, 3]
    assert [c.status for c in calls] == ["http_error", "invalid_output", "ok"]
    assert calls[0].http_code == 429 and calls[0].input_tokens is None
    assert calls[2].input_tokens == 100 and calls[2].thinking_tokens == 10
    assert all(
        c.investigation_id == "inv-1" and c.purpose == "investigate" for c in calls
    )
    assert all(
        c.pack_bytes == len(b"pack") and c.created_at.tzinfo is UTC for c in calls
    )
    assert len({c.id for c in calls}) == 3


def test_cost_known_and_unknown():
    known = Harness(VALID, prices={LITE: ModelPrice(0.10, 0.40)})
    known.generate()
    # (100 * 0.10 + (50 + 10) * 0.40) / 1e6
    assert known.sink.calls[0].est_cost_usd == pytest.approx(34e-6)
    unknown = Harness(VALID, prices={})  # no price for the model at all
    unknown.generate()
    assert unknown.sink.calls[0].est_cost_usd is None


def test_cost_from_prices_toml():
    prices = gemini_client.load_prices()
    # (14000 * 0.30 + (1000 + 500) * 2.50) / 1e6
    assert estimate_cost(prices[LITE], 14_000, 1_000, 500) == pytest.approx(0.00795)
    # (14000 * 1.50 + (1000 + 500) * 7.50) / 1e6
    assert estimate_cost(prices[FLASH_36], 14_000, 1_000, 500) == pytest.approx(0.03225)
    lite = Harness(VALID, prices=prices)
    lite.generate()
    # (100 * 0.30 + (50 + 10) * 2.50) / 1e6
    assert lite.sink.calls[0].est_cost_usd == pytest.approx(180e-6)
    # A blank price and a model with no table are unknown: null, never 0.
    assert estimate_cost(prices[FLASH], 14_000, 1_000, 500) is None
    assert estimate_cost(prices.get("no-such-model"), 14_000, 1_000, 500) is None


def test_one_log_line_per_attempt(caplog):
    caplog.set_level(logging.INFO, logger="roottrace.ai.gemini")
    h = Harness(api_error(503), VALID)
    h.generate()
    lines = [
        r.getMessage()
        for r in caplog.records
        if r.getMessage().startswith("gemini.call ")
    ]
    assert len(lines) == 2
    assert lines[0].startswith(
        f"gemini.call model={LITE} status=http_error in=None out=None ms="
    )
    assert "status=ok in=100 out=50 ms=" in lines[1]


def test_sink_failure_warns_and_does_not_repeat_call(caplog):
    class BrokenSink(InMemorySink):
        def record(self, call):
            raise OSError("disk full")

    h = Harness(VALID, sink=BrokenSink())
    assert isinstance(h.generate(), InvestigationResult)
    assert h.transport.calls == 1
    assert any("gemini.call_log_failed" in r.getMessage() for r in caplog.records)


def test_fake_key_never_leaks(caplog):
    caplog.set_level(logging.DEBUG)
    h = Harness(api_error(429), api_error(503), api_error(500), api_error(403))
    err = raises(h)
    other = Harness(api_error(403))
    err2 = raises(other)
    unexpected = Harness(RuntimeError(f"boom {FAKE_KEY}"))
    err3 = raises(unexpected)
    texts = [
        caplog.text,
        json.dumps([c.to_json_dict() for c in h.sink.calls + other.sink.calls]),
        str(err),
        repr(err),
        str(err2),
        str(err3),
        repr(settings()),
        str(err3.__cause__),
        str(err3.__context__),
    ]
    assert not any(FAKE_KEY in t for t in texts)


def explained(code: int, message: str) -> gemini_client.APIError:
    return gemini_client.APIError(
        code, {"error": {"code": code, "message": message, "status": "UNAVAILABLE"}}
    )


def test_an_api_error_message_is_redacted_cut_and_in_the_jsonl_log(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    said = f"The model is overloaded. key={FAKE_KEY} password=hunter2 " + "x" * 400
    path = tmp_path / "calls.jsonl"
    h = Harness(explained(503, said), ok(), sink=JsonlSink(path))
    h.generate()
    failed, answered = [json.loads(x) for x in path.read_text().splitlines()]
    message = failed["error_message"]
    assert message.startswith("The model is overloaded. key=")
    assert len(message) == 300
    assert FAKE_KEY not in message and "hunter2" not in message
    assert "error_message" not in answered
    assert "overloaded" not in caplog.text  # the log file only


@pytest.mark.parametrize(
    "failure",
    [httpx.ReadTimeout("slow"), httpx.ConnectError("reset"), RuntimeError("boom")],
)
def test_only_an_api_error_keeps_a_message(failure):
    h = Harness(failure, ok())
    with contextlib.suppress(GeminiUnavailable):
        h.generate()
    assert "error_message" not in h.sink.calls[0].to_json_dict()


# ------------------------------------------------------------------ SDK client and config


def test_real_transport_built_with_attempts_1(monkeypatch):
    captured = {}

    class RecordingClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(gemini_client.genai, "Client", RecordingClient)
    transport = RealTransport(settings())
    opts = captured["http_options"]
    assert opts.retry_options.attempts == 1
    assert opts.timeout == 30_000
    assert transport.http_options is opts
    assert captured["api_key"] == FAKE_KEY


def test_loads_and_classifies_httpx_timeout_without_httpx2(monkeypatch):
    # sys.modules[name] = None makes `import httpx2` raise ImportError. Load a fresh
    # copy under another name so the real module and its process-wide state stay intact.
    monkeypatch.setitem(sys.modules, "httpx2", None)
    spec = importlib.util.spec_from_file_location(
        "gemini_client_without_httpx2", gemini_client.__file__
    )
    fresh = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, fresh)  # dataclasses look the module up
    spec.loader.exec_module(fresh)
    assert fresh.httpx2 is None
    assert fresh._TIMEOUT_EXC == (httpx.TimeoutException,)
    assert fresh._TRANSPORT_EXC == (httpx.TransportError,)

    clock = FakeClock()
    sink = InMemorySink()
    client = fresh.GeminiClient(
        settings(),
        transport=FakeTransport(httpx.ReadTimeout("t"), httpx.ConnectError("c"), VALID),
        sink=sink,
        prices={},
        breaker=CircuitBreaker(),
        rate_limiter=RateLimiter(),
        clock=clock,
        sleep=FakeSleep(clock),
        rng=random.Random(0),
    )
    result = client.generate(
        role="light",
        system_instruction="sys",
        contents="pack",
        budget=AttemptBudget(),
        purpose="investigate",
    )
    assert isinstance(result, InvestigationResult)
    assert [c.status for c in sink.calls] == ["timeout", "transport_error", "ok"]


def test_real_transport_config_disables_automatic_function_calling(monkeypatch):
    sent = {}

    class RecordingModels:
        def generate_content(self, **kwargs):
            sent.update(kwargs)
            return SimpleNamespace(
                text=VALID,
                candidates=[
                    SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))
                ],
                usage_metadata=SimpleNamespace(
                    prompt_token_count=100,
                    candidates_token_count=50,
                    thoughts_token_count=10,
                ),
            )

    class RecordingClient:
        def __init__(self, **kwargs):
            self.models = RecordingModels()

    monkeypatch.setattr(gemini_client.genai, "Client", RecordingClient)
    request = gemini_client.GenerateRequest(
        model=LITE,
        system_instruction="sys",
        contents="pack",
        response_json_schema=InvestigationResult.model_json_schema(),
        max_output_tokens=4096,
        thinking_level="low",
    )
    result = RealTransport(settings()).send(request)
    config = sent["config"]
    assert config.automatic_function_calling.disable is True
    assert config.response_mime_type == "application/json"
    assert config.temperature is None and config.top_p is None and config.top_k is None
    assert result == TransportResult(VALID, "STOP", 100, 50, 10)


def test_real_transport_needs_key():
    with pytest.raises(GeminiConfigError):
        RealTransport(settings(api_key=""))


def test_model_without_limits_is_config_error():
    with pytest.raises(GeminiConfigError, match="limits.toml"):
        GeminiClient(
            settings(model_light="gemini-unknown"),
            transport=FakeTransport(),
            sink=InMemorySink(),
        )


def test_settings_from_env():
    env = {
        "RT_MODEL_INVESTIGATE": FLASH,
        "RT_MODEL_LIGHT": LITE,
        "GEMINI_API_KEY": FAKE_KEY,
    }
    s = GeminiSettings.from_env(env)
    assert (s.timeout_ms, s.max_output_tokens, s.thinking_level) == (
        30_000,
        4096,
        "low",
    )
    assert FAKE_KEY not in repr(s)
    with pytest.raises(GeminiConfigError, match="RT_MODEL_LIGHT"):
        GeminiSettings.from_env({"RT_MODEL_INVESTIGATE": FLASH})


def test_limits_file_values():
    limits = load_limits()
    assert limits[FLASH] == ModelLimits(rpm=4, rpd=20, demo_reserve=5)
    assert limits[FLASH_36] == ModelLimits(rpm=4, rpd=20, demo_reserve=5)
    assert limits[LITE] == ModelLimits(rpm=14, rpd=50, demo_reserve=0)


def test_jsonl_sink_path_rule_and_count(tmp_path):
    repo_root = Path(__file__).resolve().parents[4]
    with pytest.raises(GeminiConfigError):
        JsonlSink(repo_root / "backend" / "calls.jsonl")
    JsonlSink(repo_root / ".cache" / "x.jsonl")  # allowed (not written)
    sink = JsonlSink(tmp_path / "calls.jsonl")
    now = datetime.fromtimestamp(T0, UTC)
    prefill(sink, FLASH, 2, now)  # type: ignore[arg-type]
    prefill(sink, FLASH, 1, now, status="blocked_quota")  # type: ignore[arg-type]
    prefill(sink, FLASH, 1, now - timedelta(days=1))  # type: ignore[arg-type]
    assert sink.count_attempts(FLASH, last_pacific_midnight(T0)) == 2
