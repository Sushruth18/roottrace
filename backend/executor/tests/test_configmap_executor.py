"""Phase D tests for ConfigMap executor validation, patch planning, and server-side dry run."""

from __future__ import annotations

import copy
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.actions.catalog import CONFIGMAP_NAME_BY_TARGET
from app.actions.configmap import (
    HistoricalConfigMapChange,
    KeyChange,
    resolve_historical_configmap_change,
)
from app.actions.hashing import compute_action_hash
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
from app.telemetry.k8s import KubeConfig
from executor.configmap import build_configmap_patch, validate_configmap_target
from executor.k8s import ExecutorK8s, K8sError, UnavailableKube
from executor.models import DryRunConfigMapResult, ExpectedConfigMap
from executor.service import Executor
from executor.tests.fakes import (
    ACT_1,
    NOW,
    FakeKube,
    approved,
    make_executor,
    proposal,
)
from executor.tests.signing import sign


def _history(
    *,
    service: str = "order",
    configmap_name: str | None = None,
    deployment_name: str | None = None,
    namespace: str = "shop",
    recorded_uid: str | None = "cm-uid-order-1",
    recorded_rv: str | None = "42",
    key_changes: tuple[KeyChange, ...] = (
        KeyChange(key="PAYMENT_TIMEOUT_MS", old_value="1500", new_value="40"),
    ),
) -> HistoricalConfigMapChange:
    return HistoricalConfigMapChange(
        change_event_id=uuid.UUID("11111111-1111-4111-8111-111111111111"),
        service=service,
        configmap_name=configmap_name or CONFIGMAP_NAME_BY_TARGET[service],
        deployment_name=deployment_name or service,
        namespace=namespace,
        observed_at=NOW - timedelta(minutes=3),
        recorded_uid=recorded_uid,
        recorded_resource_version=recorded_rv,
        key_changes=key_changes,
    )


def _cm_proposal(**overrides):
    return proposal(
        action_id="revert_configmap",
        target="order",
        params={},
        dry_run_diff=None,
    ) | overrides


# ------------------------------------------------------------------ resource validation


@pytest.mark.parametrize(
    ("service", "configmap_name", "timeout_key"),
    [
        ("order", "order-config", "PAYMENT_TIMEOUT_MS"),
        ("catalog", "catalog-config", "DB_POOL_TIMEOUT_MS"),
        ("payment", "payment-config", "LOG_LEVEL"),
        ("inventory", "inventory-config", "DB_POOL_TIMEOUT_MS"),
    ],
)
def test_all_four_supported_configmap_mappings_dry_run_cleanly(
    service, configmap_name, timeout_key
):
    executor, kube, audit = make_executor()
    kube.configmaps[configmap_name]["data"][timeout_key] = "999"
    cm_uid = kube.configmaps[configmap_name]["metadata"]["uid"]
    cm_rv = kube.configmaps[configmap_name]["metadata"]["resourceVersion"]
    hist = _history(
        service=service,
        configmap_name=configmap_name,
        deployment_name=service,
        recorded_uid=cm_uid,
        recorded_rv=cm_rv,
        key_changes=(KeyChange(key=timeout_key, old_value="1500", new_value="999"),),
    )

    result = executor.dry_run(
        _cm_proposal(target=service),
        history=hist,
    )

    assert isinstance(result, DryRunConfigMapResult)
    assert result.ok, result.reason
    assert result.service == service
    assert result.configmap == configmap_name
    assert result.deployment == service
    assert result.namespace == "shop"
    assert result.restart_required is True
    assert result.expected["configmap"] == configmap_name
    assert result.expected["deployment"] == service
    assert result.action_hash == compute_action_hash(result.action)
    assert len(audit.records) == 1
    assert audit.records[0].target == f"shop/ConfigMap/{configmap_name}"


