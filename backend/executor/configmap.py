"""ConfigMap revert planning, precondition checks, and server-side dry-run builder."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.actions.catalog import CONFIGMAP_ALLOWED_TARGETS, resolve_configmap_name
from app.actions.configmap import (
    ConfigMapResolutionError,
    HistoricalConfigMapChange,
    KeyChange,
    plan_configmap_restore,
    validate_configmap_key_change,
)
from app.telemetry.k8s import COMMIT_ANNOTATION
from executor.k8s import K8sError, KubeApi
from executor.models import (
    NAMESPACE,
    DryRunConfigMapResult,
    ExpectedConfigMap,
    ExpectedConfigMapKeyChange,
    Refused,
)
from executor.rollback import ACTION_ANNOTATION, revision_of, rollout_state

RESTARTED_AT_ANNOTATION = "kubectl.kubernetes.io/restartedAt"


class UncertainWriteError(Exception):
    """Raised when a 200 response from Kubernetes cannot confirm safe mutation."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


def restart_commit_note(action_id: str) -> str:
    return f"restart after ConfigMap revert by RootTrace action {action_id}"


def _json_pointer_escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def validate_configmap_target(
    target: str,
    configmap_name: str | None = None,
    deployment_name: str | None = None,
    namespace: str | None = NAMESPACE,
) -> str:
    """Validate service, ConfigMap, Deployment, and namespace pair for ConfigMap revert."""
    if namespace != NAMESPACE:
        raise Refused(
            "namespace_not_allowed", f"only namespace {NAMESPACE} is allowed"
        )
    if target not in CONFIGMAP_ALLOWED_TARGETS:
        raise Refused(
            "config_target_mismatch",
            f"target {target!r} is not an allowed ShopLite ConfigMap target",
        )
    expected_cm = resolve_configmap_name(target)
    if expected_cm is None:
        raise Refused(
            "config_target_mismatch",
            f"target {target!r} has no allowed ShopLite ConfigMap mapping",
        )
    if configmap_name is not None and configmap_name != expected_cm:
        raise Refused(
            "config_target_mismatch",
            f"ConfigMap {configmap_name!r} does not match expected {expected_cm!r}",
        )
    if deployment_name is not None and deployment_name != target:
        raise Refused(
            "config_target_mismatch",
            f"Deployment {deployment_name!r} does not match target service {target!r}",
        )
    return expected_cm


def validate_deployment_for_configmap_restart(
    deployment: Mapping[str, Any],
    *,
    expected_name: str,
    expected_state: Mapping[str, Any] | None = None,
) -> tuple[str, int, int]:
    """Validate associated Deployment exists, is settled, and return (uid, generation, revision)."""
    meta = deployment.get("metadata") or {}
    spec = deployment.get("spec") or {}
    status = deployment.get("status") or {}

    dep_name = meta.get("name")
    dep_ns = meta.get("namespace", NAMESPACE)
    if dep_name != expected_name or dep_ns != NAMESPACE:
        raise Refused(
            "config_target_mismatch",
            f"associated Deployment metadata does not match {NAMESPACE}/{expected_name}",
        )
    if spec.get("paused"):
        raise Refused("paused", "the associated Deployment is paused")
    if spec.get("replicas", 1) < 1:
        raise Refused(
            "scale_to_zero", "the associated Deployment has 0 replicas: refused"
        )

    dep_uid = meta.get("uid")
    generation = meta.get("generation")
    revision = revision_of(dict(deployment))
    if not isinstance(dep_uid, str) or not dep_uid:
        raise Refused(
            "malformed_cluster_state",
            f"Deployment {expected_name} is missing metadata.uid",
        )
    if (
        isinstance(generation, bool)
        or not isinstance(generation, int)
        or generation < 1
        or revision is None
        or revision < 1
        or rollout_state(deployment, generation) != "succeeded"
    ):
        raise Refused(
            "not_settled",
            "the associated Deployment rollout is not settled: try again",
        )

    if isinstance(expected_state, Mapping):
        prior_dep = expected_state.get("deployment")
        prior_uid = expected_state.get("deployment_uid")
        prior_gen = expected_state.get("deployment_generation")
        prior_rev = expected_state.get("deployment_revision")
        if prior_dep is not None and prior_dep != expected_name:
            raise Refused(
                "config_target_mismatch",
                "Deployment identity does not match approved expected state",
            )
        if prior_uid is not None and prior_uid != dep_uid:
            raise Refused(
                "config_resource_changed",
                f"associated Deployment {expected_name} was recreated since prior preview",
            )
        if (prior_gen is not None and prior_gen != generation) or (
            prior_rev is not None and prior_rev != revision
        ):
            raise Refused(
                "config_resource_changed",
                f"associated Deployment {expected_name} changed since prior preview",
            )

    return dep_uid, generation, revision


