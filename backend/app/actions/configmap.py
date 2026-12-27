"""Historical ConfigMap change resolution and safe key-level restoration planning.

Resolves the authoritative ``change_events`` record for a ``revert_configmap`` action
strictly from the current hypothesis's own supporting citations or related change
references -> ``considered_changes`` -> ``change_events``. Uncited considered changes,
cross-investigation references, missing previous values, redacted/sensitive values,
and drifted or ambiguous changes are refused without exposing secret material.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.actions.catalog import resolve_configmap_name
from app.ai.redaction import TAG_RE, redact
from app.db.models import (
    Action,
    ChangeEvent,
    ConsideredChange,
    EvidenceItem,
    Hypothesis,
    HypothesisEvidence,
    Investigation,
    Review,
)

DEFAULT_NAMESPACE = "shop"

CONFIGMAP_REFUSAL_CODES = frozenset(
    {
        "config_change_missing",
        "config_change_ambiguous",
        "config_history_missing",
        "config_target_mismatch",
        "config_value_missing",
        "config_value_changed",
        "config_resource_changed",
        "config_resource_recreated",
        "config_no_changes",
        "config_restore_unsupported",
    }
)

_SENSITIVE_KEY_RE = re.compile(
    r"(?:^|[._-])("
    r"password|passwd|pwd|secret|token|api[_-]?key|private[_-]?key|"
    r"credential|credentials|signing[_-]?key|auth[_-]?key|client[_-]?secret|"
    r"dsn|connection[_-]?string|cookie|session"
    r")(?:$|[._-])",
    re.IGNORECASE,
)


class ConfigMapResolutionError(ValueError):
    """Structured refusal when historical ConfigMap state cannot be safely resolved."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class KeyChange:
    """One safely revertible key replacement from historical ConfigMap state."""

    key: str
    old_value: str
    new_value: str


@dataclass(frozen=True)
class HistoricalConfigMapChange:
    """Verified single historical ConfigMap change referenced by a hypothesis."""

    change_event_id: uuid.UUID
    service: str
    configmap_name: str
    deployment_name: str
    namespace: str
    observed_at: datetime
    recorded_uid: str | None
    recorded_resource_version: str | None
    key_changes: tuple[KeyChange, ...]


@dataclass(frozen=True)
class ConfigMapRestorePlan:
    """Exact key-level ConfigMap patch plan validated against live cluster data."""

    service: str
    configmap_name: str
    deployment_name: str
    namespace: str
    change_event_id: uuid.UUID
    live_uid: str | None
    live_resource_version: str | None
    key_changes: tuple[KeyChange, ...]
    patch_data: dict[str, str]
    restart_required: bool = True


def _is_redacted_value(value: str) -> bool:
    return bool(TAG_RE.search(value) or "[REDACTED:" in value.upper())


def _is_sensitive_key(key: str) -> bool:
    return bool(_SENSITIVE_KEY_RE.search(key))


def _has_sensitive_value(value: str) -> bool:
    return bool(redact(value).counts_by_type)


def validate_configmap_key_change(
    key: Any,
    old_value: Any,
    new_value: Any,
    *,
    configmap_name: str = "ConfigMap",
) -> None:
    """Validate that a single key change is non-empty, string-typed, distinct, and safe."""
    if not isinstance(key, str) or not key:
        raise ConfigMapResolutionError(
            "config_history_missing",
            f"ConfigMap key on {configmap_name} must be a non-empty string.",
        )
    if not isinstance(old_value, str) or not isinstance(new_value, str):
        raise ConfigMapResolutionError(
            "config_history_missing",
            f"Values for key {key!r} on {configmap_name} must be strings.",
        )
    if _is_redacted_value(old_value) or _is_redacted_value(new_value):
        raise ConfigMapResolutionError(
            "config_history_missing",
            f"Historical value for key {key!r} on {configmap_name} is redacted or incomplete and cannot be restored.",
        )
    if (
        _is_sensitive_key(key)
        or _has_sensitive_value(old_value)
        or _has_sensitive_value(new_value)
    ):
        raise ConfigMapResolutionError(
            "config_restore_unsupported",
            f"Key {key!r} on {configmap_name} contains sensitive configuration and cannot be reverted automatically.",
        )
    if old_value == new_value:
        raise ConfigMapResolutionError(
            "config_no_changes",
            f"Key {key!r} on {configmap_name} has identical old and new values.",
        )


