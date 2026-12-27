"""The investigation: collect -> score -> pack -> Gemini -> verify.

MS's runner (app/investigations/runner.py) calls investigate() with keyword
arguments. Every normal return comes after the terminal step "done" or "degraded".
Anything unrecoverable raises: the runner then records "failed" with the exception
type and first line, and logs the stack.

Every write is a short session of its own. No transaction is open while
report_step, the telemetry collection or the Gemini call runs.

This module reads no evaluation data. It never logs prompts, responses or secrets.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.actions.policy import verifier_policy_adapter
from app.ai import faults
from app.ai.evidence_pack import EvidencePack, build_pack
from app.ai.gemini_client import RETRYABLE_HTTP, GeminiClient
from app.ai.llm_calls import JsonlSink
from app.ai.llm_config import GeminiSettings
from app.ai.llm_db_sink import CombinedSink, DbSink
from app.ai.llm_policy import (
    AttemptBudget,
    CircuitBreaker,
    GeminiUnavailable,
    RateLimiter,
)
from app.ai.pack_collect import (
    build_pack_inputs,
    coverage_of,
    edges_of,
    gaps_of,
)
from app.ai.pack_inputs import AlertInfo, IncidentInfo
from app.ai.prompting import (
    CONTENTS_PREFIX,
    PROMPT_VERSION,
    load_prompt,
    payload_problems,
)
from app.ai.rca_adapter import choose_baseline, drop_tooling, to_rca_inputs
from app.ai.redaction import redact_obj
from app.ai.schemas import InvestigationResult, cited_evidence_ids
from app.ai.verifier import VerifiedResult, verify
from app.config import Settings
from app.core import events
from app.db.models import (
    Action,
    Alert,
    ChangeEvent,
    ConsideredChange,
    EvidenceItem,
    Hypothesis,
    HypothesisEvidence,
    Investigation,
)
from app.db.session import SessionFactory
from app.rca.scoring import score_candidates
from app.rca.types import RcaResult
from app.telemetry.changes import Change
from app.telemetry.collect import RawTelemetry, collect_raw, window_for_incident
from app.telemetry.models import SERVICES
from app.telemetry.source import TelemetrySource

logger = logging.getLogger("roottrace.ai.investigator")

ATTEMPTS = 3
# The job lock times out after 300 s and only report_step refreshes it, so one step
# stays under this. The fallback call is skipped if it could pass it.
STEP_LIMIT_S = 240.0
RATE_WAIT_MAX_S = 30.0  # llm_policy.RateLimiter's default
REPLAY_NAMESPACE = "replay"  # keeps replayed rows out of live reads and the watcher

# The breaker the primary model's failures open is process-wide; the fallback call
# needs its own, or it could never be sent.
_FALLBACK_BREAKER = CircuitBreaker()
# Forced failures (replay only) open this one, never the real calls' breaker.
_FAULT_BREAKER = CircuitBreaker()

# Seams for tests.
_load_gemini_settings: Callable[[], GeminiSettings] = GeminiSettings.from_env
_make_client: Callable[..., GeminiClient] = GeminiClient

ReportStep = Callable[..., Any]


class InvestigationError(RuntimeError):
    """Unrecoverable; the message is stored as the investigation's error."""


# ------------------------------------------------------------------ database


def _update(sessions: SessionFactory, investigation_id: uuid.UUID, **values) -> None:
    with sessions.begin() as session:
        row = session.get(Investigation, investigation_id)
        if row is None:
            raise InvestigationError("investigation row not found")
        for name, value in values.items():
            # Columns MS has not added yet are skipped; investigations.result
            # carries those values.
            if hasattr(Investigation, name):
                setattr(row, name, value)


