"""RT: RootTrace's full pipeline (collect -> score -> pack -> Gemini -> verify), with
the same attempt budget as the product and no fallback model."""

from __future__ import annotations

import json

from alerts import DerivedAlerts
from answer import (
    Answer,
    Citation,
    Confidence,
    ConsideredChange,
    Hypothesis,
    ProposedAction,
    RankedCandidate,
)
from app.ai import investigator, pipeline
from app.ai.evidence_pack import estimate_tokens
from app.ai.llm_policy import AttemptBudget
from app.ai.prompting import PROMPT_VERSION, load_prompt
from app.telemetry.collect import RawTelemetry
from app.telemetry.source import TelemetrySource

from systems import (
    NOT_SENT,
    Context,
    Estimate,
    Job,
    Outcome,
    alerts_used,
    calls_of,
    is_quota,
    short,
    tokens_of,
)

RANKING_ROWS = 5


def _item_text(item: dict) -> str:
    """The cited pack item as a grader needs it: what, where, when and its numbers."""
    parts = [item["type"], item.get("service") or "-", item.get("summary", "")]
    if item.get("at"):
        parts.append(f"at {item['at']}")
    if item.get("data"):
        parts.append(json.dumps(item["data"], sort_keys=True, separators=(",", ":")))
    return short(" | ".join(parts))


def _citations(result: pipeline.PipelineResult) -> list[Citation]:
    """The verifier's citations, plus the model's invented ones (which it dropped).
    `exists` is looked up in the pack for every one, the verifier's included."""
    known = {item["id"]: item for item in result.pack.pack["evidence"]}
    originals = sorted(result.response.hypotheses, key=lambda h: h.rank)
    out: dict[tuple, Citation] = {}
    for said, checked in zip(originals, result.verified.hypotheses, strict=True):
        for c in checked.citations:
            item = known.get(c.evidence_id)
            out[(checked.rank, c.evidence_id, c.relation)] = Citation(
                hypothesis_rank=checked.rank,
                id=c.evidence_id,
                role=c.relation,
                verification=c.verification,
                exists=item is not None,
                source=c.source,
                claim=short(c.claim),
                item=None if item is None else _item_text(item),
            )
        for role, cited in (
            ("supports", said.supporting_evidence),
            ("contradicts", said.contradicting_evidence),
        ):
            for c in cited:
                if c.evidence_id not in known:
                    out[(checked.rank, c.evidence_id, role)] = Citation(
                        hypothesis_rank=checked.rank,
                        id=c.evidence_id,
                        role=role,
                        verification="hallucinated",
                        exists=False,
                        source="model",
                        claim=short(c.claim),
                    )
    return list(out.values())


def _verified_fields(result: pipeline.PipelineResult) -> dict:
    verified = result.verified
    items = {item["id"]: item for item in result.pack.pack["evidence"]}
    said = result.response.proposed_action
    action = verified.hypotheses[0].action
    # No verdict on a proposed action: an unsupported answer or no_clear_fault has none.
    refused = "none" if said.action_id == "none" else "blocked"
    return {
        "hypotheses": [
            Hypothesis(
                rank=h.rank,
                service=h.suspected_service,
                category=h.fault_category,
                confidence=Confidence(
                    score=h.confidence.score,
                    level=h.confidence.level,
                    source="computed",
                ),
                status=h.status,
            )
            for h in verified.hypotheses
        ],
        "citations": _citations(result),
        "considered_changes": [
            ConsideredChange(
                id=c.evidence_id,
                service=items[c.evidence_id].get("service"),
                verdict=c.verdict,
                reason=c.reason,
            )
            for c in verified.considered_changes
        ],
        "proposed_actions": [
            ProposedAction(
                action_id=said.action_id,
                target=said.target,
                status=refused if action is None else action.status,
            )
        ],
        "hallucinated_dropped": verified.hallucinated_dropped,
    }


class RT:
    name = "RT"
    uses_gemini = True
    max_attempts = investigator.ATTEMPTS
    prompt_version = PROMPT_VERSION

    def prompt_sha256(self) -> str:
        return pipeline.sha256(load_prompt())

    def estimate(
        self, source: TelemetrySource, raw: RawTelemetry, derived: DerivedAlerts
    ) -> Estimate:
        prepared = pipeline.prepare(source, derived.alerts)
        return Estimate(estimate_tokens(prepared.system + prepared.contents))

    def answer(
        self,
        job: Job,
        source: TelemetrySource,
        raw: RawTelemetry,
        derived: DerivedAlerts,
        context: Context,
    ) -> Outcome:
        result = pipeline.run_pipeline(
            source,
            derived.alerts,
            client=context.client,
            settings=context.settings,
            role=context.role,
            records=context.records,
            budget=AttemptBudget(context.attempts, use_demo_reserve=False),
            investigation_id=f"eval-{job.run_id}-RT-{job.repetition}",
            before_send=lambda p: context.before_send(
                estimate_tokens(p.system + p.contents)
            ),
        )
        calls = calls_of(result.calls) if context.send else []
        # An injected 429 is the failure under test, not a quota to stop for.
        injected = context.client.injected
        quota = context.send and not injected and is_quota(result.error)
        fields: dict = {"failures": list(result.failures)}
        if result.response is not None:
            fields |= {"status": "answered", **_verified_fields(result)}
        elif quota:
            fields["status"] = "not_run_quota"
        elif result.degraded:
            reason = result.degraded_reason if context.send else NOT_SENT
            fields |= {
                "status": "degraded",
                "degraded": True,
                "degraded_reason": reason,
                "failures": [reason],
                "rule_based_ranking": [
                    RankedCandidate(service=c.service, score=c.score)
                    for c in result.candidates[:RANKING_ROWS]
                ],
            }
        else:
            fields["status"] = "failed"
        pack_est = None if result.pack is None else result.pack.tokens["total"]
        answer = Answer(
            run_id=job.run_id,
            system=self.name,
            repetition=job.repetition,
            model=result.model,
            prompt_version=result.prompt_version,
            prompt_sha256=result.prompt_sha256,
            tokens=tokens_of(calls, pack_est),
            calls=calls,
            latency_s=round(sum(result.timings.values()), 3),
            alerts_used=alerts_used(derived),
            **fields,
        )
        return Outcome(answer, quota)
