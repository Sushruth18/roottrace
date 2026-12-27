"""The investigator through MS's runner, on the recorded bundle, with a fake Gemini
transport behind the real GeminiClient. Needs roottrace-pg (skips without it); no
network and no API key."""

import inspect
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from google.genai.errors import APIError
from sqlalchemy import select, text

from app.ai import investigator
from app.ai.canaries import FAKE_GOOGLE_API_KEY
from app.ai.gemini_client import GeminiClient, TransportResult
from app.ai.llm_config import GeminiSettings
from app.ai.llm_db_sink import CombinedSink, DbSink
from app.ai.llm_policy import CircuitBreaker, RateLimiter
from app.ai.prompting import CONTENTS_PREFIX
from app.db import models
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.investigations.runner import run_investigate_job
from app.investigations.service import (
    get_investigation_detail,
    report_step,
    start_investigation,
)
from app.main import create_app
from app.telemetry import BundleTelemetrySource
from tests import conftest as backend

BUNDLES = Path(__file__).resolve().parents[4] / "eval" / "bundles"
RUN = "r-20261204-001"
FLASH, LITE = "gemini-3.8-flash", "gemini-3.5-flash-lite"

# The backend's throwaway-database fixtures. Bound here rather than through a second
# conftest.py: tests/ imports its own as plain "conftest".
server_url = backend.server_url
database_url = backend.database_url
make_settings = backend.make_settings
settings = backend.settings
sessions = backend.sessions


# ------------------------------------------------------------------ fake Gemini


def canned_answer(contents: str, invented: str | None = None) -> str:
    """A valid answer that cites the IDs of the pack it was sent."""
    body = contents.removeprefix(CONTENTS_PREFIX)
    pack, _ = json.JSONDecoder().raw_decode(body)
    items = pack["evidence"]

    def ids(type_, service=None, limit=1):
        return [
            e["id"]
            for e in items
            if e["type"] == type_ and (service is None or e.get("service") == service)
        ][:limit]

    support = (
        ids("change", "payment")
        + ids("metric", "payment")
        + ids("log_cluster", "payment")
        + ids("version_split", "payment")
        + ([invented] if invented else [])
    )

    def cite(found):
        return [{"evidence_id": i, "claim": f"{i} shows it"} for i in found]

    return json.dumps(
        {
            "summary": "Charges fail after the payment rollout.",
            "symptom_services": ["order", "gateway"],
            "hypotheses": [
                {
                    "rank": 2,
                    "suspected_service": "payment",
                    "fault_category": "deployment_regression",
                    "mechanism": "new version fails charges",
                    "supporting_evidence": cite(support),
                    "causality_note": "timing and version split",
                    "confidence": "high",
                    "confirm_by": "compare versions",
                    "missing_evidence": ["code diff"],
                },
                {
                    "rank": 5,
                    "suspected_service": "inventory",
                    "fault_category": "pod_failure",
                    "mechanism": "inventory restarts",
                    "supporting_evidence": cite(ids("metric", "inventory")),
                    "causality_note": "weak",
                    "confidence": "low",
                    "confirm_by": "check pods",
                },
            ],
            "considered_changes": [
                {
                    "evidence_id": ids("change", "payment")[0],
                    "verdict": "likely_causal",
                    "reason": "precedes the errors",
                }
            ],
            "data_gaps": ["no code diff"],
            "uncertainty": "The change could be coincidental.",
            "recommended_next_step": "Review the rollback.",
            "proposed_action": {
                "action_id": "rollback_deployment",
                "target": "payment",
                "rationale": "previous version was healthy",
                "expected_effect": "errors stop",
                "risk": "low",
            },
        }
    )


class FakeTransport:
    """`script` has one entry per call: an HTTP code, "bad", or "ok" (the default)."""

    def __init__(self, *script, invented=None, on_send=None):
        self.script = list(script)
        self.invented = invented
        self.on_send = on_send
        self.requests = []

    def send(self, request):
        self.requests.append(request)
        if self.on_send:
            self.on_send()
        step = self.script.pop(0) if self.script else "ok"
        if isinstance(step, int):
            raise APIError(step, {"error": {"code": step, "message": "unavailable"}})
        answer = (
            "not json"
            if step == "bad"
            else canned_answer(request.contents, self.invented)
        )
        return TransportResult(answer, "STOP", 5000, 700, 100)