def build_configmap_patch(
    configmap: Mapping[str, Any],
    key_changes: Sequence[KeyChange],
) -> list[dict[str, Any]]:
    """Build atomic RFC 6902 JSON Patch replacing only changed ConfigMap data keys."""
    if not key_changes:
        raise Refused("config_no_changes", "no changed ConfigMap keys to patch")
    meta = configmap.get("metadata") or {}
    cm_uid = meta.get("uid")
    cm_rv = meta.get("resourceVersion")
    data = configmap.get("data")
    if not isinstance(cm_uid, str) or not cm_uid:
        raise Refused("malformed_cluster_state", "ConfigMap is missing metadata.uid")
    if not isinstance(cm_rv, str) or not cm_rv:
        raise Refused(
            "malformed_cluster_state", "ConfigMap is missing metadata.resourceVersion"
        )
    if not isinstance(data, Mapping):
        raise Refused("malformed_cluster_state", "ConfigMap is missing data object")

    ordered = sorted(key_changes, key=lambda kc: kc.key)
    ops: list[dict[str, Any]] = [
        {"op": "test", "path": "/metadata/uid", "value": cm_uid},
        {"op": "test", "path": "/metadata/resourceVersion", "value": cm_rv},
    ]
    for kc in ordered:
        validate_configmap_key_change(
            kc.key,
            kc.old_value,
            kc.new_value,
            configmap_name=str(meta.get("name") or "ConfigMap"),
        )
        pointer = f"/data/{_json_pointer_escape(kc.key)}"
        ops.append({"op": "test", "path": pointer, "value": kc.new_value})
    for kc in ordered:
        pointer = f"/data/{_json_pointer_escape(kc.key)}"
        ops.append({"op": "replace", "path": pointer, "value": kc.old_value})
    return ops


def _validate_dry_run_response(
    before: Mapping[str, Any],
    after: Any,
    *,
    configmap_name: str,
    patch_data: Mapping[str, str],
) -> None:
    if not isinstance(after, Mapping):
        raise Refused("dry_run_invalid", "ConfigMap dry-run response was not an object")
    before_meta = before.get("metadata") or {}
    after_meta = after.get("metadata") or {}
    if after_meta.get("name") != configmap_name:
        raise Refused(
            "dry_run_invalid",
            "server dry-run returned unexpected ConfigMap name",
        )
    if after_meta.get("uid") != before_meta.get("uid"):
        raise Refused(
            "dry_run_invalid",
            "server dry-run returned unexpected ConfigMap UID",
        )
    if (after_meta.get("annotations") or {}) != (before_meta.get("annotations") or {}):
        raise Refused(
            "dry_run_invalid",
            "server dry-run unexpectedly altered ConfigMap annotations",
        )
    if (after_meta.get("labels") or {}) != (before_meta.get("labels") or {}):
        raise Refused(
            "dry_run_invalid",
            "server dry-run unexpectedly altered ConfigMap labels",
        )

    before_data = before.get("data") or {}
    after_data = after.get("data")
    if not isinstance(after_data, Mapping) or set(after_data.keys()) != set(
        before_data.keys()
    ):
        raise Refused(
            "dry_run_invalid",
            "server dry-run altered ConfigMap key set unexpectedly",
        )
    for key, live_val in before_data.items():
        expected_val = patch_data[key] if key in patch_data else live_val
        if after_data.get(key) != expected_val:
            raise Refused(
                "dry_run_invalid",
                f"server dry-run did not preserve or restore key {key!r} accurately",
            )
    for key, restored_val in patch_data.items():
        if after_data.get(key) != restored_val:
            raise Refused(
                "dry_run_invalid",
                f"server dry-run did not restore key {key!r} to its historical value",
            )