def _read_alerts(sessions: SessionFactory, incident_id: str) -> list[AlertInfo]:
    """The incident's alerts, once per (name, service), at their first firing."""
    with sessions() as session:
        rows = session.scalars(
            select(Alert)
            .where(Alert.incident_id == incident_id)
            .order_by(Alert.starts_at, Alert.name, Alert.service)
        ).all()
        first: dict[tuple[str, str], AlertInfo] = {}
        for row in rows:
            if row.service in SERVICES:
                first.setdefault(
                    (row.name, row.service),
                    AlertInfo(
                        name=row.name,
                        service=row.service,
                        severity=row.severity or "warning",
                        first_fired_at=row.starts_at,
                    ),
                )
    if not first:
        raise InvestigationError("incident has no alerts for a known service")
    return list(first.values())


def _store_replay_changes(sessions: SessionFactory, changes: list[Change]) -> None:
    """considered_changes needs change_events rows. Same IDs, inserted once."""
    if not changes:
        return
    rows = [
        {
            "id": uuid.UUID(c.id),
            "service": c.service,
            "kind": c.kind,
            "at": c.at,
            "old": redact_obj(c.old),
            "new": redact_obj(c.new),
            "revision": c.revision,
            "commit": c.commit,
            "namespace": REPLAY_NAMESPACE,
            "object_kind": c.object_kind,
            "object_name": c.object_name,
            "summary": "replayed from a bundle",
        }
        for c in changes
    ]
    with sessions.begin() as session:
        session.execute(
            insert(ChangeEvent)
            .values(rows)
            .on_conflict_do_nothing(index_elements=[ChangeEvent.id])
        )


def _store_evidence(
    sessions: SessionFactory, investigation_id: uuid.UUID, pack: EvidencePack
) -> None:
    with sessions.begin() as session:
        for entry in pack.index.values():
            session.add(EvidenceItem(investigation_id=investigation_id, **entry))


def _change_ids(pack: EvidencePack, changes: list[Change]) -> dict[str, uuid.UUID]:
    """Pack change evidence ID -> change_events ID."""
    known = {
        (c.service, c.kind, c.at, f"{c.object_kind}/{c.object_name}"): c.id
        for c in changes
    }
    out = {}
    for eid, entry in pack.index.items():
        if entry["type"] != "change":
            continue
        data = entry["summary"].get("data", {})
        key = (
            entry["service"],
            data.get("kind"),
            entry["ts_start"],
            data.get("object"),
        )
        if key in known:
            out[eid] = uuid.UUID(known[key])
    return out


# ------------------------------------------------------------------ Gemini


@dataclass(frozen=True)
class _Answer:
    result: InvestigationResult | None
    model: str
    degraded_reason: str | None = None
    fallback: bool = False


def degraded_reason(err: GeminiUnavailable) -> str:
    after = f"after {err.attempts} attempt{'' if err.attempts == 1 else 's'}"
    if err.reason == "circuit_open":
        return f"circuit open {after}" if err.attempts else "circuit open"
    if err.reason in ("quota_daily", "quota_rpm"):
        return "quota"
    if err.reason == "invalid_output":
        return "invalid output"
    if err.reason == "bad_request" or (
        err.reason == "http_error" and err.http_code not in RETRYABLE_HTTP
    ):
        return f"gemini rejected the request ({err.http_code})"
    if err.reason == "http_error":
        return f"gemini {err.http_code} {after}"
    if err.reason == "timeout":
        return f"gemini timeout {after}"
    if err.reason == "transport_error":
        return f"gemini transport error {after}"
    return f"gemini unavailable {after}"


def _primary_unavailable(err: GeminiUnavailable) -> bool:
    """The primary model was tried and did not answer: a fallback may help."""
    if err.attempts == 0:
        return False
    if err.reason == "http_error":
        return err.http_code in RETRYABLE_HTTP
    return err.reason in ("timeout", "transport_error", "circuit_open")