@pytest.mark.parametrize(
    ("bad_target", "bad_cm"),
    [
        ("postgres", "postgres-init"),
        ("gateway", "gateway-config"),
        ("auth", "auth-config"),
        ("nosuch", "nosuch-config"),
    ],
)
def test_unsupported_targets_and_configmaps_refused(bad_target, bad_cm):
    executor, kube, _ = make_executor()
    hist = HistoricalConfigMapChange(
        change_event_id=uuid.UUID("11111111-1111-4111-8111-111111111111"),
        service=bad_target,
        configmap_name=bad_cm,
        deployment_name=bad_target,
        namespace="shop",
        observed_at=NOW,
        recorded_uid="x",
        recorded_resource_version="1",
        key_changes=(KeyChange(key="PORT", old_value="8000", new_value="9000"),),
    )
    result = executor.dry_run(_cm_proposal(target=bad_target), history=hist)
    assert result.ok is False
    assert kube.configmap_patches == []
    assert kube.patches == []

    with pytest.raises(Exception):
        validate_configmap_target(bad_target, bad_cm, bad_target, "shop")


def test_incorrect_namespace_and_deployment_mapping_refused():
    executor, kube, _ = make_executor()

    bad_ns = executor.dry_run(
        _cm_proposal(),
        history=_history(namespace="default"),
    )
    assert bad_ns.ok is False
    assert bad_ns.code in {"namespace_not_allowed", "config_target_mismatch"}

    bad_diff_ns = executor.dry_run(
        _cm_proposal(dry_run_diff={"namespace": "chaos-testing"}),
        history=_history(),
    )
    assert bad_diff_ns.ok is False
    assert bad_diff_ns.code == "namespace_not_allowed"

    bad_cm = executor.dry_run(
        _cm_proposal(target="order"),
        history=_history(service="order", configmap_name="payment-config"),
    )
    assert bad_cm.ok is False
    assert bad_cm.code == "config_target_mismatch"

    bad_dep = executor.dry_run(
        _cm_proposal(target="order"),
        history=_history(service="order", deployment_name="payment"),
    )
    assert bad_dep.ok is False
    assert bad_dep.code == "config_target_mismatch"
    assert kube.configmap_patches == []


def test_missing_or_drifted_or_recreated_configmap_and_deployment_states_refused():
    # 1) Missing ConfigMap (404)
    kube_missing = FakeKube()
    del kube_missing.configmaps["order-config"]
    res_missing = make_executor(kube_missing)[0].dry_run(
        _cm_proposal(), history=_history()
    )
    assert res_missing.ok is False
    assert res_missing.code == "kubernetes_error"

    # 2) Recreated ConfigMap UID
    kube_uid = FakeKube()
    kube_uid.configmaps["order-config"]["metadata"]["uid"] = "cm-uid-order-recreated"
    res_uid = make_executor(kube_uid)[0].dry_run(_cm_proposal(), history=_history())
    assert res_uid.ok is False
    assert res_uid.code == "config_resource_recreated"

    # 3) Concurrent resourceVersion conflict on server dry-run (422)
    kube_rv = FakeKube()
    orig_patch = kube_rv.patch_configmap

    def conflict_patch(namespace, name, operations, *, dry_run):
        raise K8sError("test failed at /metadata/resourceVersion", 422)

    kube_rv.patch_configmap = conflict_patch  # type: ignore[method-assign]
    res_rv = make_executor(kube_rv)[0].dry_run(_cm_proposal(), history=_history())
    assert res_rv.ok is False
    assert res_rv.code in {"config_resource_changed", "kubernetes_error"}
    assert callable(orig_patch)

    # 4) Live ConfigMap resourceVersion changed compared to expected plan
    res_stale_rv = make_executor()[0].dry_run(
        _cm_proposal(
            dry_run_diff={
                "namespace": "shop",
                "expected": {
                    "service": "order",
                    "configmap": "order-config",
                    "namespace": "shop",
                    "change_event_id": "11111111-1111-4111-8111-111111111111",
                    "configmap_uid": "cm-uid-order-1",
                    "configmap_resource_version": "41",
                    "changes": [
                        {
                            "key": "PAYMENT_TIMEOUT_MS",
                            "from_value": "40",
                            "to_value": "1500",
                        }
                    ],
                    "deployment": "order",
                    "deployment_uid": "dep-uid-order-1",
                    "deployment_generation": 2,
                    "deployment_revision": 2,
                    "restart_required": True,
                },
            }
        ),
        history=_history(),
    )
    assert res_stale_rv.ok is False
    assert res_stale_rv.code in {"config_resource_changed", "stale_approval"}

    res_hist_rv = make_executor()[0].dry_run(
        _cm_proposal(), history=_history(recorded_rv="41")
    )
    assert res_hist_rv.ok is False
    assert res_hist_rv.code == "config_resource_changed"

    # 5) Associated Deployment paused / scaled to zero / unsettled / missing
    for bad_code, mutate in (
        ("paused", lambda k: k.deployments["order"]["spec"].update(paused=True)),
        ("scale_to_zero", lambda k: k.deployments["order"]["spec"].update(replicas=0)),
        (
            "not_settled",
            lambda k: k.deployments["order"]["metadata"].update(generation=9),
        ),
        ("kubernetes_error", lambda k: k.deployments.pop("order")),
    ):
        k = FakeKube()
        mutate(k)
        res_dep = make_executor(k)[0].dry_run(_cm_proposal(), history=_history())
        assert res_dep.ok is False
        assert res_dep.code == bad_code
        assert k.configmap_patches == []