@pytest.fixture
def gemini(monkeypatch, tmp_path):
    """Install a FakeTransport; the investigator never reads .env or the network."""

    def install(*script, fallback=False, breaker=None, **options) -> FakeTransport:
        transport = FakeTransport(*script, **options)
        config = GeminiSettings(
            api_key="test",
            model_investigate=FLASH,
            model_light=LITE,
            call_log_path=tmp_path / "calls.jsonl",
            fallback_enabled=fallback,
        )
        primary = breaker or CircuitBreaker()
        limiter = RateLimiter()

        def make(settings, **kwargs):
            kwargs.setdefault("breaker", primary)
            return GeminiClient(
                settings,
                transport=transport,
                rate_limiter=limiter,
                sleep=lambda _s: None,
                **kwargs,
            )

        monkeypatch.setattr(investigator, "_load_gemini_settings", lambda: config)
        monkeypatch.setattr(investigator, "_make_client", make)
        monkeypatch.setattr(investigator, "_FALLBACK_BREAKER", CircuitBreaker())
        return transport

    return install


# ------------------------------------------------------------------ incident


@pytest.fixture
def replay(make_settings):
    return make_settings(telemetry_source=f"bundle:{RUN}", bundle_dir=BUNDLES)


def new_investigation(sessions, settings) -> tuple[str, str]:
    """One incident from the bundle's alerts. Returns (investigation, incident)."""
    source = BundleTelemetrySource.from_file(BUNDLES / f"{RUN}.json.gz")
    with sessions.begin() as session:
        seed_services(session)
        for alert in sorted(source.prom_alerts(), key=lambda a: a.active_at):
            result = ingest_alert(
                session,
                AlertIn(
                    name=alert.name,
                    service=alert.labels["service_name"],
                    severity=alert.labels.get("severity", "critical"),
                    source="prometheus",
                    starts_at=alert.active_at,
                ),
                settings=settings,
                now=alert.active_at,
            )
        incident_id = result.incident.id
        inv, _ = start_investigation(session, incident_id, settings=settings)
        return str(inv.id), incident_id


def run_job(sessions, settings):
    investigation_id, incident_id = new_investigation(sessions, settings)
    run_investigate_job(
        sessions,
        {"investigation_id": investigation_id, "incident_id": incident_id},
        settings=settings,
    )
    with sessions() as session:
        inv = session.get(models.Investigation, investigation_id)
        detail = get_investigation_detail(session, inv.id)
    return inv, detail


def rows(sessions, model):
    with sessions() as session:
        return list(session.scalars(select(model)))


def call_directly(sessions, settings, source=None):
    """investigate() with the runner's keywords and a recording report_step."""
    investigation_id, incident_id = new_investigation(sessions, settings)
    engine = sessions.kw["bind"]
    steps = []

    def step(name, detail=None):
        assert engine.pool.checkedout() == 0, f"transaction open at {name}"
        with sessions.begin() as session:
            session.execute(text("SET LOCAL lock_timeout = '2s'"))
            session.execute(
                text("SELECT id FROM investigations FOR UPDATE NOWAIT")
            ).all()
            report_step(session, investigation_id, name, detail)
        steps.append((name, detail))

    returned = investigator.investigate(
        investigation_id=investigation_id,
        incident_id=incident_id,
        source=source or BundleTelemetrySource.from_file(BUNDLES / f"{RUN}.json.gz"),
        report_step=step,
        sessions=sessions,
        settings=settings,
    )
    assert returned is None
    return steps


# ------------------------------------------------------------------ tests


def test_signature_matches_the_runner():
    parameters = inspect.signature(investigator.investigate).parameters
    assert set(parameters) == {
        "investigation_id",
        "incident_id",
        "source",
        "report_step",
        "sessions",
        "settings",
    }
    assert all(p.kind is p.KEYWORD_ONLY for p in parameters.values())
    assert "session" not in parameters