def _effective_hypothesis_service(session: Session, hypothesis: Hypothesis) -> str:
    if hypothesis.status == "human_corrected":
        rev = session.scalars(
            select(Review)
            .where(Review.hypothesis_id == hypothesis.id, Review.verdict == "correct")
            .order_by(Review.created_at.desc(), Review.id.desc())
            .limit(1)
        ).first()
        if rev is not None and rev.corrected_service is not None:
            return rev.corrected_service
    return hypothesis.service


def _matching_result_hypothesis(
    investigation: Investigation, hypothesis: Hypothesis
) -> Mapping[str, Any] | None:
    result = investigation.result
    if not isinstance(result, Mapping):
        return None
    raw_hyps = result.get("hypotheses")
    if not isinstance(raw_hyps, list):
        return None
    for entry in raw_hyps:
        if not isinstance(entry, Mapping):
            continue
        if entry.get("rank") != hypothesis.rank:
            continue
        service = entry.get("suspected_service")
        if service is not None and service != hypothesis.service:
            continue
        category = entry.get("fault_category")
        if category is not None and category != hypothesis.category:
            continue
        return entry
    return None


def _cited_evidence_ids(
    hypothesis: Hypothesis,
    investigation: Investigation,
    he_rows: list[HypothesisEvidence],
) -> list[str]:
    excluded: set[str] = {
        row.evidence_id
        for row in he_rows
        if row.relation == "contradicts"
        or row.verification in ("hallucinated", "contradicted")
    }
    supported: list[str] = [
        row.evidence_id
        for row in he_rows
        if row.relation == "supports"
        and row.verification not in ("hallucinated", "contradicted")
        and row.evidence_id not in excluded
    ]

    result_hyp = _matching_result_hypothesis(investigation, hypothesis)
    related: list[str] = []
    if result_hyp is not None:
        raw_contra = result_hyp.get("contradicting_evidence")
        if isinstance(raw_contra, list):
            for item in raw_contra:
                if isinstance(item, Mapping):
                    eid = item.get("evidence_id")
                    if isinstance(eid, str):
                        excluded.add(eid)
        raw_related = result_hyp.get("related_change_ids")
        if isinstance(raw_related, list):
            for cid in raw_related:
                if isinstance(cid, str) and cid not in excluded:
                    related.append(cid)

    return list(
        dict.fromkeys(
            eid for eid in (*supported, *related) if eid not in excluded
        )
    )


def _extract_key_changes(
    event: ChangeEvent,
    *,
    configmap_name: str,
) -> tuple[KeyChange, ...]:
    old_payload = event.old
    new_payload = event.new
    if not isinstance(old_payload, Mapping) or not isinstance(new_payload, Mapping):
        raise ConfigMapResolutionError(
            "config_history_missing",
            f"Recorded change history for {configmap_name} is missing old or new state.",
        )
    if (
        old_payload.get("redacted") is True
        or new_payload.get("redacted") is True
        or old_payload.get("incomplete") is True
        or new_payload.get("incomplete") is True
    ):
        raise ConfigMapResolutionError(
            "config_history_missing",
            f"Recorded change history for {configmap_name} is marked incomplete or redacted.",
        )

    old_data = old_payload.get("data")
    new_data = new_payload.get("data")
    if not isinstance(old_data, Mapping) or not isinstance(new_data, Mapping):
        raise ConfigMapResolutionError(
            "config_history_missing",
            f"Recorded change history for {configmap_name} does not contain ConfigMap data.",
        )

    raw_changed_keys = new_payload.get("changed_keys")
    listed_changed_keys: set[str] | None = None
    if raw_changed_keys is not None:
        if not isinstance(raw_changed_keys, list) or not all(
            isinstance(item, str) for item in raw_changed_keys
        ):
            raise ConfigMapResolutionError(
                "config_history_missing",
                f"Recorded changed_keys metadata for {configmap_name} is invalid.",
            )
        listed_changed_keys = set(raw_changed_keys)

    if not all(isinstance(k, str) for k in old_data) or not all(
        isinstance(k, str) for k in new_data
    ):
        raise ConfigMapResolutionError(
            "config_history_missing",
            f"Recorded ConfigMap keys for {configmap_name} must be strings.",
        )

    diff_keys = {
        key for key in (*old_data, *new_data) if old_data.get(key) != new_data.get(key)
    }
    candidate_keys = sorted(diff_keys | (listed_changed_keys or set()))
    if not candidate_keys:
        raise ConfigMapResolutionError(
            "config_no_changes",
            f"Cited change for {configmap_name} has no configuration differences to revert.",
        )

    key_changes: list[KeyChange] = []
    for key in candidate_keys:
        if key in old_data and key not in new_data:
            raise ConfigMapResolutionError(
                "config_restore_unsupported",
                f"Key {key!r} on {configmap_name} was deleted; only value replacements can be reverted.",
            )
        if key not in old_data or old_data[key] is None:
            raise ConfigMapResolutionError(
                "config_value_missing",
                f"Previous value for key {key!r} on {configmap_name} is missing from recorded history.",
            )
        if key not in new_data or new_data[key] is None:
            raise ConfigMapResolutionError(
                "config_value_missing",
                f"Changed value for key {key!r} on {configmap_name} is missing from recorded history.",
            )

        old_val = old_data[key]
        new_val = new_data[key]
        if not isinstance(old_val, str) or not isinstance(new_val, str):
            raise ConfigMapResolutionError(
                "config_history_missing",
                f"Historical values for key {key!r} on {configmap_name} must be plain strings.",
            )
        if _is_redacted_value(old_val) or _is_redacted_value(new_val):
            raise ConfigMapResolutionError(
                "config_history_missing",
                f"Historical value for key {key!r} on {configmap_name} is redacted or incomplete and cannot be restored.",
            )
        if (
            _is_sensitive_key(key)
            or _has_sensitive_value(old_val)
            or _has_sensitive_value(new_val)
        ):
            raise ConfigMapResolutionError(
                "config_restore_unsupported",
                f"Key {key!r} on {configmap_name} contains sensitive configuration and cannot be reverted automatically.",
            )
        if old_val != new_val:
            key_changes.append(KeyChange(key=key, old_value=old_val, new_value=new_val))

    if not key_changes:
        raise ConfigMapResolutionError(
            "config_no_changes",
            f"Cited change for {configmap_name} has no changed keys to revert.",
        )

    if listed_changed_keys is not None and listed_changed_keys != {
        kc.key for kc in key_changes
    }:
        raise ConfigMapResolutionError(
            "config_history_missing",
            f"Recorded changed_keys metadata for {configmap_name} does not match recorded data changes.",
        )

    return tuple(key_changes)


