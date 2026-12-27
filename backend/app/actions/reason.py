"""Does an action's reason still stand? The one check behind approve, execute and the send.

An action is proposed for one cause, found by one investigation, of one incident. A person or
a newer investigation can take that reason away at any time until the change is sent, so
the same check runs when the action is approved, when it is executed, and inside the
worker's fence just before the PATCH. After the PATCH nothing here applies.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.actions.catalog import resolve_configmap_name
from app.actions.configmap import (
    ConfigMapResolutionError,
    resolve_historical_configmap_change,
)
from app.actions.policy import HypothesisContext, PolicyDecision, evaluate_policy
from app.core import audit
from app.db.models import (
    Action,
    ChangeEvent,
    Hypothesis,
    Incident,
    Investigation,
    Review,
)
from app.reviews.newer_runs import (
    FINISHED_INVESTIGATION_STATUSES,
    newer_runs,
    replaced_by,
)

REASON_GONE_CODE = "action_reason_gone"
VERSION_REMOVED_RULE = "version_already_removed"
# The change watcher's kinds that edit the pod template (not scale, not configmap).
_TEMPLATE_CHANGES = ("rollout", "restart")


@dataclass(frozen=True)
class ReasonGone:
    """Why the action can no longer run: `rule` for machines, `message` for people."""

    rule: str
    message: str


_REJECTED = ReasonGone(
    "hypothesis_status_denied",
    "The cause was rejected, so this action can no longer run.",
)
_CORRECTED = ReasonGone(
    "hypothesis_category_corrected",
    "The cause was corrected to something else, so this action can no longer run.",
)


def _load_hypothesis_context(
    session: Session, hypothesis_id: uuid.UUID | None
) -> HypothesisContext | None:
    if hypothesis_id is None:
        return None
    hyp = session.get(Hypothesis, hypothesis_id)
    if hyp is None:
        return None
    corrected_service: str | None = None
    corrected_category: str | None = None
    if hyp.status == "human_corrected":
        rev = session.scalars(
            select(Review)
            .where(Review.hypothesis_id == hyp.id, Review.verdict == "correct")
            .order_by(Review.created_at.desc(), Review.id.desc())
            .limit(1)
        ).first()
        if rev is not None:
            corrected_service = rev.corrected_service
            corrected_category = rev.corrected_category
    return HypothesisContext(
        id=hyp.id,
        service=hyp.service,
        status=hyp.status,
        corrected_service=corrected_service,
        category=hyp.category,
        corrected_category=corrected_category,
    )


def action_policy_decision(session: Session, action: Action) -> PolicyDecision:
    return evaluate_policy(
        action_id=action.action_id,
        target=action.target,
        params=action.params,
        hypothesis=_load_hypothesis_context(session, action.hypothesis_id),
        require_hypothesis=(
            action.hypothesis_id is not None or action.action_id == "revert_configmap"
        ),
    )


def reason_gone(session: Session, action: Action) -> ReasonGone | None:
    """The refusal, or None when the action's reason still stands.

    The caller holds the lock on the action row. The rows this rests on are locked
    FOR SHARE until the caller's transaction ends, so whoever is changing one of them is
    waited for and counted, and whoever comes later waits for the caller.
    """
    _lock_reason(session, action)
    return find_reason_gone(session, action)


def _lock_reason(session: Session, action: Action) -> None:
    """Lock order: action (the caller), hypotheses, investigations, incident
    (report_step takes the last two in that order too)."""
    session.execute(
        select(Hypothesis.id)
        .join(Investigation, Investigation.id == Hypothesis.investigation_id)
        .where(Investigation.incident_id == action.incident_id)
        .order_by(Hypothesis.id)
        .with_for_update(read=True, of=Hypothesis)
    ).all()
    # Every investigation of the incident, so that a running one cannot finish between
    # this check and the end of the caller's transaction.
    session.execute(
        select(Investigation.id)
        .where(Investigation.incident_id == action.incident_id)
        .order_by(Investigation.id)
        .with_for_update(read=True)
    ).all()
    session.execute(
        select(Incident.id)
        .where(Incident.id == action.incident_id)
        .with_for_update(read=True)
    ).all()


def find_reason_gone(session: Session, action: Action) -> ReasonGone | None:
    """The same check without locks: for showing it, not for acting on it."""
    investigation_id = action.investigation_id
    hypothesis = None
    if action.hypothesis_id is not None:
        hypothesis = session.scalars(
            select(Hypothesis)
            .where(Hypothesis.id == action.hypothesis_id)
            .execution_options(populate_existing=True)
        ).one()
        gone = _cause_gone(session, action, hypothesis)
        if gone is not None:
            return gone
        investigation_id = hypothesis.investigation_id

    if investigation_id is not None:
        status = session.scalar(
            select(Investigation.status).where(Investigation.id == investigation_id)
        )
        if status not in FINISHED_INVESTIGATION_STATUSES:
            return ReasonGone(
                "investigation_not_finished",
                "The investigation did not finish, so this action cannot run.",
            )
    if hypothesis is not None:
        replaced = replaced_by(
            newer_runs(session, hypothesis.investigation_id),
            hypothesis.service,
            hypothesis.category,
        )
        if replaced is not None:
            return ReasonGone(replaced.rule, replaced.message)
        gone = _turned_down_since(session, action, hypothesis)
        if gone is not None:
            return gone

    incident_status = session.scalar(
        select(Incident.status).where(Incident.id == action.incident_id)
    )
    if incident_status == "resolved":
        return ReasonGone(
            "incident_resolved",
            "The incident is resolved, so this action can no longer run.",
        )
    expected = action.dry_run_diff.get("expected") if isinstance(action.dry_run_diff, Mapping) else None
    if action.action_id == "revert_configmap":
        # The hypothesis may have lost eligibility since the approval. Queueing
        # and both dispatch fences hold the reason locks while checking this.
        if action.status in ("approved", "executing"):
            decision = action_policy_decision(session, action)
            if not decision.allowed:
                return ReasonGone(decision.rule, decision.reason or "Policy denied execution.")
        return (
            configmap_history_gone(session, action, expected)
            or service_changed(session, action)
        )
    return version_already_removed(session, action, expected) or service_changed(
        session, action
    )


def _matches_own_configmap_restoration(
    ce: ChangeEvent, action: Action
) -> bool:
    """Return True only when ``ce`` is plausibly this action's own ConfigMap restoration."""
    expected = action.dry_run_diff.get("expected") if isinstance(action.dry_run_diff, Mapping) else None
    if not isinstance(expected, Mapping):
        return False
    ce_new = ce.new if isinstance(ce.new, Mapping) else {}
    ce_old = ce.old if isinstance(ce.old, Mapping) else {}
    ce_uid = ce_new.get("uid")
    if ce_uid is not None and ce_uid != expected.get("configmap_uid"):
        return False
    post_rv = (action.result or {}).get("post_patch_rv")
    ce_rv = ce_new.get("resource_version")
    if post_rv is not None and ce_rv is not None and str(ce_rv) != str(post_rv):
        return False

    changes = expected.get("changes")
    if not isinstance(changes, list) or not changes:
        return False
    old_data = ce_old.get("data")
    new_data = ce_new.get("data")
    if not isinstance(old_data, Mapping) or not isinstance(new_data, Mapping):
        return False

    expected_keys = {c["key"] for c in changes if isinstance(c, Mapping) and "key" in c}
    listed_keys = ce_new.get("changed_keys")
    if isinstance(listed_keys, list) and set(listed_keys) != expected_keys:
        return False

    for item in changes:
        if not isinstance(item, Mapping):
            return False
        key = item["key"]
        if old_data.get(key) != item["from_value"] or new_data.get(key) != item["to_value"]:
            return False
    return True