def test_happy_path(sessions, replay, gemini):
    transport = gemini(invented="E-L-999")
    inv, detail = run_job(sessions, replay)

    assert (inv.status, inv.error) == ("done", None)
    assert inv.model == FLASH and inv.pack_tokens > 0
    assert inv.window_start and inv.window_end
    assert inv.coverage["payment"]["logs"] == "available"
    assert {c["service"] for c in inv.candidates} >= {"payment", "order"}
    assert "short baseline: 10 min (target 30)" in inv.data_gaps
    assert "no code diff" in inv.data_gaps
    assert inv.symptom_services == ["order", "gateway"]

    sent, _ = json.JSONDecoder().raw_decode(
        transport.requests[0].contents.removeprefix(CONTENTS_PREFIX)
    )
    stored = rows(sessions, models.EvidenceItem)
    assert {e.id for e in stored} == {e["id"] for e in sent["evidence"]}
    assert all(e.investigation_id == inv.id and e.query for e in stored)

    assert [h.rank for h in detail.hypotheses] == [1, 2]  # 2 and 5 renumbered
    first = detail.hypotheses[0]
    assert (first.service, first.status) == ("payment", "evidence_verified")
    assert first.confidence.level and first.confidence.score > 0
    assert {c.verification for c in first.citations} == {"verified"}
    assert detail.hypotheses[1].status == "unsupported"

    section = inv.result["verifier"]
    assert (section["hallucinated_dropped"], section["dropped_unique"]) == (1, 1)
    assert section["hypotheses"][0]["confidence_breakdown"]["model_label"] == "high"
    assert [r["rule"] for r in section["hypotheses"][0]["rules"]] == [
        f"V{n}" for n in range(1, 7)
    ]
    assert "E-L-999" not in json.dumps(inv.result)
    assert not [e for e in stored if e.id == "E-L-999"]

    (action,) = rows(sessions, models.Action)
    assert (action.action_id, action.target, action.status) == (
        "rollback_deployment",
        "payment",
        "proposed",
    )
    assert [c.verdict for c in detail.considered_changes] == ["likely_causal"]
    (change,) = rows(sessions, models.ChangeEvent)
    assert change.namespace == "replay"

    (call,) = detail.llm_calls
    assert (call.purpose, call.model, call.status) == ("investigate", FLASH, "ok")
    assert call.pack_bytes == len(transport.requests[0].contents.encode())
    assert (call.input_tokens, call.output_tokens, call.thinking_tokens) == (
        5000,
        700,
        100,
    )


@pytest.mark.parametrize(
    ("category", "status"),
    [("no_clear_fault", "evidence_verified"), ("unknown", "unsupported")],
)
def test_an_answer_without_a_cause_stores_and_shows_no_action(
    sessions, replay, gemini, monkeypatch, category, status
):
    real = canned_answer

    def no_cause(contents, invented=None):
        said = json.loads(real(contents, invented))
        said["hypotheses"][0]["fault_category"] = category
        assert said["proposed_action"]["action_id"] == "rollback_deployment"
        return json.dumps(said)

    monkeypatch.setitem(globals(), "canned_answer", no_cause)
    gemini()
    inv, _ = run_job(sessions, replay)

    assert inv.status == "done"
    assert inv.result["proposed_action"]["action_id"] == "none"
    assert rows(sessions, models.Action) == []
    with TestClient(create_app(replay)) as client:
        shown = client.get(f"/api/investigations/{inv.id}").json()
        actions = client.get(f"/api/incidents/{inv.incident_id}/actions").json()
    first = shown["hypotheses"][0]
    assert (first["category"], first["status"]) == (category, status)
    v6 = inv.result["verifier"]["hypotheses"][0]["rules"][-1]
    assert (v6["rule"], v6["passed"]) == ("V6", False)
    assert actions == []


def test_a_second_replay_reuses_the_change_rows(sessions, replay, gemini):
    gemini()
    run_job(sessions, replay)
    run_job(sessions, replay)
    assert len(rows(sessions, models.ChangeEvent)) == 1
    assert len(rows(sessions, models.ConsideredChange)) == 2


def test_steps_in_order_and_no_transaction_held(sessions, replay, gemini):
    engine = sessions.kw["bind"]

    def nothing_open():
        assert engine.pool.checkedout() == 0, "transaction open across Gemini"

    gemini(on_send=nothing_open)
    steps = call_directly(sessions, replay)
    assert [s for s, _ in steps] == [
        "collecting",
        "scoring",
        "gemini",
        "verifying",
        "done",
    ]


@pytest.mark.parametrize(
    ("script", "reason", "sent"),
    [
        ((503, 503, 503), "gemini 503 after 3 attempts", 3),
        (("bad", "bad"), "invalid output", 2),
        ((400,), "gemini rejected the request (400)", 1),
    ],
)
def test_degraded(sessions, replay, gemini, script, reason, sent):
    transport = gemini(*script)
    inv, detail = run_job(sessions, replay)
    assert (inv.status, inv.error) == ("degraded", None)
    assert inv.result == {"degraded_reason": reason}
    assert len(transport.requests) == sent
    assert inv.candidates and rows(sessions, models.EvidenceItem)
    assert detail.hypotheses == [] and not rows(sessions, models.Action)
    assert len(detail.llm_calls) == sent