def _check_no_later_configmap_events(
    session: Session,
    event: ChangeEvent,
    *,
    service: str,
    configmap_name: str,
    namespace: str,
    key_changes: tuple[KeyChange, ...],
    before_or_at: datetime | None = None,
) -> None:
    query = (
        select(ChangeEvent)
        .where(
            ChangeEvent.id != event.id,
            ChangeEvent.kind == "configmap",
            ChangeEvent.namespace == namespace,
            or_(
                ChangeEvent.object_name == configmap_name,
                ChangeEvent.service == service,
            ),
            ChangeEvent.at > event.at,
        )
        .order_by(ChangeEvent.at.desc())
    )
    if before_or_at is not None:
        query = query.where(ChangeEvent.at <= before_or_at)

    later_events = session.scalars(query).all()
    if not later_events:
        return

    event_uid = (event.new or {}).get("uid")
    changed_key_names = {kc.key for kc in key_changes}
    for later in later_events:
        later_new = later.new if isinstance(later.new, Mapping) else {}
        later_old = later.old if isinstance(later.old, Mapping) else {}
        later_uid = later_new.get("uid")
        if event_uid is not None and later_uid is not None and later_uid != event_uid:
            raise ConfigMapResolutionError(
                "config_resource_recreated",
                f"ConfigMap {configmap_name} was recreated after the cited change.",
            )
        later_keys: set[str] = set()
        raw_later_keys = later_new.get("changed_keys")
        if isinstance(raw_later_keys, list):
            later_keys.update(k for k in raw_later_keys if isinstance(k, str))
        later_old_data = later_old.get("data")
        later_new_data = later_new.get("data")
        if isinstance(later_old_data, Mapping) and isinstance(later_new_data, Mapping):
            later_keys.update(
                k
                for k in (*later_old_data, *later_new_data)
                if later_old_data.get(k) != later_new_data.get(k)
            )
        if later_keys & changed_key_names:
            raise ConfigMapResolutionError(
                "config_value_changed",
                f"Target key on {configmap_name} changed again after the cited historical change.",
            )

    raise ConfigMapResolutionError(
        "config_resource_changed",
        f"ConfigMap {configmap_name} changed after the cited historical change.",
    )