def service_changed(session: Session, action: Action) -> ReasonGone | None:
    """Was the target's pod template (or ConfigMap for revert_configmap) changed
    since the investigation looked at it?

    From the change watcher's rows: the cluster itself cannot tell when a rollback or
    a "clear" happened. Without `make rt-watcher` there is nothing to see here.
    """
    investigation_id = action.investigation_id
    if action.hypothesis_id is not None:
        investigation_id = session.scalar(
            select(Hypothesis.investigation_id).where(
                Hypothesis.id == action.hypothesis_id
            )
        )
    if investigation_id is None:
        return None
    # The run collects its evidence after it was queued.
    looked_at = (
        select(Investigation.created_at)
        .where(Investigation.id == investigation_id)
        .scalar_subquery()
    )
    changed = session.scalar(
        select(ChangeEvent.id)
        .where(
            ChangeEvent.service == action.target,
            ChangeEvent.object_kind == "Deployment",
            ChangeEvent.kind.in_(_TEMPLATE_CHANGES),
            ChangeEvent.at > looked_at,
        )
        .limit(1)
    )
    if changed is not None:
        return ReasonGone(
            "service_changed",
            "The service changed after this investigation. Run it again.",
        )

    if action.action_id == "revert_configmap":
        configmap_name = resolve_configmap_name(action.target)
        cm_query = (
            select(ChangeEvent)
            .where(
                ChangeEvent.kind == "configmap",
                ChangeEvent.at > looked_at,
                or_(
                    ChangeEvent.service == action.target,
                    ChangeEvent.object_name == configmap_name,
                )
                if configmap_name is not None
                else ChangeEvent.service == action.target,
            )
            .order_by(ChangeEvent.at.asc())
        )
        cm_events = list(session.scalars(cm_query))
        if cm_events:
            if action.patch_sent_at is None:
                return ReasonGone(
                    "config_resource_changed",
                    "The ConfigMap changed after this investigation. Run it again.",
                )
            # Exempt at most one event matching this action's own restoration.
            own_exempted = False
            for ce in cm_events:
                if not own_exempted and _matches_own_configmap_restoration(ce, action):
                    own_exempted = True
                    continue
                return ReasonGone(
                    "config_resource_changed",
                    "The ConfigMap changed independently after this investigation. Run it again.",
                )
    return None