# ------------------------------------------------------------------ planning & patch


def test_key_level_patch_preserves_unrelated_keys_and_metadata_and_multi_keys():
    kube = FakeKube()
    kube.configmaps["order-config"]["metadata"]["labels"] = {
        "app": "order",
        "team": "checkout",
    }
    kube.configmaps["order-config"]["metadata"]["annotations"] = {
        "custom.io/note": "keep-me"
    }
    kube.configmaps["order-config"]["data"]["INVENTORY_TIMEOUT_MS"] = "30"
    kube.configmaps["order-config"]["data"]["EXTRA_CUSTOM_KEY"] = "keep-value"

    before_cm = copy.deepcopy(kube.configmaps["order-config"])
    multi_hist = _history(
        key_changes=(
            KeyChange(key="INVENTORY_TIMEOUT_MS", old_value="1500", new_value="30"),
            KeyChange(key="PAYMENT_TIMEOUT_MS", old_value="1500", new_value="40"),
        )
    )
    executor, _, _ = make_executor(kube)
    result = executor.dry_run(_cm_proposal(), history=multi_hist)

    assert result.ok, result.reason
    assert len(kube.configmap_patches) == 1
    cm_name, operations, dry_run = kube.configmap_patches[0]
    assert cm_name == "order-config"
    assert dry_run is True

    # Must check UID, resourceVersion, and both current values, and replace ONLY the 2 keys.
    replace_paths = [op["path"] for op in operations if op["op"] == "replace"]
    assert replace_paths == [
        "/data/INVENTORY_TIMEOUT_MS",
        "/data/PAYMENT_TIMEOUT_MS",
    ]
    test_paths = [op["path"] for op in operations if op["op"] == "test"]
    assert "/metadata/uid" in test_paths
    assert "/metadata/resourceVersion" in test_paths
    assert "/data/INVENTORY_TIMEOUT_MS" in test_paths
    assert "/data/PAYMENT_TIMEOUT_MS" in test_paths

    # No full ConfigMap replacement; unrelated keys/labels/annotations untouched.
    assert not any(op["path"] in {"/data", "/metadata", "/metadata/annotations", "/metadata/labels"} for op in operations)
    assert kube.configmaps["order-config"] == before_cm
    assert result.key_changes == [
        {
            "key": "INVENTORY_TIMEOUT_MS",
            "current_value": "30",
            "restored_value": "1500",
        },
        {
            "key": "PAYMENT_TIMEOUT_MS",
            "current_value": "40",
            "restored_value": "1500",
        },
    ]

    # build_configmap_patch escapes '/' and '~' per RFC 6902
    slash_hist = _history(
        key_changes=(KeyChange(key="a/b~c", old_value="old", new_value="new"),)
    )
    ops = build_configmap_patch(
        {
            "metadata": {"uid": "u1", "resourceVersion": "5"},
            "data": {"a/b~c": "new"},
        },
        slash_hist.key_changes,
    )
    assert {"op": "test", "path": "/data/a~1b~0c", "value": "new"} in ops
    assert {"op": "replace", "path": "/data/a~1b~0c", "value": "old"} in ops