def resolve_historical_configmap_change(
    session: Session,
    action: Action,
    *,
    expected_namespace: str = DEFAULT_NAMESPACE,
) -> HistoricalConfigMapChange:
    """Resolve the single eligible historical ConfigMap change cited by ``action``'s hypothesis."""
    if action.action_id != "revert_configmap":
        raise ConfigMapResolutionError(
            "config_target_mismatch",
            f"Action {action.action_id!r} cannot resolve a ConfigMap revert.",
        )

    configmap_name = resolve_configmap_name(action.target)
    if configmap_name is None:
        raise ConfigMapResolutionError(
            "config_target_mismatch",
            f"Target {action.target!r} is not an allowed ConfigMap revert target.",
        )

    if action.params:
        raise ConfigMapResolutionError(
            "config_target_mismatch",
            "Client parameters are not permitted for revert_configmap.",
        )

    if action.hypothesis_id is None:
        raise ConfigMapResolutionError(
            "config_change_missing",
            "Action is not linked to a hypothesis.",
        )

    hypothesis = session.get(Hypothesis, action.hypothesis_id)
    if hypothesis is None:
        raise ConfigMapResolutionError(
            "config_change_missing",
            "Linked hypothesis no longer exists.",
        )

    investigation = session.get(Investigation, hypothesis.investigation_id)
    if investigation is None:
        raise ConfigMapResolutionError(
            "config_change_missing",
            "Linked investigation no longer exists.",
        )

    if investigation.incident_id != action.incident_id or (
        action.investigation_id is not None
        and action.investigation_id != investigation.id
    ):
        raise ConfigMapResolutionError(
            "config_target_mismatch",
            "Action does not belong to the linked hypothesis investigation or incident.",
        )

    expected_service = _effective_hypothesis_service(session, hypothesis)
    if expected_service != action.target:
        raise ConfigMapResolutionError(
            "config_target_mismatch",
            f"Action target {action.target!r} does not match hypothesis service {expected_service!r}.",
        )

    he_rows = list(
        session.scalars(
            select(HypothesisEvidence).where(
                HypothesisEvidence.hypothesis_id == hypothesis.id,
                HypothesisEvidence.investigation_id == investigation.id,
            )
        )
    )
    cited_ids = _cited_evidence_ids(hypothesis, investigation, he_rows)
    if not cited_ids:
        raise ConfigMapResolutionError(
            "config_change_missing",
            f"Hypothesis cites no supporting ConfigMap change for {configmap_name}.",
        )

    evidence_rows = list(
        session.scalars(
            select(EvidenceItem).where(
                EvidenceItem.investigation_id == investigation.id,
                EvidenceItem.id.in_(cited_ids),
            )
        )
    )
    evidence_by_id = {row.id: row for row in evidence_rows}

    change_evidence_ids = [
        eid
        for eid in cited_ids
        if eid in evidence_by_id and evidence_by_id[eid].type == "change"
    ]
    if not change_evidence_ids:
        raise ConfigMapResolutionError(
            "config_change_missing",
            f"Hypothesis cites no change evidence belonging to investigation {investigation.id}.",
        )

    cc_rows = list(
        session.scalars(
            select(ConsideredChange).where(
                ConsideredChange.investigation_id == investigation.id,
                ConsideredChange.evidence_id.in_(change_evidence_ids),
            )
        )
    )
    cc_by_evidence_id: dict[str, list[ConsideredChange]] = {}
    for cc in cc_rows:
        if cc.evidence_id is not None:
            cc_by_evidence_id.setdefault(cc.evidence_id, []).append(cc)

    matched_events: dict[uuid.UUID, ChangeEvent] = {}
    mismatched_reason: str | None = None

    for eid in change_evidence_ids:
        ev_item = evidence_by_id[eid]
        linked_ccs = cc_by_evidence_id.get(eid) or []
        for cc in linked_ccs:
            ce = session.get(ChangeEvent, cc.change_event_id)
            if ce is None or ce.kind != "configmap":
                continue

            if ev_item.service is not None and ev_item.service != action.target:
                mismatched_reason = (
                    f"Cited change evidence {eid} targets service {ev_item.service!r}, "
                    f"not {action.target!r}."
                )
                continue
            if ce.service != action.target:
                mismatched_reason = (
                    f"Cited ConfigMap change belongs to service {ce.service!r}, "
                    f"not {action.target!r}."
                )
                continue
            if ce.object_kind is not None and ce.object_kind != "ConfigMap":
                mismatched_reason = (
                    f"Cited change object_kind is {ce.object_kind!r}, expected 'ConfigMap'."
                )
                continue
            if ce.object_name != configmap_name:
                mismatched_reason = (
                    f"Cited change modifies ConfigMap {ce.object_name!r}, "
                    f"expected {configmap_name!r}."
                )
                continue
            if ce.namespace != expected_namespace:
                mismatched_reason = (
                    f"Cited ConfigMap change is in namespace {ce.namespace!r}, "
                    f"expected {expected_namespace!r}."
                )
                continue

            matched_events[ce.id] = ce

    if mismatched_reason is not None:
        raise ConfigMapResolutionError("config_target_mismatch", mismatched_reason)

    if not matched_events:
        raise ConfigMapResolutionError(
            "config_change_missing",
            f"Hypothesis cites no eligible historical ConfigMap change for {configmap_name}.",
        )

    if len(matched_events) > 1:
        raise ConfigMapResolutionError(
            "config_change_ambiguous",
            f"Hypothesis cites {len(matched_events)} distinct ConfigMap changes for {configmap_name}; ambiguous revert refused.",
        )

    event = next(iter(matched_events.values()))
    key_changes = _extract_key_changes(event, configmap_name=configmap_name)
    _check_no_later_configmap_events(
        session,
        event,
        service=action.target,
        configmap_name=configmap_name,
        namespace=expected_namespace,
        key_changes=key_changes,
        before_or_at=action.patch_sent_at,
    )

    new_payload = event.new if isinstance(event.new, Mapping) else {}
    recorded_uid = new_payload.get("uid")
    recorded_rv = new_payload.get("resource_version")

    return HistoricalConfigMapChange(
        change_event_id=event.id,
        service=action.target,
        configmap_name=configmap_name,
        deployment_name=action.target,
        namespace=expected_namespace,
        observed_at=event.at,
        recorded_uid=str(recorded_uid) if recorded_uid is not None else None,
        recorded_resource_version=str(recorded_rv) if recorded_rv is not None else None,
        key_changes=key_changes,
    )


