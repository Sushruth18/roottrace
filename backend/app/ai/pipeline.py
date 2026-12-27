"""The investigation without a database: telemetry source + alerts -> verified answer.

The same steps as investigator.investigate(), made of the investigator's own parts, for
devrun and the evaluation harness:

    collect -> baseline -> edges -> score -> pack -> prompt check -> Gemini -> verify

No database, no step reporting and no fallback model. The caller gives the alert list,
chooses the model role and owns the client and its attempt budget. This module reads
no evaluation data and logs no prompt, response or secret.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from app.actions.policy import verifier_policy_adapter
from app.ai import faults, investigator, verifier
from app.ai.evidence_pack import EvidencePack, build_pack
from app.ai.gemini_client import GeminiClient
from app.ai.llm_calls import InMemorySink, LlmCall
from app.ai.llm_config import GeminiSettings
from app.ai.llm_policy import AttemptBudget, GeminiUnavailable
from app.ai.pack_collect import build_pack_inputs, edges_of
from app.ai.pack_inputs import AlertInfo, IncidentInfo
from app.ai.prompting import PROMPT_VERSION
from app.ai.rca_adapter import choose_baseline, to_rca_inputs
from app.ai.schemas import InvestigationResult
from app.rca.scoring import score_candidates
from app.rca.types import CandidateScore, RcaResult
from app.telemetry.source import TelemetrySource

INCIDENT_ID = "INC-0001"  # never a run ID: the pack must not carry one


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Evidence:
    pack: EvidencePack
    rca: RcaResult
    scoring_start: datetime


@dataclass(frozen=True)
class Prepared:
    """Everything before the Gemini call, exactly as it will be sent."""

    evidence: Evidence
    system: str
    contents: str


@dataclass(frozen=True)
class PipelineResult:
    model: str
    prompt_version: str
    prompt_sha256: str | None = None  # of the system instruction
    rendered_sha256: str | None = None  # of the system instruction and the contents
    pack: EvidencePack | None = None
    candidates: tuple[CandidateScore, ...] = ()  # rca's ranking, not hypotheses
    response: InvestigationResult | None = None  # as the model answered
    verified: verifier.VerifiedResult | None = None
    calls: tuple[LlmCall, ...] = ()
    timings: dict[str, float] = field(default_factory=dict)  # seconds
    degraded: bool = False  # no model answer; candidates only
    degraded_reason: str | None = None
    error: GeminiUnavailable | None = None
    failures: tuple[str, ...] = ()


def build_evidence(source: TelemetrySource, alerts: Sequence[AlertInfo]) -> Evidence:
    """collect -> baseline -> edges -> score -> pack."""
    if not alerts:
        raise investigator.InvestigationError(
            "incident has no alerts for a known service"
        )
    raw = investigator._collect(source, list(alerts))
    baseline = choose_baseline(raw, min(a.first_fired_at for a in alerts))
    edges = edges_of(raw)
    rca = score_candidates(to_rca_inputs(raw, baseline, edges))
    incident = IncidentInfo(
        incident_id=INCIDENT_ID,
        window_start=raw.window.start,
        window_end=raw.window.end,
        alerts=list(alerts),
    )
    pack = build_pack(build_pack_inputs(raw, rca, baseline, incident, edges))
    return Evidence(pack, rca, baseline.scoring_start)


def prepare(source: TelemetrySource, alerts: Sequence[AlertInfo]) -> Prepared:
    """build_evidence plus the prompt and its checks. Raises InvestigationError."""
    evidence = build_evidence(source, alerts)
    system, contents = investigator._checked_prompt(evidence.pack)
    return Prepared(evidence, system, contents)


def generate(
    system: str,
    contents: str,
    *,
    client: GeminiClient,
    role: str,
    budget: AttemptBudget,
    investigation_id: str | None = None,
) -> InvestigationResult:
    """The investigate call. Raises GeminiUnavailable."""
    return client.generate(
        role=role,
        system_instruction=system,
        contents=contents,
        budget=budget,
        purpose="investigate",
        investigation_id=investigation_id,
        response_model=InvestigationResult,
    )


def verify_answer(
    evidence: Evidence, answer: InvestigationResult
) -> verifier.VerifiedResult:
    return verifier.verify(
        answer,
        evidence.pack,
        evidence.rca,
        scoring_start=evidence.scoring_start,
        policy=verifier_policy_adapter(),
    )


def run_pipeline(
    source: TelemetrySource,
    alerts: Sequence[AlertInfo],
    *,
    client: GeminiClient,
    settings: GeminiSettings,
    role: str,
    records: InMemorySink,
    budget: AttemptBudget | None = None,
    investigation_id: str | None = None,
    before_send: Callable[[Prepared], object] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> PipelineResult:
    """One investigation with one model call (more only if attempts fail).

    `records` is an InMemorySink the client writes to: the calls come from it.
    `before_send` runs between the pack and the call (pacing); it is not timed.
    A model that does not answer gives degraded=True; a prompt that may not be sent
    gives a failure. Anything else raises.
    """
    model = settings.model_for(role)
    budget = budget or AttemptBudget(investigator.ATTEMPTS, use_demo_reserve=False)
    started = clock()
    try:
        prepared = prepare(source, alerts)
    except investigator.InvestigationError as err:
        return PipelineResult(
            model=model,
            prompt_version=PROMPT_VERSION,
            timings={"evidence": clock() - started},
            failures=(str(err),),
        )
    timings = {"evidence": clock() - started}
    evidence = prepared.evidence
    common = {
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "prompt_sha256": sha256(prepared.system),
        "rendered_sha256": sha256(f"{prepared.system}\n{prepared.contents}"),
        "pack": evidence.pack,
        "candidates": evidence.rca.candidates,
        "timings": timings,
    }
    if before_send is not None:
        before_send(prepared)

    already = len(records.calls)
    started = clock()
    try:
        response = generate(
            prepared.system,
            prepared.contents,
            client=client,
            role=role,
            budget=budget,
            investigation_id=investigation_id,
        )
    except GeminiUnavailable as err:
        timings["gemini"] = clock() - started
        reason = investigator.degraded_reason(err)
        if client.injected:
            reason = faults.labelled(reason)
        return PipelineResult(
            **common,
            calls=tuple(records.calls[already:]),
            degraded=True,
            degraded_reason=reason,
            error=err,
            failures=(reason,),
        )
    timings["gemini"] = clock() - started
    started = clock()
    verified = verify_answer(evidence, response)
    timings["verify"] = clock() - started
    return PipelineResult(
        **common,
        response=response,
        verified=verified,
        calls=tuple(records.calls[already:]),
    )
