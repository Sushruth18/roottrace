"""run_pipeline with a fake Gemini transport on the dev bundle. Offline; no database."""

import pytest

from app.ai import devrun, investigator, pipeline
from app.ai.canaries import FAKE_PASSWORD_PAIR
from app.ai.gemini_client import GeminiClient
from app.ai.llm_calls import InMemorySink
from app.ai.llm_config import GeminiSettings
from app.ai.llm_policy import AttemptBudget, CircuitBreaker, RateLimiter
from app.ai.pack_inputs import AlertInfo
from app.ai.tests.test_investigator import FLASH, LITE, FakeTransport
from app.telemetry.bundle import BundleTelemetrySource

BUNDLE = devrun.BUNDLE_DIR / "r-20261204-001.json.gz"


@pytest.fixture(scope="module")
def source():
    return BundleTelemetrySource.from_file(BUNDLE)


@pytest.fixture(scope="module")
def alerts(source):
    first = {}
    for a in sorted(source.prom_alerts(), key=lambda a: (a.active_at, a.name)):
        service = a.labels["service_name"]
        first.setdefault(
            (a.name, service),
            AlertInfo(
                name=a.name,
                service=service,
                severity=a.labels["severity"],
                first_fired_at=a.active_at,
            ),
        )
    return list(first.values())


def run(source, alerts, tmp_path, *script, role="light", **kwargs):
    transport = FakeTransport(*script)
    settings = GeminiSettings(
        api_key="test",
        model_investigate=FLASH,
        model_light=LITE,
        call_log_path=tmp_path / "calls.jsonl",
    )
    records = InMemorySink()
    client = GeminiClient(
        settings,
        transport=transport,
        sink=records,
        breaker=CircuitBreaker(),
        rate_limiter=RateLimiter(),
        sleep=lambda _s: None,
    )
    result = pipeline.run_pipeline(
        source,
        alerts,
        client=client,
        settings=settings,
        role=role,
        records=records,
        **kwargs,
    )
    return result, transport


def test_answered_and_verified(source, alerts, tmp_path):
    seen = []
    result, transport = run(source, alerts, tmp_path, before_send=seen.append)
    assert result.response is not None and result.verified is not None
    assert not result.degraded and result.failures == ()
    assert result.model == LITE and transport.requests[0].model == LITE
    assert result.prompt_version == "investigate_v1"
    assert result.prompt_sha256 == pipeline.sha256(
        transport.requests[0].system_instruction
    )
    assert [(c.status, c.attempt) for c in result.calls] == [("ok", 1)]
    assert set(result.timings) == {"evidence", "gemini", "verify"}
    assert seen[0].contents == transport.requests[0].contents  # before the call
    # The same pack devrun builds from this bundle.
    assert (
        result.pack.canonical_json == devrun.build(BUNDLE.name[:-8])[0].canonical_json
    )


def test_the_role_picks_the_model(source, alerts, tmp_path):
    result, transport = run(source, alerts, tmp_path, role="investigate")
    assert result.model == FLASH and transport.requests[0].model == FLASH


@pytest.mark.parametrize(
    ("script", "reason", "sent"),
    [
        ((503, 503, 503), "gemini 503 after 3 attempts", 3),
        (("bad", "bad"), "invalid output", 2),
    ],
)
def test_degraded_has_candidates_and_no_hypotheses(
    source, alerts, tmp_path, script, reason, sent
):
    result, transport = run(source, alerts, tmp_path, *script)
    assert result.degraded and result.degraded_reason == reason
    assert result.response is None and result.verified is None
    assert result.candidates and result.error is not None
    assert len(transport.requests) == len(result.calls) == sent


def test_the_callers_budget_bounds_the_attempts(source, alerts, tmp_path):
    budget = AttemptBudget(1)
    result, transport = run(source, alerts, tmp_path, 503, budget=budget)
    assert len(transport.requests) == 1 and result.error.http_code == 503


def test_a_prompt_that_may_not_be_sent_is_a_failure(
    source, alerts, tmp_path, monkeypatch
):
    monkeypatch.setattr(investigator, "load_prompt", lambda: FAKE_PASSWORD_PAIR)
    result, transport = run(source, alerts, tmp_path)
    assert result.failures == ("redaction check failed",)
    assert not result.degraded and transport.requests == []


def test_no_alerts_is_a_failure(source, tmp_path):
    result, transport = run(source, [], tmp_path)
    assert result.failures == ("incident has no alerts for a known service",)
    assert transport.requests == []