def _classify_patch_k8s_error(exc: K8sError, *, configmap_name: str) -> Refused | None:
    """Map confirmed optimistic-concurrency / JSON Patch test failures; return None otherwise."""
    if exc.status == 409:
        return Refused(
            "config_resource_changed",
            f"ConfigMap {configmap_name} changed concurrently during dry run",
        )
    if exc.status != 422:
        return None
    msg = str(exc).lower()
    precondition_markers = (
        "test failed",
        "test operation",
        "precondition",
        "did not match",
        "does not match",
    )
    if not any(marker in msg for marker in precondition_markers):
        return None
    if "/metadata/uid" in msg:
        return Refused(
            "config_resource_recreated",
            f"ConfigMap {configmap_name} UID changed concurrently during dry run",
        )
    if "/metadata/resourceversion" in msg:
        return Refused(
            "config_resource_changed",
            f"ConfigMap {configmap_name} resourceVersion changed concurrently during dry run",
        )
    if "/data/" in msg:
        return Refused(
            "config_value_changed",
            f"ConfigMap {configmap_name} data changed concurrently during dry run",
        )
    return Refused(
        "config_resource_changed",
        f"ConfigMap {configmap_name} failed precondition check during dry run",
    )


def plan_configmap_dry_run(
    kube: KubeApi,
    *,
    action_row: dict[str, Any],
    history: HistoricalConfigMapChange | None,
) -> DryRunConfigMapResult:
    """Resolve live state, run server-side ConfigMap dryRun=All, and build preview."""
    target = action_row["target"]
    if history is None:
        raise Refused(
            "config_change_missing",
            "no verified historical ConfigMap change plan was resolved for this action",
        )

    configmap_name = validate_configmap_target(
        target,
        history.configmap_name,
        history.deployment_name,
        history.namespace,
    )
    if history.service != target:
        raise Refused(
            "config_target_mismatch",
            f"historical ConfigMap change service {history.service!r} does not match target {target!r}",
        )

    live_cm = kube.get_configmap(NAMESPACE, configmap_name)
    cm_meta = live_cm.get("metadata") or {}
    if cm_meta.get("name") != configmap_name or cm_meta.get("namespace", NAMESPACE) != NAMESPACE:
        raise Refused(
            "config_target_mismatch",
            f"ConfigMap metadata does not match {NAMESPACE}/{configmap_name}",
        )
    cm_uid = cm_meta.get("uid")
    cm_rv = cm_meta.get("resourceVersion")
    if not isinstance(cm_uid, str) or not cm_uid or not isinstance(cm_rv, str) or not cm_rv:
        raise Refused(
            "malformed_cluster_state",
            f"ConfigMap {configmap_name} is missing uid or resourceVersion",
        )

    if history.recorded_uid is not None and cm_uid != history.recorded_uid:
        raise Refused(
            "config_resource_recreated",
            f"ConfigMap {configmap_name} was deleted and recreated after the cited change",
        )
    if (
        history.recorded_resource_version is not None
        and cm_rv != history.recorded_resource_version
    ):
        raise Refused(
            "config_resource_changed",
            f"ConfigMap {configmap_name} changed after the cited historical change",
        )

    prior_diff = action_row.get("dry_run_diff")
    prior_expected = (
        prior_diff.get("expected")
        if isinstance(prior_diff, Mapping)
        and isinstance(prior_diff.get("expected"), Mapping)
        else None
    )

    live_deployment = kube.get_deployment(NAMESPACE, target)
    dep_uid, dep_gen, dep_rev = validate_deployment_for_configmap_restart(
        live_deployment,
        expected_name=target,
        expected_state=prior_expected,
    )

    expected_uid = (
        str(prior_expected["configmap_uid"])
        if prior_expected is not None and "configmap_uid" in prior_expected
        else None
    )
    expected_rv = (
        str(prior_expected["configmap_resource_version"])
        if prior_expected is not None and "configmap_resource_version" in prior_expected
        else None
    )

    try:
        plan = plan_configmap_restore(
            history,
            live_data=live_cm.get("data") or {},
            live_uid=cm_uid,
            live_resource_version=cm_rv,
            expected_uid=expected_uid,
            expected_resource_version=expected_rv,
        )
        operations = build_configmap_patch(live_cm, plan.key_changes)
    except ConfigMapResolutionError as err:
        raise Refused(err.code, err.message) from None

    try:
        after = kube.patch_configmap(NAMESPACE, configmap_name, operations, dry_run=True)
    except K8sError as exc:
        classified = _classify_patch_k8s_error(exc, configmap_name=configmap_name)
        if classified is not None:
            raise classified from None
        raise

    _validate_dry_run_response(
        live_cm,
        after,
        configmap_name=configmap_name,
        patch_data=plan.patch_data,
    )

    expected_model = ExpectedConfigMap(
        service=target,
        configmap=configmap_name,
        namespace=NAMESPACE,
        change_event_id=str(history.change_event_id),
        configmap_uid=cm_uid,
        configmap_resource_version=cm_rv,
        changes=[
            ExpectedConfigMapKeyChange(
                key=kc.key,
                from_value=kc.new_value,
                to_value=kc.old_value,
            )
            for kc in plan.key_changes
        ],
        deployment=target,
        deployment_uid=dep_uid,
        deployment_generation=dep_gen,
        deployment_revision=dep_rev,
        restart_required=True,
    )

    key_changes_out = [
        {
            "key": kc.key,
            "current_value": kc.new_value,
            "restored_value": kc.old_value,
        }
        for kc in plan.key_changes
    ]
    diff_lines = [
        line
        for kc in plan.key_changes
        for line in (f"- {kc.key}: {kc.new_value}", f"+ {kc.key}: {kc.old_value}")
    ]
    diff_lines.append(f"  deployment restart required: {target}")
    warnings = [
        f"Applying this revert will restart Deployment/{target} so pods reload restored ConfigMap values."
    ]

    result = DryRunConfigMapResult(
        ok=True,
        action_id=action_row["id"],
        action=dict(action_row),
        service=target,
        configmap=configmap_name,
        deployment=target,
        namespace=NAMESPACE,
        change_event_id=expected_model.change_event_id,
        key_changes=key_changes_out,
        changes=diff_lines,
        warnings=warnings,
        expected=expected_model.model_dump(),
        restart_required=True,
    )
    result.action["dry_run_diff"] = result.ui_diff()
    return result