def _ask_gemini(
    sessions: SessionFactory,
    investigation_id: str,
    system: str,
    contents: str,
    fault: str | None = None,
) -> _Answer:
    config = _load_gemini_settings()
    sink = CombinedSink(JsonlSink(config.call_log_path), DbSink(sessions))
    forced: dict[str, Any] = {}
    if fault is not None:
        # No fallback (it would be a further attempt), a breaker and a rate limit of
        # its own, and the database only: the calls show there, marked by zeros.
        config = replace(config, fallback_enabled=False)
        sink = faults.UncountedSink(DbSink(sessions))
        forced = {
            "transport": faults.FaultTransport(fault),
            "breaker": _FAULT_BREAKER,
            "rate_limiter": RateLimiter(),
        }
    started = time.monotonic()

    def call(client: GeminiClient, role: str, attempts: int) -> InvestigationResult:
        return client.generate(
            role=role,
            system_instruction=system,
            contents=contents,
            budget=AttemptBudget(attempts, use_demo_reserve=False),
            purpose="investigate",
            investigation_id=investigation_id,
            response_model=InvestigationResult,
        )

    try:
        client = _make_client(config, sink=sink, **forced)
        result = call(client, "investigate", ATTEMPTS)
        return _Answer(result, config.model_investigate)
    except GeminiUnavailable as err:
        reason = degraded_reason(err)
        if fault is not None:
            reason = faults.labelled(reason)
        worst = RATE_WAIT_MAX_S + config.timeout_ms / 1000
        if not (
            config.fallback_enabled
            and _primary_unavailable(err)
            and config.model_light != config.model_investigate
            and time.monotonic() - started + worst <= STEP_LIMIT_S
        ):
            return _Answer(None, config.model_investigate, reason)
    try:
        client = _make_client(config, sink=sink, breaker=_FALLBACK_BREAKER)
        return _Answer(call(client, "light", 1), config.model_light, fallback=True)
    except GeminiUnavailable:
        return _Answer(
            None, config.model_investigate, f"{reason}; fallback model failed"
        )


# ------------------------------------------------------------------ results


def _verifier_section(verified: VerifiedResult, dropped_unique: int) -> dict:
    return {
        "hallucinated_dropped": verified.hallucinated_dropped,
        "dropped_unique": dropped_unique,
        "not_assessed_changes": list(verified.not_assessed),
        "hypotheses": [
            {
                "rank": h.rank,
                "status_reason": h.status_reason,
                "rules": [asdict(r) for r in h.rules],
                "contradictions": [
                    {**asdict(c), "evidence_ids": list(c.evidence_ids)}
                    for c in h.contradictions
                ],
                "confidence_breakdown": h.confidence.as_dict()["breakdown"],
                "blocked_action_reason": h.action.reason if h.action else None,
            }
            for h in verified.hypotheses
        ],
    }


def _uncertainty(verified: VerifiedResult) -> str:
    """The model's text plus one line per contradiction no evidence item can show."""
    lines = [verified.result.uncertainty]
    lines += [
        f"Verifier ({c.rule}, rank {h.rank}): {c.reason}"
        for h in verified.hypotheses
        for c in h.contradictions
        if not c.evidence_ids
    ]
    return "\n".join(lines)


