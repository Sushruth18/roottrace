"""InvestigationResult: the structured answer Gemini must return (blueprint Phase 5).

Until the agreed JSON Schema lands in contracts/schemas/, these models are the
contract. Gemini reads every Field description, so keep them short and precise.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Services = Literal[
    "gateway", "auth", "catalog", "order", "payment", "inventory", "postgres"
]

Category = Literal[
    "deployment_regression",
    "config_error",
    "memory_exhaustion",
    "cpu_saturation",
    "network_latency",
    "dependency_unavailable",
    "database_connectivity",
    "database_slow_query",
    "pod_failure",
    "no_clear_fault",
    "unknown",
]

Level = Literal["low", "medium", "high"]


class Citation(BaseModel):
    evidence_id: str = Field(
        description="ID of an evidence item from the pack, e.g. E-M-004. Never invent IDs."
    )
    claim: str = Field(description="What this evidence item shows, in one sentence.")


class Hypothesis(BaseModel):
    rank: int = Field(
        description="1 = most likely origin. Ranks are unique and start at 1."
    )
    suspected_service: Services = Field(
        description="Service where the problem originates (not where symptoms surface)."
    )
    fault_category: Category = Field(
        description="Best-fitting category for the origin problem."
    )
    mechanism: str = Field(
        description="How the origin problem produces the observed symptoms, step by step."
    )
    supporting_evidence: list[Citation] = Field(
        description="Evidence items that support this hypothesis."
    )
    contradicting_evidence: list[Citation] = Field(
        default_factory=list,
        description="Evidence items that argue against this hypothesis.",
    )
    missing_evidence: list[str] = Field(
        default_factory=list,
        description="Evidence that would confirm or refute this hypothesis but is not in the pack.",
    )
    related_change_ids: list[str] = Field(
        default_factory=list,
        description="IDs of change evidence items (E-C-...) tied to this hypothesis.",
    )
    causality_note: str = Field(
        description="Why this is cause rather than correlation (timing, version split, trace origin)."
    )
    confidence: Level = Field(
        description="Confidence in this hypothesis given the evidence."
    )
    confirm_by: str = Field(
        description="One concrete check a human can run to confirm it."
    )


class ConsideredChange(BaseModel):
    evidence_id: str = Field(
        description="ID of a change evidence item (E-C-...) from the pack."
    )
    verdict: Literal["likely_causal", "coincidental", "insufficient_evidence"] = Field(
        description="Whether this change plausibly caused the incident."
    )
    reason: str = Field(
        description="Evidence-based reason for the verdict, citing IDs."
    )


class EvidenceRequest(BaseModel):
    tool: Literal[
        "get_logs", "get_trace", "get_metric", "get_k8s_events", "get_change_diff"
    ] = Field(description="Tool that would fetch the missing evidence.")
    service: Services = Field(description="Service to query.")
    detail: str = Field(
        description="What exactly to fetch and why it would change the ranking."
    )


class ProposedAction(BaseModel):
    action_id: Literal[
        "rollback_deployment",
        "restart_deployment",
        "scale_deployment",
        "revert_configmap",
        "none",
    ] = Field(description="Remediation for a human to approve. Use 'none' if unsure.")
    target: Services = Field(description="Service the action applies to.")
    rationale: str = Field(
        description="Why this action addresses the rank-1 hypothesis."
    )
    expected_effect: str = Field(
        description="Observable change expected if the action works."
    )
    risk: Level = Field(description="Risk of the action to the running system.")


class InvestigationResult(BaseModel):
    summary: str = Field(
        description="Two or three sentences: what happened and the likely origin."
    )
    symptom_services: list[Services] = Field(
        description="Services showing symptoms (alerts, errors) that are not the origin."
    )
    hypotheses: list[Hypothesis] = Field(
        min_length=1,
        max_length=3,
        description="One to three ranked origin hypotheses, most likely first.",
    )
    considered_changes: list[ConsideredChange] = Field(
        default_factory=list,
        description="A verdict for every change in the pack not already explained by a hypothesis.",
    )
    data_gaps: list[str] = Field(
        default_factory=list,
        description="Telemetry that was missing or unusable for this investigation.",
    )
    uncertainty: str = Field(description="What could make the rank-1 hypothesis wrong.")
    evidence_requests: list[EvidenceRequest] = Field(
        default_factory=list,
        max_length=3,
        description="Up to three follow-up fetches that would most reduce uncertainty.",
    )
    recommended_next_step: str = Field(
        description="The single next step for the on-call human."
    )
    proposed_action: ProposedAction = Field(
        description="Remediation proposal; a human must approve it."
    )


def cited_evidence_ids(result: InvestigationResult) -> set[str]:
    """Every evidence ID the answer refers to (citations, change links, change verdicts)."""
    ids: set[str] = set()
    for hyp in result.hypotheses:
        ids.update(c.evidence_id for c in hyp.supporting_evidence)
        ids.update(c.evidence_id for c in hyp.contradicting_evidence)
        ids.update(hyp.related_change_ids)
    ids.update(c.evidence_id for c in result.considered_changes)
    return ids


# Pydantic metadata Gemini does not need; dropped from the flattened variant.
_DROP_WHEN_FLAT = {"title", "$defs"}


def _flatten(node: Any, defs: dict[str, Any], stack: tuple[str, ...] = ()) -> Any:
    if isinstance(node, list):
        return [_flatten(item, defs, stack) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        name = node["$ref"].rsplit("/", 1)[-1]
        if name in stack:
            raise ValueError(f"recursive schema cannot be flattened: {name}")
        # Sibling keys next to $ref (e.g. a field description) override the definition's.
        merged = {**defs[name], **{k: v for k, v in node.items() if k != "$ref"}}
        return _flatten(merged, defs, (*stack, name))
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in _DROP_WHEN_FLAT:
            continue
        if key == "properties":  # keys here are field names, not schema keywords
            out[key] = {name: _flatten(sub, defs, stack) for name, sub in value.items()}
        else:
            out[key] = _flatten(value, defs, stack)
    return out


def gemini_response_schema(flatten: bool = False) -> dict[str, Any]:
    """JSON Schema for GenerateContentConfig.response_json_schema.

    flatten=False: Pydantic's schema as-is ($defs/$ref, titles).
    flatten=True: every $ref inlined, $defs and auto-generated titles removed.
    """
    schema = InvestigationResult.model_json_schema()
    if not flatten:
        return schema
    return _flatten(schema, schema.get("$defs", {}))