def validate_live_configmap_for_execute(
    live_cm: Mapping[str, Any],
    expected: ExpectedConfigMap,
) -> list[KeyChange]:
    """Verify live ConfigMap matches approved UID, resourceVersion, and from_values."""
    meta = live_cm.get("metadata") or {}
    if (
        meta.get("name") != expected.configmap
        or meta.get("namespace", NAMESPACE) != expected.namespace
    ):
        raise Refused(
            "config_target_mismatch",
            f"ConfigMap metadata does not match {expected.namespace}/{expected.configmap}",
        )
    if meta.get("uid") != expected.configmap_uid:
        raise Refused(
            "config_resource_recreated",
            f"ConfigMap {expected.configmap} was deleted and recreated after approval",
        )
    if meta.get("resourceVersion") != expected.configmap_resource_version:
        raise Refused(
            "config_resource_changed",
            f"ConfigMap {expected.configmap} resourceVersion changed after approval",
        )
    data = live_cm.get("data")
    if not isinstance(data, Mapping):
        raise Refused("malformed_cluster_state", f"ConfigMap {expected.configmap} has no data")

    key_changes: list[KeyChange] = []
    for item in expected.changes:
        if item.key not in data or data[item.key] is None:
            raise Refused(
                "config_value_missing",
                f"Key {item.key!r} is missing from live ConfigMap {expected.configmap}",
            )
        if data[item.key] != item.from_value:
            raise Refused(
                "config_value_changed",
                f"Live value for key {item.key!r} on {expected.configmap} changed after approval",
            )
        key_changes.append(
            KeyChange(key=item.key, old_value=item.to_value, new_value=item.from_value)
        )
    return key_changes