def configmap_history_gone(
    session: Session,
    action: Action,
    expected: Mapping[str, Any] | None,
) -> ReasonGone | None:
    """Verify cited historical ConfigMap resolution and check duplicate/uncertain reverts."""
    try:
        resolved = resolve_historical_configmap_change(session, action)
    except ConfigMapResolutionError as err:
        return ReasonGone(err.code, err.message)

    if expected is not None and not isinstance(expected, Mapping):
        return ReasonGone("config_history_missing", "The ConfigMap plan is invalid.")
    expected_event_id = (expected or {}).get("change_event_id")
    if expected_event_id is not None and str(expected_event_id) != str(
        resolved.change_event_id
    ):
        return ReasonGone(
            "config_change_missing",
            "The approved ConfigMap change no longer matches the resolved history.",
        )

    if expected_event_id is not None:
        changes = [
            {"key": item.key, "from_value": item.new_value, "to_value": item.old_value}
            for item in resolved.key_changes
        ]
        if expected.get("changes") != changes:
            return ReasonGone(
                "config_value_changed",
                "The ConfigMap values no longer match the cited history.",
            )

    return configmap_change_already_reverted(
        session,
        action,
        change_event_id=str(resolved.change_event_id),
    )


def configmap_change_already_reverted(
    session: Session,
    action: Action,
    *,
    change_event_id: str,
) -> ReasonGone | None:
    """Refuse duplicate remediation when an earlier revert_configmap already ran or
    may have written to the cluster for the same historical change_event_id."""
    earlier = session.execute(
        select(
            Action.dry_run_diff,
            Action.result,
            Action.patch_sent_at,
            Action.restart_sent_at,
            Action.executed_at,
            Action.status,
            Action.incident_id,
        ).where(
            Action.id != action.id,
            Action.target == action.target,
            Action.action_id == "revert_configmap",
            Action.dry_run_diff.is_not(None),
        )
    )
    for (
        diff,
        result,
        patch_sent_at,
        restart_sent_at,
        executed_at,
        status,
        incident_id,
    ) in earlier:
        if status not in ("verified", "executed", "verification_failed", "executing") and incident_id != action.incident_id:
            continue
        earlier_expected = diff.get("expected") if isinstance(diff, Mapping) else None
        if not isinstance(earlier_expected, Mapping):
            continue
        if earlier_expected.get("change_event_id") != change_event_id:
            continue
        result_map = result or {}
        outcome = result_map.get("outcome")
        if (
            status == "failed"
            and outcome == "refused"
            and patch_sent_at is None
            and restart_sent_at is None
            and executed_at is None
        ):
            continue
        if (
            status == "verified"
            or result_map.get("configmap_restored") is True
            or result_map.get("applied") is True
        ):
            return ReasonGone(
                "config_already_reverted",
                f"An earlier remediation already reverted this ConfigMap change on {action.target}.",
            )
        if (
            patch_sent_at is not None
            or restart_sent_at is not None
            or executed_at is not None
            or outcome == "indeterminate"
            or status in ("executed", "executing", "verification_failed")
        ):
            return ReasonGone(
                "config_remediation_uncertain",
                f"An earlier remediation for this ConfigMap change on {action.target} may have modified the cluster and requires reconciliation.",
            )
    return None


