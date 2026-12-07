"""Deterministic policy engine for remediation actions."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from app.actions.catalog import (
    ACTION_CATALOG,
    ActionCatalogEntry,
    validate_action_params,
)
from app.core import domain

if TYPE_CHECKING:
    from app.ai.verifier import ActionRequest

ALLOWED_HYPOTHESIS_STATUSES: frozenset[str] = frozenset(
    {
        "evidence_verified",
        "human_confirmed",
        "human_corrected",
    }
)

DENIED_HYPOTHESIS_STATUSES: frozenset[str] = frozenset(
    {
        "proposed",
        "unsupported",
        "human_rejected",
        "remediation_inconclusive",
        "confirmed_by_remediation",
    }
)


@dataclass(frozen=True)
class HypothesisContext:
    """Snapshot of a linked hypothesis (and human correction if applicable)."""

    id: uuid.UUID
    service: str
    status: str
    corrected_service: str | None = None


@dataclass(frozen=True)
class PolicyDecision:
    """Structured allow/deny outcome from the action policy engine."""

    allowed: bool
    reason: str | None
    action_id: str
    target: str
    rule: str


def _deny(action_id: str, target: str, rule: str, reason: str) -> PolicyDecision:
    return PolicyDecision(
        allowed=False,
        reason=reason,
        action_id=action_id,
        target=target,
        rule=rule,
    )


def evaluate_policy(
    *,
    action_id: str,
    target: str,
    params: Mapping[str, Any] | None = None,
    hypothesis: HypothesisContext | None = None,
    require_hypothesis: bool = False,
    catalog: Mapping[str, ActionCatalogEntry] = ACTION_CATALOG,
) -> PolicyDecision:
    """Evaluate catalog, RBAC target, parameter, and hypothesis rules.

    Pure and deterministic: performs no I/O and executes nothing.
    """
    if "delete" in action_id.lower():
        return _deny(
            action_id, target, "deny_delete_action", "delete actions are refused"
        )

    entry = catalog.get(action_id)
    if entry is None:
        return _deny(
            action_id,
            target,
            "unknown_action",
            f"action {action_id!r} is not in the action catalog",
        )

    if action_id == "scale_deployment" and isinstance(params, Mapping):
        replicas = params.get("replicas")
        if not isinstance(replicas, bool) and replicas == 0:
            return _deny(
                action_id,
                target,
                "deny_scale_to_zero",
                "scaling to 0 is refused",
            )

    if not entry.supported:
        return _deny(
            action_id,
            target,
            "unsupported_action",
            f"action {action_id!r} is not supported in MVP",
        )

    if target == "postgres":
        return _deny(
            action_id,
            target,
            "rbac_protected_target",
            "target 'postgres' is protected and cannot be modified by executor RBAC",
        )

    if target not in domain.SERVICES or target not in entry.allowed_targets:
        return _deny(
            action_id,
            target,
            "target_not_allowed",
            f"target {target!r} is not permitted for action {action_id!r}",
        )

    param_errors = validate_action_params(entry, params)
    if param_errors:
        return _deny(
            action_id,
            target,
            "invalid_params",
            "; ".join(param_errors),
        )

    if require_hypothesis and hypothesis is None:
        return _deny(
            action_id,
            target,
            "hypothesis_missing",
            "linked hypothesis record not found",
        )

    if hypothesis is not None:
        if hypothesis.status in DENIED_HYPOTHESIS_STATUSES:
            return _deny(
                action_id,
                target,
                "hypothesis_status_denied",
                f"cannot approve action for hypothesis with status {hypothesis.status!r}",
            )
        if hypothesis.status not in ALLOWED_HYPOTHESIS_STATUSES:
            return _deny(
                action_id,
                target,
                "hypothesis_status_denied",
                f"unrecognized hypothesis status {hypothesis.status!r}",
            )

        effective_service = hypothesis.service
        if hypothesis.status == "human_corrected":
            if hypothesis.corrected_service is None:
                return _deny(
                    action_id,
                    target,
                    "hypothesis_review_missing",
                    "human_corrected hypothesis has no Review.corrected_service",
                )
            effective_service = hypothesis.corrected_service

        if target != effective_service:
            return _deny(
                action_id,
                target,
                "hypothesis_target_mismatch",
                f"target {target!r} does not match hypothesis service {effective_service!r}",
            )

    return PolicyDecision(
        allowed=True,
        reason=None,
        action_id=action_id,
        target=target,
        rule="allowed",
    )


def verifier_policy_adapter(
    catalog: Mapping[str, ActionCatalogEntry] = ACTION_CATALOG,
) -> Callable[[ActionRequest], str | None]:
    """Return a Policy callable compatible with ``app.ai.verifier.Policy``."""

    def _policy(request: ActionRequest) -> str | None:
        decision = evaluate_policy(
            action_id=request.action_id,
            target=request.target,
            params=request.params,
            hypothesis=HypothesisContext(
                id=uuid.UUID(int=0),
                service=request.suspected_service,
                status="evidence_verified",
            ),
            catalog=catalog,
        )
        return None if decision.allowed else decision.reason

    return _policy