def test_missing_history_and_sensitive_values_refused_safely():
    executor, kube, _ = make_executor()

    no_hist = executor.dry_run(_cm_proposal())
    assert no_hist.ok is False
    assert no_hist.code == "config_change_missing"
    assert kube.configmap_patches == []

    kube.configmaps["order-config"]["data"]["DB_PASSWORD"] = "broken-secret"
    secret_hist = _history(
        key_changes=(
            KeyChange(key="DB_PASSWORD", old_value="orig-secret", new_value="broken-secret"),
        )
    )
    sec_res = executor.dry_run(_cm_proposal(), history=secret_hist)
    assert sec_res.ok is False
    assert sec_res.code == "config_restore_unsupported"
    assert "orig-secret" not in str(sec_res.to_dict())
    assert "broken-secret" not in str(sec_res.to_dict())
    assert kube.configmap_patches == []


# ------------------------------------------------------------------ dry run HTTP & safety


def test_executor_k8s_sends_server_side_configmap_dry_run_and_real_patch():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "metadata": {"name": "order-config", "namespace": "shop", "uid": "u1", "resourceVersion": "43"},
                "data": {"PAYMENT_TIMEOUT_MS": "1500"},
            },
        )

    kube = ExecutorK8s(
        KubeConfig("https://api.test", "shop", token="secret-token"),
        transport=httpx.MockTransport(handler),
    )
    kube.get_configmap("shop", "order-config")
    kube.patch_configmap(
        "shop",
        "order-config",
        [{"op": "replace", "path": "/data/PAYMENT_TIMEOUT_MS", "value": "1500"}],
        dry_run=True,
    )
    kube.patch_configmap(
        "shop",
        "order-config",
        [{"op": "replace", "path": "/data/PAYMENT_TIMEOUT_MS", "value": "1500"}],
        dry_run=False,
    )

    base = "/api/v1/namespaces/shop/configmaps/order-config"
    assert [(r.method, r.url.path) for r in seen] == [
        ("GET", base),
        ("PATCH", base),
        ("PATCH", base),
    ]
    dry_req, real_req = seen[1], seen[2]
    assert dry_req.url.params["dryRun"] == "All"
    assert "dryRun" not in real_req.url.params
    assert dry_req.url.params["fieldManager"] == "roottrace-executor"
    assert dry_req.headers["content-type"] == "application/json-patch+json"
    assert json.loads(dry_req.content) == [
        {"op": "replace", "path": "/data/PAYMENT_TIMEOUT_MS", "value": "1500"}
    ]

    with pytest.raises(K8sError):
        UnavailableKube("missing").get_configmap("shop", "order-config")
    with pytest.raises(K8sError):
        UnavailableKube("missing").patch_configmap("shop", "order-config", [], dry_run=True)