def _turned_down_since(
    session: Session, action: Action, hypothesis: Hypothesis
) -> ReasonGone | None:
    """Since the action was proposed, a person confirmed another cause for the incident,
    or turned this same cause down where another run gave it."""
    cause = (hypothesis.service, hypothesis.category)
    verdicts = session.execute(
        select(Review.verdict, Hypothesis.service, Hypothesis.category)
        .join(Hypothesis, Hypothesis.id == Review.hypothesis_id)
        .join(Investigation, Investigation.id == Hypothesis.investigation_id)
        .where(
            Investigation.incident_id == action.incident_id,
            Hypothesis.id != hypothesis.id,
            Review.created_at > action.created_at,
        )
        .order_by(Review.created_at.desc(), Review.id.desc())
    )
    for verdict, service, category in verdicts:
        same = (service, category) == cause
        if verdict == "confirm" and not same:
            return ReasonGone(
                "other_cause_confirmed",
                "A person confirmed another cause, so this action can no longer run.",
            )
        if verdict != "confirm" and same:
            return _REJECTED if verdict == "reject" else _CORRECTED
    return None


def version_already_removed(
    session: Session, action: Action, expected: Mapping[str, Any] | None
) -> ReasonGone | None:
    """Would this rollback bring back a version that an earlier one took off the service?

    `expected` is the dry run's from/to revisions and images. The earlier rollbacks are
    the action rows whose change reached the cluster and was either verified or made in
    this incident: an unverified rollback elsewhere says nothing about the version.
    """
    to_images = (expected or {}).get("to_images")
    if not to_images:
        return None
    earlier = session.execute(
        select(
            Action.dry_run_diff,
            Action.result,
            Action.patch_sent_at,
            Action.executed_at,
            Action.status,
            Action.incident_id,
        ).where(
            Action.id != action.id,
            Action.target == action.target,
            Action.action_id == "rollback_deployment",
            Action.dry_run_diff.is_not(None),
        )
    )
    for diff, result, patch_sent_at, executed_at, status, incident_id in earlier:
        if status != "verified" and incident_id != action.incident_id:
            continue
        # Reconcile stores `applied` once it has looked at the cluster. Until then a
        # change that was sent counts as made.
        applied = (result or {}).get("applied")
        if applied is None:
            applied = patch_sent_at is not None or executed_at is not None
        removed = (diff or {}).get("expected") or {}
        if not applied or removed.get("from_images") != to_images:
            continue
        # A rollback between two revisions of one image says nothing against the image,
        # only against the revision it left.
        if (
            removed.get("to_images") != to_images
            or removed.get("from_revision") == expected["to_revision"]
        ):
            return ReasonGone(
                VERSION_REMOVED_RULE,
                f"An earlier rollback already removed the version of {action.target} "
                "that this action would bring back, so it cannot run.",
            )
    return None


def record_refusal(
    session: Session,
    action: Action,
    gone: ReasonGone,
    *,
    attempted: str,
    previous_status: str,
    user_id: uuid.UUID | None = None,
    at: datetime | None = None,
) -> None:
    """The audit row of a refusal by this check. Does not commit."""
    audit.record(
        session,
        actor="system",  # the person asked for the opposite; actor_user_id says who
        actor_user_id=user_id,
        event="action.blocked",
        entity="action",
        entity_id=str(action.id),
        payload={
            "action_id": action.action_id,
            "target": action.target,
            "attempted": attempted,
            "rule": gone.rule,
            "reason": gone.message,
            "previous_status": previous_status,
            "new_status": action.status,
        },
        at=at,
    )


def _cause_gone(
    session: Session, action: Action, hypothesis: Hypothesis
) -> ReasonGone | None:
    if hypothesis.status == "human_rejected":
        return _REJECTED
    if hypothesis.status == "unsupported":
        return ReasonGone(
            "hypothesis_status_denied",
            "The evidence does not support the cause, so this action can no longer run.",
        )
    if hypothesis.status != "human_corrected":
        return None

    corrected_service = session.scalars(
        select(Review.corrected_service)
        .where(Review.hypothesis_id == hypothesis.id, Review.verdict == "correct")
        .order_by(Review.created_at.desc(), Review.id.desc())
        .limit(1)
    ).first()
    if corrected_service is None:
        rule = "hypothesis_review_missing"
    elif corrected_service != action.target:
        rule = "hypothesis_target_mismatch"
    elif corrected_service == hypothesis.service:
        # A correction always changes something, so here the category changed: the action
        # was proposed for another kind of fault in the same service.
        rule = "hypothesis_category_corrected"
    else:
        return None  # the correction names the very service the action is for
    return ReasonGone(rule, _CORRECTED.message)
