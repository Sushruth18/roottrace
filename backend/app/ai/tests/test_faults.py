"""Forced Gemini failures: the real retry, backoff, repair and breaker code runs, and
nothing is sent. Sleeps are recorded, never slept."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.ai import faults, gemini_client, investigator
from app.ai.gemini_client import GeminiClient, circuit_state
from app.ai.llm_calls import (
    SENT_STATUSES,
    InjectedCall,
    InMemorySink,
    JsonlSink,
    LlmCall,
)
from app.ai.llm_config import GeminiSettings
from app.ai.llm_db_sink import DbSink
from app.ai.llm_policy import AttemptBudget, CircuitBreaker, RateLimiter
from app.ai.tests import test_investigator as ti
from app.db import models

# The throwaway-database fixtures, as test_investigator binds them.
server_url = ti.server_url
database_url = ti.database_url
make_settings = ti.make_settings
settings = ti.settings
sessions = ti.sessions
replay = ti.replay


@pytest.fixture(autouse=True)
def no_real_transport(monkeypatch):
    def never(self, settings):
        raise AssertionError("the real transport must never be built")

    monkeypatch.setattr(gemini_client.RealTransport, "__init__", never)
    monkeypatch.delenv(faults.ENV_VAR, raising=False)


def config(tmp_path, **overrides) -> GeminiSettings:
    return GeminiSettings(
        api_key="",  # a forced failure needs none
        model_investigate=ti.FLASH,
        model_light=ti.LITE,
        call_log_path=tmp_path / "calls.jsonl",
        **overrides,
    )


def failing_call(tmp_path, mode, sink=None, breaker=None):
    slept, records = [], InMemorySink()
    client = GeminiClient(
        config(tmp_path),
        transport=faults.FaultTransport(mode),
        sink=sink or records,
        breaker=breaker or CircuitBreaker(),
        rate_limiter=RateLimiter(),
        sleep=slept.append,
    )
    with pytest.raises(gemini_client.GeminiUnavailable) as raised:
        client.generate(
            role="light",
            system_instruction="s",
            contents="c",
            budget=AttemptBudget(3),
            purpose="investigate",
        )
    return raised.value, records.calls, slept


@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        ("429", "gemini 429 after 3 attempts"),
        ("503", "gemini 503 after 3 attempts"),
        ("timeout", "gemini timeout after 3 attempts"),
    ],
)
def test_three_attempts_with_backoff(tmp_path, mode, reason):
    error, calls, slept = failing_call(tmp_path, mode)
    assert investigator.degraded_reason(error) == reason
    assert [c.attempt for c in calls] == [1, 2, 3]
    assert len(slept) == 2  # 2 s then 4 s, each plus up to 1 s of jitter
    assert 2 <= slept[0] < 3 and 4 <= slept[1] < 5
    for call in calls:
        assert call.injected and call.est_cost_usd == 0.0
        assert (call.input_tokens, call.output_tokens, call.thinking_tokens) == (
            0,
            0,
            0,
        )


def test_invalid_json_gets_one_repair(tmp_path):
    error, calls, slept = failing_call(tmp_path, "invalid_json")
    assert investigator.degraded_reason(error) == "invalid output"
    assert [c.status for c in calls] == ["invalid_output"] * 2
    assert slept == [] and all(c.injected for c in calls)


def test_injected_calls_never_reach_the_ledger(tmp_path):
    ledger = JsonlSink(tmp_path / "calls.jsonl")
    failing_call(tmp_path, "429", sink=ledger)
    assert not ledger.path.exists()


def test_unknown_mode():
    with pytest.raises(ValueError, match="unknown fault mode"):
        faults.FaultTransport("500")


def test_the_switch(caplog):
    env = {faults.ENV_VAR: "429"}
    assert faults.requested_fault(replay=True, env={}) is None
    assert faults.requested_fault(replay=True, env=env) == "429"
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="roottrace.ai.faults"):
        assert faults.requested_fault(replay=False, env=env) is None
    assert "ignored: the telemetry source is live" in caplog.text
    assert faults.requested_fault(replay=True, env={faults.ENV_VAR: "boom"}) is None


# ------------------------------------------------------------------ investigator


@pytest.fixture
def forced(monkeypatch, tmp_path):
    """The investigator with RT_GEMINI_FAULT set; only the sleeps are replaced."""

    def install(mode, **overrides):
        slept = []
        monkeypatch.setenv(faults.ENV_VAR, mode)
        monkeypatch.setattr(
            investigator, "_load_gemini_settings", lambda: config(tmp_path, **overrides)
        )
        monkeypatch.setattr(
            investigator,
            "_make_client",
            lambda s, **kw: GeminiClient(s, sleep=slept.append, **kw),
        )
        monkeypatch.setattr(investigator, "_FAULT_BREAKER", CircuitBreaker())
        return slept

    return install


def test_replay_degrades_with_a_label(sessions, replay, forced, tmp_path):
    slept = forced("429", fallback_enabled=True)  # the fallback stays off
    steps = ti.call_directly(sessions, replay)
    reason = f"gemini 429 after 3 attempts {faults.LABEL}"
    assert steps[-1] == ("degraded", {"degraded_reason": reason})
    (inv,) = ti.rows(sessions, models.Investigation)
    assert inv.result["degraded_reason"] == reason
    assert inv.candidates and ti.rows(sessions, models.Hypothesis) == []
    assert len(slept) == 2

    calls = ti.rows(sessions, models.LlmCall)  # the UI's call log shows them
    assert [c.attempt for c in sorted(calls, key=lambda c: c.attempt)] == [1, 2, 3]
    assert {(c.model, c.status, c.http_code) for c in calls} == {
        (ti.FLASH, "http_error", 429)
    }
    assert all((c.input_tokens, c.est_cost_usd) == (0, 0) for c in calls)
    assert not (tmp_path / "calls.jsonl").exists()
    assert circuit_state()["state"] == "closed"  # the real breaker is untouched


def test_forced_rows_do_not_count_against_the_daily_cap(sessions):
    sink = DbSink(sessions)
    now = datetime.now(UTC)

    def record(kind, **fields):
        sink.record(
            kind(
                id=str(uuid.uuid4()),
                investigation_id=None,
                purpose="investigate",
                model="cap-test",
                attempt=1,
                status="http_error",
                http_code=429,
                latency_ms=1,
                pack_bytes=1,
                created_at=now,
                **fields,
            )
        )

    nothing = dict.fromkeys(("input_tokens", "output_tokens", "thinking_tokens"))
    record(LlmCall, **nothing, est_cost_usd=None)  # a real failure: counted
    zeros = dict.fromkeys(nothing, 0)
    record(InjectedCall, **zeros, est_cost_usd=0.0)
    assert "http_error" in SENT_STATUSES
    assert sink.count_attempts("cap-test", now - timedelta(minutes=1)) == 1


def test_once_open_the_breaker_sends_no_attempt(sessions, replay, forced):
    # The breaker counts failed attempts, so the first investigation opens it.
    forced("503")
    reasons = [ti.call_directly(sessions, replay)[-1][1]["degraded_reason"]]
    for _ in range(3):
        reasons.append(ti.run_job(sessions, replay)[0].result["degraded_reason"])
    assert (
        reasons
        == [f"gemini 503 after 3 attempts {faults.LABEL}"]
        + [f"circuit open {faults.LABEL}"] * 3
    )
    statuses = [c.status for c in ti.rows(sessions, models.LlmCall)]
    assert statuses.count("http_error") == 3
    assert statuses.count("blocked_circuit") == 3