def validate_configmap_patch_response(
    before_cm: Mapping[str, Any],
    patched_cm: Any,
    expected: ExpectedConfigMap,
) -> str:
    """Confirm 200 PATCH response restored approved keys without corrupting metadata/data."""
    if not isinstance(patched_cm, Mapping):
        raise UncertainWriteError(
            "malformed_k8s_response", "ConfigMap PATCH response was not an object"
        )
    before_meta = before_cm.get("metadata") or {}
    after_meta = patched_cm.get("metadata") or {}
    after_uid = after_meta.get("uid")
    after_rv = after_meta.get("resourceVersion")
    if after_meta.get("name") != expected.configmap or after_uid != expected.configmap_uid:
        raise UncertainWriteError(
            "malformed_k8s_response",
            "ConfigMap PATCH response returned unexpected name or UID",
        )
    if not isinstance(after_rv, str) or not after_rv:
        raise UncertainWriteError(
            "malformed_k8s_response",
            "ConfigMap PATCH response is missing resourceVersion",
        )
    if (after_meta.get("annotations") or {}) != (before_meta.get("annotations") or {}):
        raise UncertainWriteError(
            "malformed_k8s_response",
            "ConfigMap PATCH response unexpectedly altered annotations",
        )
    if (after_meta.get("labels") or {}) != (before_meta.get("labels") or {}):
        raise UncertainWriteError(
            "malformed_k8s_response",
            "ConfigMap PATCH response unexpectedly altered labels",
        )

    before_data = before_cm.get("data") or {}
    after_data = patched_cm.get("data")
    if not isinstance(after_data, Mapping) or set(after_data.keys()) != set(
        before_data.keys()
    ):
        raise UncertainWriteError(
            "malformed_k8s_response",
            "ConfigMap PATCH response altered key set unexpectedly",
        )
    expected_map = {item.key: item.to_value for item in expected.changes}
    for key, live_val in before_data.items():
        wanted_val = expected_map[key] if key in expected_map else live_val
        if after_data.get(key) != wanted_val:
            raise UncertainWriteError(
                "malformed_k8s_response",
                f"ConfigMap PATCH response did not reflect expected value for {key!r}",
            )
    return after_rv


def build_deployment_restart_patch(
    deployment: Mapping[str, Any],
    action_id: str,
    *,
    restarted_at_iso: str,
) -> list[dict[str, Any]]:
    """Atomic JSON Patch setting restart & action attribution annotations on Deployment."""
    meta = deployment.get("metadata") or {}
    dep_uid = meta.get("uid")
    dep_gen = meta.get("generation")
    if not isinstance(dep_uid, str) or not dep_uid:
        raise Refused("malformed_cluster_state", "Deployment is missing metadata.uid")
    if isinstance(dep_gen, bool) or not isinstance(dep_gen, int) or dep_gen < 1:
        raise Refused("malformed_cluster_state", "Deployment is missing metadata.generation")

    tmpl_meta = (deployment.get("spec") or {}).get("template", {}).get("metadata") or {}
    annotations = dict(tmpl_meta.get("annotations") or {})
    annotations[RESTARTED_AT_ANNOTATION] = restarted_at_iso
    annotations[ACTION_ANNOTATION] = action_id
    annotations[COMMIT_ANNOTATION] = restart_commit_note(action_id)

    return [
        {"op": "test", "path": "/metadata/uid", "value": dep_uid},
        {"op": "test", "path": "/metadata/generation", "value": dep_gen},
        {
            "op": "replace",
            "path": "/spec/template/metadata/annotations",
            "value": annotations,
        },
    ]


def classify_k8s_write_error(
    exc: K8sError, *, resource_name: str, is_configmap: bool
) -> tuple[str, bool, str]:
    """Return (code, definitive_non_mutation, safe_message) for a K8s PATCH error."""
    status = exc.status
    if status is None:
        return (
            "configmap_outcome_unknown" if is_configmap else "restart_outcome_unknown",
            False,
            f"{resource_name} PATCH sent with no response: reconcile before acting",
        )
    if status >= 500:
        return (
            "kubernetes_uncertain_5xx",
            False,
            f"{resource_name} PATCH returned HTTP {status}; write outcome uncertain",
        )
    if status in (401, 403):
        return (
            "kubernetes_auth_error",
            True,
            f"{resource_name} PATCH rejected by Kubernetes RBAC/auth (HTTP {status})",
        )
    if status == 404:
        return (
            "config_resource_missing" if is_configmap else "deployment_missing",
            True,
            f"{resource_name} not found (HTTP 404)",
        )
    if status == 409:
        return (
            "config_resource_changed",
            True,
            f"{resource_name} changed concurrently (HTTP 409)",
        )
    rejection = f"{resource_name} PATCH returned HTTP {status}"
    if status == 422:
        if is_configmap:
            classified = _classify_patch_k8s_error(exc, configmap_name=resource_name)
            if classified is not None:
                return classified.code, True, classified.reason
        else:
            msg = str(exc).lower()
            if "/metadata/uid" in msg:
                return (
                    "config_resource_recreated",
                    True,
                    f"Deployment {resource_name} UID changed concurrently",
                )
            if "/metadata/generation" in msg or "test failed" in msg:
                return (
                    "deployment_changed",
                    True,
                    f"Deployment {resource_name} generation changed concurrently",
                )
        return ("kubernetes_error", True, rejection)
    if status == 400:
        return ("kubernetes_error", True, rejection)
    return ("kubernetes_error", False, rejection)