def plan_configmap_restore(
    resolved: HistoricalConfigMapChange,
    *,
    live_data: Mapping[str, Any],
    live_uid: str | None = None,
    live_resource_version: str | None = None,
    expected_uid: str | None = None,
    expected_resource_version: str | None = None,
) -> ConfigMapRestorePlan:
    """Validate resolved historical ConfigMap key changes against live ConfigMap state."""
    if not isinstance(live_data, Mapping):
        raise ConfigMapResolutionError(
            "config_history_missing",
            f"Live ConfigMap {resolved.configmap_name} data is missing or invalid.",
        )

    if (
        resolved.recorded_uid is not None
        and live_uid is not None
        and live_uid != resolved.recorded_uid
    ):
        raise ConfigMapResolutionError(
            "config_resource_recreated",
            f"ConfigMap {resolved.configmap_name} UID changed since the recorded change.",
        )
    if expected_uid is not None and live_uid != expected_uid:
        raise ConfigMapResolutionError(
            "config_resource_recreated",
            f"ConfigMap {resolved.configmap_name} was deleted or recreated since dry run.",
        )
    if (
        expected_resource_version is not None
        and live_resource_version != expected_resource_version
    ):
        raise ConfigMapResolutionError(
            "config_resource_changed",
            f"ConfigMap {resolved.configmap_name} resourceVersion changed since dry run.",
        )

    if not resolved.key_changes:
        raise ConfigMapResolutionError(
            "config_no_changes",
            f"Cited change for {resolved.configmap_name} has no changed keys to revert.",
        )

    patch_data: dict[str, str] = {}
    for kc in resolved.key_changes:
        validate_configmap_key_change(
            kc.key,
            kc.old_value,
            kc.new_value,
            configmap_name=resolved.configmap_name,
        )
        if kc.key not in live_data or live_data[kc.key] is None:
            raise ConfigMapResolutionError(
                "config_value_missing",
                f"Key {kc.key!r} is missing from live ConfigMap {resolved.configmap_name}.",
            )
        live_val = live_data[kc.key]
        if not isinstance(live_val, str):
            raise ConfigMapResolutionError(
                "config_restore_unsupported",
                f"Live value for key {kc.key!r} on {resolved.configmap_name} is not a string.",
            )
        if _is_redacted_value(live_val) or _has_sensitive_value(live_val):
            raise ConfigMapResolutionError(
                "config_restore_unsupported",
                f"Live value for key {kc.key!r} on {resolved.configmap_name} is redacted or sensitive.",
            )
        if live_val != kc.new_value:
            raise ConfigMapResolutionError(
                "config_value_changed",
                f"Live value for key {kc.key!r} on {resolved.configmap_name} no longer matches the recorded change.",
            )
        patch_data[kc.key] = kc.old_value

    return ConfigMapRestorePlan(
        service=resolved.service,
        configmap_name=resolved.configmap_name,
        deployment_name=resolved.deployment_name,
        namespace=resolved.namespace,
        change_event_id=resolved.change_event_id,
        live_uid=live_uid,
        live_resource_version=live_resource_version,
        key_changes=resolved.key_changes,
        patch_data=patch_data,
        restart_required=True,
    )