def test_dry_run_leaves_resources_and_sent_markers_untouched_and_discloses_restart(
    sessions, make_settings
):
    settings = make_settings(auto_investigate=False)
    with sessions.begin() as session:
        seed_services(session)
        incident = ingest_alert(
            session,
            AlertIn(
                name="HighErrorRate",
                service="order",
                severity="critical",
                source="prometheus",
                starts_at=NOW,
            ),
            settings=settings,
            now=NOW,
        ).incident
        inv = Investigation(
            incident_id=incident.id,
            status="done",
            mode="live",
            trigger="manual",
            created_at=NOW - timedelta(minutes=2),
            finished_at=NOW - timedelta(minutes=1),
        )
        session.add(inv)
        session.flush()
        hyp = Hypothesis(
            investigation_id=inv.id,
            rank=1,
            service="order",
            category="config_error",
            mechanism="ConfigMap timeout misconfigured",
            status="evidence_verified",
        )
        session.add(hyp)
        session.flush()
        ev_id = uuid.uuid4()
        session.add(
            ChangeEvent(
                id=ev_id,
                service="order",
                kind="configmap",
                at=NOW - timedelta(minutes=3),
                namespace="shop",
                object_kind="ConfigMap",
                object_name="order-config",
                old={"data": {"PAYMENT_TIMEOUT_MS": "1500", "LOG_LEVEL": "INFO"}},
                new={
                    "data": {"PAYMENT_TIMEOUT_MS": "40", "LOG_LEVEL": "INFO"},
                    "changed_keys": ["PAYMENT_TIMEOUT_MS"],
                    "uid": "cm-uid-order-1",
                    "resource_version": "42",
                },
            )
        )
        session.add(
            EvidenceItem(
                investigation_id=inv.id,
                id="E-C-001",
                type="change",
                service="order",
                ts_start=NOW - timedelta(minutes=3),
                ts_end=NOW - timedelta(minutes=3),
                summary={"data": {"kind": "configmap", "object": "ConfigMap/order-config"}},
                query="change_events",
            )
        )
        session.flush()
        session.add(
            ConsideredChange(
                investigation_id=inv.id,
                change_event_id=ev_id,
                verdict="likely_causal",
                reason="Timeout edited right before errors",
                evidence_id="E-C-001",
            )
        )
        session.add(
            HypothesisEvidence(
                hypothesis_id=hyp.id,
                investigation_id=inv.id,
                evidence_id="E-C-001",
                relation="supports",
                claim="ConfigMap change caused timeouts",
                verification="verified",
            )
        )
        action = Action(
            incident_id=incident.id,
            investigation_id=inv.id,
            hypothesis_id=hyp.id,
            action_id="revert_configmap",
            target="order",
            params={},
            risk="medium",
        )
        session.add(action)
        session.flush()
        resolved_history = resolve_historical_configmap_change(session, action)
        action_id = action.id
        action_snapshot = {
            "id": str(action.id),
            "incident_id": action.incident_id,
            "action_id": action.action_id,
            "target": action.target,
            "params": dict(action.params),
            "status": action.status,
            "dry_run_diff": None,
        }

    kube = FakeKube()
    before_cm = copy.deepcopy(kube.configmaps)
    before_deps = copy.deepcopy(kube.deployments)
    before_dep = copy.deepcopy(kube.deployment)
    executor, _, audit = make_executor(kube)

    preview = executor.dry_run(action_snapshot, history=resolved_history)

    assert preview.ok, preview.reason
    assert isinstance(preview, DryRunConfigMapResult)
    assert kube.configmaps == before_cm
    assert kube.deployments == before_deps
    assert kube.deployment == before_dep
    assert kube.real_patches == []
    assert [op for op in kube.configmap_patches if not op[2]] == []
    assert preview.restart_required is True
    assert preview.deployment == "order"
    assert any("restart" in w.lower() and "order" in w for w in preview.warnings)
    assert "- PAYMENT_TIMEOUT_MS: 40" in preview.changes
    assert "+ PAYMENT_TIMEOUT_MS: 1500" in preview.changes
    assert ExpectedConfigMap.model_validate(preview.expected)

    # Dry run leaves DB sent markers untouched; approved execution restores & restarts.
    with sessions() as session:
        stored = session.get(Action, action_id)
        assert stored is not None
        assert stored.patch_sent_at is None
        assert stored.restart_sent_at is None

    done = executor.execute(
        {**action_snapshot, "dry_run_diff": preview.ui_diff()},
        sign({**action_snapshot, "dry_run_diff": preview.ui_diff()}, now=NOW),
    )
    assert done.outcome == "succeeded"
    assert done.configmap_restored is True
    assert done.restart_confirmed is True
    assert kube.configmaps["order-config"]["data"]["PAYMENT_TIMEOUT_MS"] == "1500"
    assert len([op for op in kube.configmap_patches if not op[2]]) == 1
    assert len(kube.real_patches) == 1
    assert len(audit.records) == 2


def test_corrupted_server_dry_run_response_is_rejected():
    kube = FakeKube()
    orig = kube.patch_configmap

    def lying_dry_run(namespace, name, operations, *, dry_run):
        res = orig(namespace, name, operations, dry_run=dry_run)
        # Fake server drops an unrelated key during dryRun=All
        res["data"].pop("PORT", None)
        return res

    kube.patch_configmap = lying_dry_run  # type: ignore[method-assign]
    res = make_executor(kube)[0].dry_run(_cm_proposal(), history=_history())
    assert res.ok is False
    assert res.code == "dry_run_invalid"