def _store_result(
    sessions: SessionFactory,
    investigation_id: uuid.UUID,
    incident_id: str,
    verified: VerifiedResult,
    change_ids: dict[str, uuid.UUID],
    data_gaps: list[str],
    dropped_unique: int,
) -> None:
    answer = verified.result
    with sessions.begin() as session:
        for checked, said in zip(verified.hypotheses, answer.hypotheses, strict=True):
            row = Hypothesis(
                investigation_id=investigation_id,
                rank=checked.rank,
                service=checked.suspected_service,
                category=checked.fault_category,
                mechanism=said.mechanism,
                causality_note=said.causality_note,
                confirm_by=said.confirm_by,
                llm_confidence=checked.llm_confidence,
                final_score=checked.confidence.score,
                final_level=checked.confidence.level,
                status=checked.status,
                missing_evidence=list(checked.missing_evidence),
            )
            if hasattr(Hypothesis, "confidence_breakdown"):
                row.confidence_breakdown = checked.confidence.as_dict()["breakdown"]
            session.add(row)
            session.flush()
            for c in checked.citations:
                session.add(
                    HypothesisEvidence(
                        hypothesis_id=row.id,
                        investigation_id=investigation_id,
                        evidence_id=c.evidence_id,
                        relation=c.relation,
                        claim=c.claim,
                        verification=c.verification,
                    )
                )
            events.publish(
                session,
                incident_id,
                events.HYPOTHESIS_UPDATED,
                {
                    "investigation_id": str(investigation_id),
                    "hypothesis_id": str(row.id),
                    "rank": row.rank,
                    "status": row.status,
                },
            )
            action = checked.action
            if action is not None:
                action_row = Action(
                    incident_id=incident_id,
                    investigation_id=investigation_id,
                    hypothesis_id=row.id,
                    action_id=action.action_id,
                    target=action.target,
                    params=dict(action.params),
                    status=action.status,
                    risk=action.risk,
                    rationale=action.rationale,
                    expected_effect=action.expected_effect,
                )
                session.add(action_row)
                session.flush()
                events.publish(
                    session,
                    incident_id,
                    events.ACTION_UPDATED,
                    events.action_updated_payload(action_row.id, action.status),
                )

        for change in verified.considered_changes:
            event_id = change_ids.get(change.evidence_id)
            if event_id is None or session.get(ChangeEvent, event_id) is None:
                data_gaps = [
                    *data_gaps,
                    f"no change record for {change.evidence_id}: verdict not stored",
                ]
                continue
            session.add(
                ConsideredChange(
                    investigation_id=investigation_id,
                    change_event_id=event_id,
                    verdict=change.verdict,
                    reason=change.reason,
                    evidence_id=change.evidence_id,
                )
            )

        row = session.get(Investigation, investigation_id)
        row.summary = answer.summary
        row.uncertainty = _uncertainty(verified)
        row.recommended_next_step = answer.recommended_next_step
        row.symptom_services = list(answer.symptom_services)
        row.data_gaps = list(dict.fromkeys([*data_gaps, *answer.data_gaps]))
        row.result = {
            **answer.model_dump(mode="json"),
            "prompt_version": PROMPT_VERSION,
            "verifier": _verifier_section(verified, dropped_unique),
        }
        if hasattr(Investigation, "hallucinated_dropped"):
            row.hallucinated_dropped = verified.hallucinated_dropped


# ------------------------------------------------------------------ entry point


class _Clock:
    """One structured log line per step: ID, duration and counts only."""

    def __init__(self, investigation_id: str) -> None:
        self.investigation_id = investigation_id
        self.since = time.monotonic()

    def done(self, step: str, **counts: Any) -> None:
        now = time.monotonic()
        logger.info(
            "investigation.step_finished id=%s step=%s ms=%d %s",
            self.investigation_id,
            step,
            round((now - self.since) * 1000),
            " ".join(f"{k}={v}" for k, v in counts.items()),
        )
        self.since = now


def _collect(source: TelemetrySource, alerts: list[AlertInfo]) -> RawTelemetry:
    first = min(a.first_fired_at for a in alerts)
    if source.mode == "bundle":
        window = source.window()  # never the wall clock
    else:
        window = window_for_incident(first, source.now())
    raw, dropped = drop_tooling(collect_raw(source, window))
    if dropped:
        logger.warning("investigation.tooling_items_dropped count=%d", dropped)
    return raw


def _checked_prompt(pack: EvidencePack) -> tuple[str, str]:
    """(system instruction, contents), scanned exactly as they will be sent."""
    system = load_prompt()
    contents = CONTENTS_PREFIX + pack.canonical_json
    problems = payload_problems(system, contents)
    fatal = [p for p in problems if p.startswith(("canary", "run ID"))]
    if fatal:
        logger.error("investigation.payload_refused problems=%d", len(fatal))
        raise InvestigationError("redaction check failed")
    if problems:  # a leak word in telemetry: reported, not fatal
        logger.warning("investigation.payload_words %s", ", ".join(sorted(problems)))
    return system, contents