def test_degraded_step_carries_the_reason(sessions, replay, gemini):
    gemini(503, 503, 503)
    steps = call_directly(sessions, replay)
    assert steps[-1] == (
        "degraded",
        {"degraded_reason": "gemini 503 after 3 attempts"},
    )


def test_circuit_open_sends_nothing(sessions, replay, gemini):
    breaker = CircuitBreaker()
    for _ in range(3):
        breaker.record_failure(10**10)  # open far into the future
    transport = gemini(breaker=breaker, fallback=True)
    inv, detail = run_job(sessions, replay)
    assert (inv.status, inv.result) == ("degraded", {"degraded_reason": "circuit open"})
    assert transport.requests == []
    assert [c.status for c in detail.llm_calls] == ["blocked_circuit"]


def test_fallback_when_enabled(sessions, replay, gemini):
    transport = gemini(503, 503, 503, "ok", fallback=True)
    inv, detail = run_job(sessions, replay)
    assert (inv.status, inv.model) == ("done", LITE)
    assert "answered by the fallback model" in inv.data_gaps
    assert [r.model for r in transport.requests] == [FLASH] * 3 + [LITE]
    assert detail.llm_calls[-1].model == LITE


def test_fallback_failure_stays_degraded(sessions, replay, gemini):
    gemini(503, 503, 503, 503, fallback=True)
    inv, _ = run_job(sessions, replay)
    assert inv.result["degraded_reason"] == (
        "gemini 503 after 3 attempts; fallback model failed"
    )


def test_canary_in_the_prompt_fails_and_sends_nothing(
    sessions, replay, gemini, monkeypatch
):
    transport = gemini()
    monkeypatch.setattr(
        investigator, "load_prompt", lambda: f"system {FAKE_GOOGLE_API_KEY}"
    )
    inv, _ = run_job(sessions, replay)
    assert (inv.status, inv.error) == (
        "failed",
        "InvestigationError: redaction check failed",
    )
    assert transport.requests == []
    assert rows(sessions, models.EvidenceItem) == []


def test_collector_error_fails_with_a_short_reason(
    sessions, replay, gemini, monkeypatch
):
    transport = gemini()

    def broken(source, window):
        raise RuntimeError("collector broke\nsecond line")

    monkeypatch.setattr(investigator, "collect_raw", broken)
    inv, _ = run_job(sessions, replay)
    assert (inv.status, inv.error) == ("failed", "RuntimeError: collector broke")
    assert inv.finished_at and transport.requests == []


def test_a_failing_db_sink_never_breaks_the_run(
    sessions, replay, gemini, monkeypatch, tmp_path
):
    gemini()

    def broken(self, call):
        raise OSError("no database")

    monkeypatch.setattr(DbSink, "record", broken)
    inv, detail = run_job(sessions, replay)
    assert inv.status == "done" and detail.llm_calls == []
    assert (tmp_path / "calls.jsonl").read_text().count("\n") == 1


def test_combined_sink_fails_closed_when_nothing_can_be_counted():
    class Broken:
        def count_attempts(self, model, since):
            raise OSError

    with pytest.raises(RuntimeError):
        CombinedSink(Broken()).count_attempts(FLASH, None)


def test_a_test_environment_never_reaches_the_real_client(
    sessions, replay, monkeypatch
):
    def never(*args, **kwargs):
        raise AssertionError("settings must not even be loaded")

    monkeypatch.setattr(investigator, "_load_gemini_settings", never)
    inv, _ = run_job(sessions, replay)  # no fake client installed
    assert (inv.status, inv.error) == (
        "failed",
        "InvestigationError: real Gemini calls are off when RT_ENV=test",
    )


def test_the_investigator_reads_no_evaluation_data():
    ai = Path(investigator.__file__).parent
    for name in ("investigator", "rca_adapter", "pack_collect", "llm_db_sink"):
        source = (ai / f"{name}.py").read_text(encoding="utf-8")
        assert not re.search(r"eval_|EvalRun|EvalResult|ground_truth", source), name