def test_server_dry_run_retaining_unpatched_broken_value_is_rejected():
    kube = FakeKube()
    orig = kube.patch_configmap

    def unapplied_dry_run(namespace, name, operations, *, dry_run):
        res = orig(namespace, name, operations, dry_run=dry_run)
        # Server pretends dry-run succeeded without actually changing the faulty key.
        res["data"]["PAYMENT_TIMEOUT_MS"] = "40"
        return res

    kube.patch_configmap = unapplied_dry_run  # type: ignore[method-assign]
    res = make_executor(kube)[0].dry_run(_cm_proposal(), history=_history())
    assert res.ok is False
    assert res.code == "dry_run_invalid"


@pytest.mark.parametrize(
    "status_override",
    [
        # Incomplete update: controller saw generation=2, but only 1 replica updated.
        {"observedGeneration": 2, "replicas": 2, "updatedReplicas": 1, "availableReplicas": 2},
        # Unavailable replicas while generation already observed.
        {"observedGeneration": 2, "replicas": 2, "updatedReplicas": 2, "availableReplicas": 0},
        # Extra old replica still terminating during independent rollout.
        {"observedGeneration": 2, "replicas": 3, "updatedReplicas": 2, "availableReplicas": 2},
        # ProgressDeadlineExceeded condition on observed generation.
        {
            "observedGeneration": 2,
            "replicas": 2,
            "updatedReplicas": 2,
            "availableReplicas": 2,
            "conditions": [
                {"type": "Progressing", "reason": "ProgressDeadlineExceeded"}
            ],
        },
    ],
)
def test_unsettled_deployment_states_with_observed_generation_refused(status_override):
    kube = FakeKube()
    kube.deployments["order"]["status"] = status_override
    res = make_executor(kube)[0].dry_run(_cm_proposal(), history=_history())
    assert res.ok is False
    assert res.code == "not_settled"
    assert kube.configmap_patches == []


def test_http_422_unrelated_validation_not_misclassified_as_resource_changed():
    kube_validation = FakeKube()

    def invalid_422(namespace, name, operations, *, dry_run):
        raise K8sError(
            "PATCH /api/v1/namespaces/shop/configmaps/order-config: HTTP 422 admission webhook rejected request",
            422,
        )

    kube_validation.patch_configmap = invalid_422  # type: ignore[method-assign]
    res_invalid = make_executor(kube_validation)[0].dry_run(
        _cm_proposal(), history=_history()
    )
    assert res_invalid.ok is False
    assert res_invalid.code == "kubernetes_error"

    kube_uid = FakeKube()

    def uid_422(namespace, name, operations, *, dry_run):
        raise K8sError("test failed at /metadata/uid", 422)

    kube_uid.patch_configmap = uid_422  # type: ignore[method-assign]
    res_uid = make_executor(kube_uid)[0].dry_run(_cm_proposal(), history=_history())
    assert res_uid.ok is False
    assert res_uid.code == "config_resource_recreated"

    kube_data = FakeKube()

    def data_422(namespace, name, operations, *, dry_run):
        raise K8sError("test failed at /data/PAYMENT_TIMEOUT_MS", 422)

    kube_data.patch_configmap = data_422  # type: ignore[method-assign]
    res_data = make_executor(kube_data)[0].dry_run(_cm_proposal(), history=_history())
    assert res_data.ok is False
    assert res_data.code == "config_value_changed"

    kube_409 = FakeKube()

    def conflict_409(namespace, name, operations, *, dry_run):
        raise K8sError("Conflict", 409)

    kube_409.patch_configmap = conflict_409  # type: ignore[method-assign]
    res_409 = make_executor(kube_409)[0].dry_run(_cm_proposal(), history=_history())
    assert res_409.ok is False
    assert res_409.code == "config_resource_changed"


# ------------------------------------------------------------------ regression


def test_existing_rollback_dry_run_and_execute_remain_intact():
    executor, kube, _ = make_executor()
    preview = executor.dry_run(proposal())
    assert preview.ok, preview.reason
    signed = sign(approved(dry_run_diff=preview.ui_diff()), now=NOW)
    done = executor.execute(approved(dry_run_diff=preview.ui_diff()), signed)
    assert done.outcome == "succeeded"
    assert len(kube.real_patches) == 1