def investigate(
    *,
    investigation_id: str,
    incident_id: str,
    source: TelemetrySource,
    report_step: ReportStep,
    sessions: SessionFactory,
    settings: Settings,
) -> None:
    fault = faults.requested_fault(replay=source.mode == "bundle")
    # A test run must never spend quota, even one that does not know about Gemini
    # (any test that runs an investigate job reaches this code). A forced failure
    # sends nothing.
    if settings.env == "test" and _make_client is GeminiClient and fault is None:
        raise InvestigationError("real Gemini calls are off when RT_ENV=test")
    inv_id = uuid.UUID(str(investigation_id))
    clock = _Clock(str(inv_id))
    alerts = _read_alerts(sessions, incident_id)
    first_alert = min(a.first_fired_at for a in alerts)

    # ---- collecting
    report_step("collecting", {"source": source.mode})
    raw = _collect(source, alerts)
    if source.mode == "bundle":
        _store_replay_changes(sessions, raw.changes)
    baseline = choose_baseline(raw, first_alert)
    data_gaps = gaps_of(raw, baseline)
    _update(
        sessions,
        inv_id,
        window_start=raw.window.start,
        window_end=raw.window.end,
        coverage=coverage_of(raw),
        data_gaps=data_gaps,
    )
    clock.done("collecting", traces=len(raw.traces), changes=len(raw.changes))

    # ---- scoring and the pack
    report_step("scoring", None)
    edges = edges_of(raw)
    rca: RcaResult = score_candidates(to_rca_inputs(raw, baseline, edges))
    incident = IncidentInfo(
        incident_id=incident_id,
        window_start=raw.window.start,
        window_end=raw.window.end,
        alerts=alerts,
    )
    inputs = build_pack_inputs(raw, rca, baseline, incident, edges)
    pack = build_pack(inputs)
    system, contents = _checked_prompt(pack)  # before anything of it is stored
    data_gaps = [*data_gaps, *pack.data_gaps]
    _update(
        sessions,
        inv_id,
        candidates=[c.model_dump(mode="json") for c in inputs.candidates],
        pack_tokens=pack.tokens["total"],
        data_gaps=data_gaps,
    )
    _store_evidence(sessions, inv_id, pack)
    by_type = dict(sorted(Counter(e["type"] for e in pack.index.values()).items()))
    clock.done(
        "scoring",
        candidates=len(inputs.candidates),
        evidence=by_type,
        pack_tokens=pack.tokens["total"],
        baseline_min=baseline.minutes,
    )

    # ---- Gemini
    report_step("gemini", {"evidence": len(pack.index)})
    answer = _ask_gemini(sessions, str(inv_id), system, contents, fault)
    _update(sessions, inv_id, model=answer.model)
    clock.done(
        "gemini",
        model=answer.model,
        answered=answer.result is not None,
        fallback=answer.fallback,
    )

    if answer.result is None:
        reason = answer.degraded_reason
        _update(
            sessions,
            inv_id,
            result={"degraded_reason": reason},
            degraded_reason=reason,
        )
        report_step("degraded", {"degraded_reason": reason})
        clock.done("degraded", candidates=len(inputs.candidates), hypotheses=0)
        return

    # ---- verifying
    note = {"note": "fallback model"} if answer.fallback else None
    report_step("verifying", note)
    if answer.fallback:
        data_gaps = [*data_gaps, "answered by the fallback model"]
    verified = verify(
        answer.result,
        pack,
        rca,
        scoring_start=baseline.scoring_start,
        policy=verifier_policy_adapter(),
    )
    dropped_unique = len(cited_evidence_ids(answer.result) - pack.index.keys())
    original_ranks = sorted(h.rank for h in answer.result.hypotheses)
    _store_result(
        sessions,
        inv_id,
        incident_id,
        verified,
        _change_ids(pack, raw.changes),
        data_gaps,
        dropped_unique,
    )
    ranks = [h.rank for h in verified.hypotheses]
    clock.done(
        "verifying",
        hypotheses=len(verified.hypotheses),
        model_ranks=original_ranks,
        stored_ranks=ranks,
        hallucinated_dropped=verified.hallucinated_dropped,
        dropped_unique=dropped_unique,
    )
    report_step(
        "done",
        {
            "hypotheses": len(verified.hypotheses),
            "hallucinated_dropped": verified.hallucinated_dropped,
        },
    )
