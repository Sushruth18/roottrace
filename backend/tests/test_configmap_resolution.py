"""Phase B tests for historical ConfigMap resolution and restoration planning."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.actions.configmap import (
    CONFIGMAP_REFUSAL_CODES,
    ConfigMapResolutionError,
    ConfigMapRestorePlan,
    HistoricalConfigMapChange,
    KeyChange,
    plan_configmap_restore,
    resolve_historical_configmap_change,
)
from app.db.models import (
    Action,
    ChangeEvent,
    ConsideredChange,
    EvidenceItem,
    Hypothesis,
    HypothesisEvidence,
    Investigation,
)
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert

NOW = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)


def _seed_incident_context(
    sessions,
    make_settings,
    *,
    incident_service: str = "order",
    hypothesis_service: str = "order",
    hypothesis_category: str = "config_error",
    hypothesis_status: str = "evidence_verified",
    action_target: str = "order",
    action_id: str = "revert_configmap",
    investigation_result: dict | None = None,
) -> dict[str, uuid.UUID | str]:
    settings = make_settings(auto_investigate=False)
    with sessions.begin() as session:
        seed_services(session)
        incident = ingest_alert(
            session,
            AlertIn(
                name="HighErrorRate",
                service=incident_service,
                severity="critical",
                source="prometheus",
                starts_at=NOW,
            ),
            settings=settings,
            now=NOW,
        ).incident
        incident.status = "diagnosed"
        investigation = Investigation(
            incident_id=incident.id,
            status="done",
            mode="live",
            trigger="manual",
            result=investigation_result,
            created_at=NOW - timedelta(minutes=2),
            finished_at=NOW - timedelta(minutes=1),
        )
        session.add(investigation)
        session.flush()
        hypothesis = Hypothesis(
            investigation_id=investigation.id,
            rank=1,
            service=hypothesis_service,
            category=hypothesis_category,
            mechanism="ConfigMap change broke timeout configuration",
            status=hypothesis_status,
        )
        session.add(hypothesis)
        session.flush()
        action = Action(
            incident_id=incident.id,
            investigation_id=investigation.id,
            hypothesis_id=hypothesis.id,
            action_id=action_id,
            target=action_target,
            params={},
            risk="medium",
        )
        session.add(action)
        session.flush()
        return {
            "incident_id": incident.id,
            "investigation_id": investigation.id,
            "hypothesis_id": hypothesis.id,
            "action_id": action.id,
        }


def _add_configmap_evidence(
    session,
    *,
    investigation_id: uuid.UUID,
    hypothesis_id: uuid.UUID | None,
    evidence_id: str = "E-C-001",
    event_service: str = "order",
    evidence_service: str | None = "order",
    object_name: str = "order-config",
    object_kind: str | None = "ConfigMap",
    kind: str = "configmap",
    namespace: str = "shop",
    old: dict | None = None,
    new: dict | None = None,
    at: datetime = NOW - timedelta(minutes=3),
    verdict: str = "likely_causal",
    cite_as: str | None = "supports",
    verification: str = "verified",
) -> uuid.UUID:
    event_id = uuid.uuid4()
    session.add(
        ChangeEvent(
            id=event_id,
            service=event_service,
            kind=kind,
            at=at,
            namespace=namespace,
            object_kind=object_kind,
            object_name=object_name,
            old=(
                {
                    "data": {
                        "PAYMENT_TIMEOUT_MS": "1500",
                        "LOG_LEVEL": "INFO",
                        "PORT": "8000",
                    }
                }
                if old is None
                else old
            ),
            new=(
                {
                    "data": {
                        "PAYMENT_TIMEOUT_MS": "40",
                        "LOG_LEVEL": "INFO",
                        "PORT": "8000",
                    },
                    "changed_keys": ["PAYMENT_TIMEOUT_MS"],
                    "uid": "cm-uid-1",
                    "resource_version": "42",
                }
                if new is None
                else new
            ),
            summary=f"{object_kind or 'Object'}/{object_name} edited",
        )
    )
    session.add(
        EvidenceItem(
            investigation_id=investigation_id,
            id=evidence_id,
            type="change",
            service=evidence_service,
            ts_start=at,
            ts_end=at,
            summary={"data": {"kind": kind, "object": f"{object_kind}/{object_name}"}},
            query="change_events",
        )
    )
    session.flush()
    session.add(
        ConsideredChange(
            investigation_id=investigation_id,
            change_event_id=event_id,
            verdict=verdict,
            reason="ConfigMap edited shortly before error spike",
            evidence_id=evidence_id,
        )
    )
    if hypothesis_id is not None and cite_as is not None:
        session.add(
            HypothesisEvidence(
                hypothesis_id=hypothesis_id,
                investigation_id=investigation_id,
                evidence_id=evidence_id,
                relation=cite_as,
                claim="ConfigMap change reduced timeout before incident onset",
                verification=verification,
            )
        )
    session.flush()
    return event_id


def test_resolve_single_valid_cited_configmap_change_via_supporting_evidence(
    sessions, make_settings
):
    ctx = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        event_id = _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        resolved = resolve_historical_configmap_change(session, action)

    assert isinstance(resolved, HistoricalConfigMapChange)
    assert resolved.change_event_id == event_id
    assert resolved.service == "order"
    assert resolved.configmap_name == "order-config"
    assert resolved.deployment_name == "order"
    assert resolved.namespace == "shop"
    assert resolved.recorded_uid == "cm-uid-1"
    assert resolved.recorded_resource_version == "42"
    assert resolved.key_changes == (
        KeyChange(key="PAYMENT_TIMEOUT_MS", old_value="1500", new_value="40"),
    )


def test_resolve_single_valid_cited_configmap_change_via_related_change_ids(
    sessions, make_settings
):
    ctx = _seed_incident_context(
        sessions,
        make_settings,
        investigation_result={
            "hypotheses": [
                {
                    "rank": 1,
                    "suspected_service": "order",
                    "fault_category": "config_error",
                    "supporting_evidence": [
                        {"evidence_id": "E-L-001", "claim": "Order timeout logs"}
                    ],
                    "related_change_ids": ["E-C-001"],
                }
            ]
        },
    )
    with sessions.begin() as session:
        event_id = _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            cite_as=None,
        )
        session.add(
            EvidenceItem(
                investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
                id="E-L-001",
                type="log_cluster",
                service="order",
                ts_start=NOW - timedelta(minutes=2),
                ts_end=NOW - timedelta(minutes=1),
                summary={"text": "upstream payment timeout"},
                query="loki",
            )
        )
        session.flush()
        session.add(
            HypothesisEvidence(
                hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
                investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
                evidence_id="E-L-001",
                relation="supports",
                claim="Order timeout logs",
                verification="verified",
            )
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        resolved = resolve_historical_configmap_change(session, action)

    assert resolved.change_event_id == event_id
    assert resolved.key_changes == (
        KeyChange(key="PAYMENT_TIMEOUT_MS", old_value="1500", new_value="40"),
    )


def test_refuse_when_no_matching_historical_change(sessions, make_settings):
    ctx = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        session.add(
            EvidenceItem(
                investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
                id="E-M-001",
                type="metric",
                service="order",
                ts_start=NOW - timedelta(minutes=2),
                ts_end=NOW,
                summary={"text": "5xx spike"},
                query="prom",
            )
        )
        session.flush()
        session.add(
            HypothesisEvidence(
                hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
                investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
                evidence_id="E-M-001",
                relation="supports",
                claim="5xx spike",
                verification="verified",
            )
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as exc_info:
            resolve_historical_configmap_change(session, action)

    assert exc_info.value.code == "config_change_missing"
    assert exc_info.value.code in CONFIGMAP_REFUSAL_CODES


def test_refuse_contradicting_or_hallucinated_citation_as_missing(
    sessions, make_settings
):
    ctx = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            evidence_id="E-C-001",
            cite_as="contradicts",
            verification="contradicted",
        )
        _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            evidence_id="E-C-002",
            cite_as="supports",
            verification="hallucinated",
            at=NOW - timedelta(minutes=2),
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as exc_info:
            resolve_historical_configmap_change(session, action)

    assert exc_info.value.code == "config_change_missing"


def test_refuse_multiple_distinct_matching_configmap_changes(sessions, make_settings):
    ctx = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            evidence_id="E-C-001",
            at=NOW - timedelta(minutes=5),
        )
        _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            evidence_id="E-C-002",
            old={"data": {"LOG_LEVEL": "INFO"}},
            new={"data": {"LOG_LEVEL": "DEBUG"}, "changed_keys": ["LOG_LEVEL"]},
            at=NOW - timedelta(minutes=3),
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as exc_info:
            resolve_historical_configmap_change(session, action)

    assert exc_info.value.code == "config_change_ambiguous"


def test_deduplicate_duplicate_citations_of_same_change(sessions, make_settings):
    ctx = _seed_incident_context(
        sessions,
        make_settings,
        investigation_result={
            "hypotheses": [
                {
                    "rank": 1,
                    "suspected_service": "order",
                    "fault_category": "config_error",
                    "supporting_evidence": [
                        {"evidence_id": "E-C-001", "claim": "Timeout changed"}
                    ],
                    "related_change_ids": ["E-C-001", "E-C-001"],
                }
            ]
        },
    )
    with sessions.begin() as session:
        event_id = _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            evidence_id="E-C-001",
            cite_as="supports",
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        resolved = resolve_historical_configmap_change(session, action)

    assert resolved.change_event_id == event_id


def test_refuse_missing_old_data(sessions, make_settings):
    ctx = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            old={},
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as exc_info:
            resolve_historical_configmap_change(session, action)

    assert exc_info.value.code == "config_history_missing"


def test_refuse_missing_required_previous_key_and_deleted_key(
    sessions, make_settings
):
    # Added key / missing previous value in old.data
    ctx_missing_prev = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx_missing_prev["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx_missing_prev["hypothesis_id"],  # type: ignore[arg-type]
            old={"data": {"LOG_LEVEL": "INFO"}},
            new={
                "data": {"LOG_LEVEL": "INFO", "PAYMENT_TIMEOUT_MS": "40"},
                "changed_keys": ["PAYMENT_TIMEOUT_MS"],
            },
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx_missing_prev["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as exc_info:
            resolve_historical_configmap_change(session, action)

    assert exc_info.value.code == "config_value_missing"

    # Deleted key in new.data (cannot unambiguously handle partial add/delete)
    ctx_deleted = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx_deleted["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx_deleted["hypothesis_id"],  # type: ignore[arg-type]
            old={"data": {"PAYMENT_TIMEOUT_MS": "1500", "LOG_LEVEL": "INFO"}},
            new={
                "data": {"PAYMENT_TIMEOUT_MS": "40"},
                "changed_keys": ["LOG_LEVEL", "PAYMENT_TIMEOUT_MS"],
            },
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx_deleted["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as exc_info:
            resolve_historical_configmap_change(session, action)

    assert exc_info.value.code in {"config_value_missing", "config_restore_unsupported"}


def test_refuse_incorrect_service(sessions, make_settings):
    ctx = _seed_incident_context(
        sessions,
        make_settings,
        hypothesis_service="order",
        action_target="order",
    )
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            event_service="payment",
            evidence_service="order",
            object_name="order-config",
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as exc_info:
            resolve_historical_configmap_change(session, action)

    assert exc_info.value.code == "config_target_mismatch"


def test_refuse_incorrect_configmap_namespace_and_unsupported_target(
    sessions, make_settings
):
    # Wrong ConfigMap name for service "order"
    ctx_cm = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx_cm["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx_cm["hypothesis_id"],  # type: ignore[arg-type]
            object_name="payment-config",
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx_cm["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as exc_info:
            resolve_historical_configmap_change(session, action)

    assert exc_info.value.code == "config_target_mismatch"

    # Wrong namespace recorded on ChangeEvent
    ctx_ns = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx_ns["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx_ns["hypothesis_id"],  # type: ignore[arg-type]
            namespace="staging",
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx_ns["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as exc_info:
            resolve_historical_configmap_change(session, action)

    assert exc_info.value.code == "config_target_mismatch"

    # Unsupported target (postgres / gateway / auth have no ConfigMap RBAC permission)
    for bad_target in ("postgres", "gateway", "auth"):
        ctx_bad = _seed_incident_context(
            sessions,
            make_settings,
            incident_service=bad_target,
            hypothesis_service=bad_target,
            action_target=bad_target,
        )
        with sessions.begin() as session:
            action = session.get(Action, ctx_bad["action_id"])
            assert action is not None
            with pytest.raises(ConfigMapResolutionError) as exc_info:
                resolve_historical_configmap_change(session, action)
        assert exc_info.value.code == "config_target_mismatch"


def test_refuse_evidence_belonging_to_another_investigation(sessions, make_settings):
    ctx_a = _seed_incident_context(
        sessions,
        make_settings,
        investigation_result={
            "hypotheses": [
                {
                    "rank": 1,
                    "suspected_service": "order",
                    "fault_category": "config_error",
                    "related_change_ids": ["E-C-009"],
                }
            ]
        },
    )
    ctx_b = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx_b["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx_b["hypothesis_id"],  # type: ignore[arg-type]
            evidence_id="E-C-009",
        )

    with sessions.begin() as session:
        action_a = session.get(Action, ctx_a["action_id"])
        assert action_a is not None
        with pytest.raises(ConfigMapResolutionError) as exc_info:
            resolve_historical_configmap_change(session, action_a)

    assert exc_info.value.code == "config_change_missing"

    # Cross-investigation/incident mismatch when action points to another investigation's hypothesis
    with sessions.begin() as session:
        action_a = session.get(Action, ctx_a["action_id"])
        assert action_a is not None
        action_a.hypothesis_id = ctx_b["hypothesis_id"]  # type: ignore[assignment]
        session.flush()
        with pytest.raises(ConfigMapResolutionError) as cross_exc:
            resolve_historical_configmap_change(session, action_a)

    assert cross_exc.value.code == "config_target_mismatch"


def test_refuse_considered_but_uncited_change(sessions, make_settings):
    ctx = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        # Valid ConfigMap change in considered_changes, but hypothesis did NOT cite E-C-001.
        _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            evidence_id="E-C-001",
            verdict="likely_causal",
            cite_as=None,
        )
        session.add(
            EvidenceItem(
                investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
                id="E-L-001",
                type="log_cluster",
                service="order",
                ts_start=NOW - timedelta(minutes=2),
                ts_end=NOW - timedelta(minutes=1),
                summary={"text": "upstream payment timeout"},
                query="loki",
            )
        )
        session.flush()
        session.add(
            HypothesisEvidence(
                hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
                investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
                evidence_id="E-L-001",
                relation="supports",
                claim="Order timeout logs",
                verification="verified",
            )
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as exc_info:
            resolve_historical_configmap_change(session, action)

    assert exc_info.value.code == "config_change_missing"


def test_empty_string_preserved_and_distinguished_from_missing(sessions, make_settings):
    ctx = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            old={"data": {"FEATURE_FLAGS": "", "LOG_LEVEL": "INFO"}},
            new={
                "data": {"FEATURE_FLAGS": "fast_fail", "LOG_LEVEL": "INFO"},
                "changed_keys": ["FEATURE_FLAGS"],
                "uid": "cm-uid-1",
                "resource_version": "42",
            },
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        resolved = resolve_historical_configmap_change(session, action)

    assert resolved.key_changes == (
        KeyChange(key="FEATURE_FLAGS", old_value="", new_value="fast_fail"),
    )
    plan = plan_configmap_restore(
        resolved,
        live_data={"FEATURE_FLAGS": "fast_fail", "LOG_LEVEL": "INFO"},
        live_uid="cm-uid-1",
        live_resource_version="42",
    )
    assert isinstance(plan, ConfigMapRestorePlan)
    assert plan.patch_data == {"FEATURE_FLAGS": ""}
    assert "" in plan.patch_data.values()


def test_unrelated_configuration_keys_preserved(sessions, make_settings):
    ctx = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            old={
                "data": {
                    "PAYMENT_TIMEOUT_MS": "1500",
                    "INVENTORY_TIMEOUT_MS": "1500",
                    "LOG_LEVEL": "INFO",
                    "PORT": "8000",
                }
            },
            new={
                "data": {
                    "PAYMENT_TIMEOUT_MS": "40",
                    "INVENTORY_TIMEOUT_MS": "1500",
                    "LOG_LEVEL": "INFO",
                    "PORT": "8000",
                },
                "changed_keys": ["PAYMENT_TIMEOUT_MS"],
                "uid": "cm-uid-1",
                "resource_version": "42",
            },
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        resolved = resolve_historical_configmap_change(session, action)

    live = {
        "PAYMENT_TIMEOUT_MS": "40",
        "INVENTORY_TIMEOUT_MS": "1500",
        "LOG_LEVEL": "INFO",
        "PORT": "8000",
        "EXTRA_UNRELATED_KEY": "do-not-touch",
    }
    plan = plan_configmap_restore(
        resolved,
        live_data=live,
        live_uid="cm-uid-1",
        live_resource_version="42",
    )
    assert plan.patch_data == {"PAYMENT_TIMEOUT_MS": "1500"}
    merged = {**live, **plan.patch_data}
    assert merged["PAYMENT_TIMEOUT_MS"] == "1500"
    assert merged["EXTRA_UNRELATED_KEY"] == "do-not-touch"
    assert merged["PORT"] == "8000"


def test_refuse_stale_incomplete_redacted_or_sensitive_historical_configuration(
    sessions, make_settings
):
    # 1) Live value drifted from recorded changed value
    ctx = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
        )
    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        resolved = resolve_historical_configmap_change(session, action)

    with pytest.raises(ConfigMapResolutionError) as drift_exc:
        plan_configmap_restore(
            resolved,
            live_data={"PAYMENT_TIMEOUT_MS": "250", "LOG_LEVEL": "INFO"},
            live_uid="cm-uid-1",
            live_resource_version="43",
        )
    assert drift_exc.value.code == "config_value_changed"

    # 2) Live ConfigMap UID differs from recorded UID (resource deleted/recreated)
    with pytest.raises(ConfigMapResolutionError) as uid_exc:
        plan_configmap_restore(
            resolved,
            live_data={"PAYMENT_TIMEOUT_MS": "40", "LOG_LEVEL": "INFO"},
            live_uid="cm-uid-recreated",
            live_resource_version="1",
        )
    assert uid_exc.value.code == "config_resource_recreated"

    # 3) Later ChangeEvent exists on order-config after the cited event
    with sessions.begin() as session:
        session.add(
            ChangeEvent(
                id=uuid.uuid4(),
                service="order",
                kind="configmap",
                at=NOW - timedelta(minutes=2),
                namespace="shop",
                object_kind="ConfigMap",
                object_name="order-config",
                old={"data": {"PAYMENT_TIMEOUT_MS": "40", "LOG_LEVEL": "INFO"}},
                new={
                    "data": {"PAYMENT_TIMEOUT_MS": "40", "LOG_LEVEL": "DEBUG"},
                    "changed_keys": ["LOG_LEVEL"],
                },
            )
        )
    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as stale_exc:
            resolve_historical_configmap_change(session, action)
    assert stale_exc.value.code == "config_resource_changed"

    # 4) Redacted value in historical old.data
    ctx_redacted = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx_redacted["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx_redacted["hypothesis_id"],  # type: ignore[arg-type]
            old={"data": {"CUSTOM_FLAG": "[REDACTED:config_value:1234abcd]"}},
            new={
                "data": {"CUSTOM_FLAG": "[REDACTED:config_value:deadbeef]"},
                "changed_keys": ["CUSTOM_FLAG"],
            },
        )
    with sessions.begin() as session:
        action = session.get(Action, ctx_redacted["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as red_exc:
            resolve_historical_configmap_change(session, action)
    assert red_exc.value.code == "config_history_missing"
    assert "[REDACTED:" not in red_exc.value.message

    # 5) Sensitive configuration key / secret credential refused without leaking value
    ctx_secret = _seed_incident_context(sessions, make_settings)
    secret_val = "postgresql://shoplite:TopSecretPass99@postgres:5432/shoplite"
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx_secret["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx_secret["hypothesis_id"],  # type: ignore[arg-type]
            old={"data": {"DB_PASSWORD_DSN": secret_val}},
            new={
                "data": {"DB_PASSWORD_DSN": "postgresql://shoplite:Broken@postgres:5432/shoplite"},
                "changed_keys": ["DB_PASSWORD_DSN"],
            },
        )
    with sessions.begin() as session:
        action = session.get(Action, ctx_secret["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as sec_exc:
            resolve_historical_configmap_change(session, action)
    assert sec_exc.value.code == "config_restore_unsupported"
    assert "TopSecretPass99" not in sec_exc.value.message
    assert "Broken" not in sec_exc.value.message

    # Sensitive value under an ordinary key name is also refused without leaking value
    ctx_secret_val = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx_secret_val["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx_secret_val["hypothesis_id"],  # type: ignore[arg-type]
            old={"data": {"PAYMENT_ENDPOINT": secret_val}},
            new={
                "data": {"PAYMENT_ENDPOINT": "postgresql://shoplite:Broken2@postgres:5432/shoplite"},
                "changed_keys": ["PAYMENT_ENDPOINT"],
            },
        )
    with sessions.begin() as session:
        action = session.get(Action, ctx_secret_val["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as sec_val_exc:
            resolve_historical_configmap_change(session, action)
    assert sec_val_exc.value.code == "config_restore_unsupported"
    assert "TopSecretPass99" not in sec_val_exc.value.message
    assert "Broken2" not in sec_val_exc.value.message

    # 6) No diff between old.data and new.data -> config_no_changes
    ctx_noop = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        _add_configmap_evidence(
            session,
            investigation_id=ctx_noop["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx_noop["hypothesis_id"],  # type: ignore[arg-type]
            old={"data": {"PAYMENT_TIMEOUT_MS": "1500"}},
            new={"data": {"PAYMENT_TIMEOUT_MS": "1500"}, "changed_keys": []},
        )
    with sessions.begin() as session:
        action = session.get(Action, ctx_noop["action_id"])
        assert action is not None
        with pytest.raises(ConfigMapResolutionError) as noop_exc:
            resolve_historical_configmap_change(session, action)
    assert noop_exc.value.code == "config_no_changes"


def test_select_only_cited_change_when_multiple_considered_configmap_changes_exist(
    sessions, make_settings
):
    ctx = _seed_incident_context(sessions, make_settings)
    with sessions.begin() as session:
        # Uncited earlier order-config change in considered_changes (even with verdict=likely_causal)
        _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            evidence_id="E-C-001",
            old={"data": {"LOG_LEVEL": "WARN", "PAYMENT_TIMEOUT_MS": "1500"}},
            new={
                "data": {"LOG_LEVEL": "INFO", "PAYMENT_TIMEOUT_MS": "1500"},
                "changed_keys": ["LOG_LEVEL"],
                "uid": "cm-uid-1",
                "resource_version": "40",
            },
            at=NOW - timedelta(minutes=10),
            verdict="likely_causal",
            cite_as=None,
        )
        # Uncited payment-config change in considered_changes
        _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            evidence_id="E-C-002",
            event_service="payment",
            evidence_service="payment",
            object_name="payment-config",
            old={"data": {"LOG_LEVEL": "INFO"}},
            new={
                "data": {"LOG_LEVEL": "DEBUG"},
                "changed_keys": ["LOG_LEVEL"],
                "uid": "pm-uid-1",
                "resource_version": "9",
            },
            at=NOW - timedelta(minutes=2),
            verdict="coincidental",
            cite_as=None,
        )
        # Only E-C-003 is actually cited by the hypothesis on order-config
        cited_event_id = _add_configmap_evidence(
            session,
            investigation_id=ctx["investigation_id"],  # type: ignore[arg-type]
            hypothesis_id=ctx["hypothesis_id"],  # type: ignore[arg-type]
            evidence_id="E-C-003",
            event_service="order",
            evidence_service="order",
            object_name="order-config",
            old={"data": {"PAYMENT_TIMEOUT_MS": "1500", "LOG_LEVEL": "INFO"}},
            new={
                "data": {"PAYMENT_TIMEOUT_MS": "40", "LOG_LEVEL": "INFO"},
                "changed_keys": ["PAYMENT_TIMEOUT_MS"],
                "uid": "cm-uid-1",
                "resource_version": "42",
            },
            at=NOW - timedelta(minutes=4),
            verdict="likely_causal",
            cite_as="supports",
        )

    with sessions.begin() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        resolved = resolve_historical_configmap_change(session, action)

    assert resolved.change_event_id == cited_event_id
    assert resolved.configmap_name == "order-config"
    assert resolved.key_changes == (
        KeyChange(key="PAYMENT_TIMEOUT_MS", old_value="1500", new_value="40"),
    )
