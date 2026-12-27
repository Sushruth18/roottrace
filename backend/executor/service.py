"""dry_run, execute and observe_action. Every path through any of them writes exactly
one audit record.

Refusals are returned, not raised; the one exception is the worker's Fenced, which is
audited and re-raised for the worker to handle. The only request that changes the
cluster is the PATCH in `_send_patch`, after the type, target, token, audit and
staleness checks, and inside the worker's fence (app.actions.fencing) when one is given.

An action is an `actions` row as app.actions has it: the ORM object, the API's ActionOut,
or a dict of the same fields.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError

from app.actions.catalog import CONFIGMAP_ALLOWED_TARGETS, resolve_configmap_name
from app.actions.configmap import HistoricalConfigMapChange
from app.actions.fencing import Observation, ObserveError, is_fenced_error
from app.actions.hashing import MissingExpectedStateError, compute_action_hash
from executor.approval import check_token, load_key
from executor.audit import OP_OBSERVE, AuditRecord, AuditSink
from executor.configmap import (
    RESTARTED_AT_ANNOTATION,
    UncertainWriteError,
    build_configmap_patch,
    build_deployment_restart_patch,
    classify_k8s_write_error,
    plan_configmap_dry_run,
    restart_commit_note,
    validate_configmap_patch_response,
    validate_configmap_target,
    validate_deployment_for_configmap_restart,
    validate_live_configmap_for_execute,
)
from executor.k8s import K8sError, KubeApi
from executor.models import (
    ACTION_TYPE,
    CONFIGMAP_ACTION_TYPE,
    CONFIGMAP_KIND,
    KIND,
    NAMESPACE,
    ActionSpec,
    DryRunConfigMapResult,
    DryRunResult,
    ExecuteResult,
    Expected,
    ExpectedConfigMap,
    Refused,
)
from executor.rollback import (
    ACTION_ANNOTATION,
    COMMIT_ANNOTATION,
    Plan,
    build_patch,
    diff_templates,
    images_of,
    owned_replicasets,
    plan_rollback,
    revision_of,
    rollout_state,
    shop_services,
    template_annotations,
)

logger = logging.getLogger("executor")

ROLLOUT_TIMEOUT_S = 180.0
POLL_S = 2.0
_PATCH_ATTEMPTS = 3
# status is read for the guard below; the action hash does not cover it.
_ROW_FIELDS = (*ActionSpec.model_fields, "status", "result")
# A row in one of these never starts a rollback, even with a valid token.
_DEAD_STATUSES = ("cancelled", "blocked", "rejected", "expired")
_ALLOWED_ACTION_TYPES = (ACTION_TYPE, CONFIGMAP_ACTION_TYPE)


@dataclass
class _Call:
    """What the audit record needs, filled in as it becomes known."""

    action_id: str = "unknown"
    type: str = "unknown"
    target: str = "unknown"
    action_hash: str | None = None
    approver: str | None = None


@dataclass
class _Note:
    """code and reason for an audit record that has no result object."""

    code: str | None
    reason: str | None


class _Unconfirmed(Exception):
    """The PATCH may have reached the API server, and no answer says whether it did."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


def _text(raw: Mapping, key: str, limit: int = 64) -> str:
    value = raw.get(key)
    return value[:limit] if isinstance(value, str) and value else "unknown"


def _row(raw: Any) -> Mapping[str, Any]:
    """The action as a mapping, whichever of the three forms it came in."""
    if isinstance(raw, BaseModel):
        raw = raw.model_dump()
    elif not isinstance(raw, Mapping):
        if not hasattr(raw, "action_id"):
            return {}
        raw = {name: getattr(raw, name, None) for name in _ROW_FIELDS}
    if isinstance(raw.get("id"), uuid.UUID):
        raw = {**raw, "id": str(raw["id"])}
    return raw


def _dry_run_target(row: Mapping) -> tuple[str, str, str]:
    """namespace, kind and name: as the stored dry run says, else the defaults."""
    diff = row.get("dry_run_diff")
    diff = diff if isinstance(diff, Mapping) else {}
    name = _text(row, "target")
    if row.get("action_id") == CONFIGMAP_ACTION_TYPE:
        default_kind = CONFIGMAP_KIND
        default_name = resolve_configmap_name(name) or name
    else:
        default_kind = KIND
        default_name = name
    kind, _, name_seen = _text(diff, "resource", 128).partition("/")
    return (
        _text(diff, "namespace") if "namespace" in diff else NAMESPACE,
        kind if "resource" in diff else default_kind,
        name_seen[:64] if "resource" in diff else default_name,
    )


def _hash(action: ActionSpec) -> str:
    try:
        return compute_action_hash(action.model_dump())
    except MissingExpectedStateError as exc:
        if action.action_id == CONFIGMAP_ACTION_TYPE:
            raise Refused("missing_dry_run_expected", str(exc)) from None
        raise Refused("malformed_action", "the action is not plain JSON") from None
    except (TypeError, ValueError):
        raise Refused("malformed_action", "the action is not plain JSON") from None


def _expected(action: ActionSpec) -> Expected:
    block = (action.dry_run_diff or {}).get("expected")
    if block is None:
        raise Refused("malformed_action", "dry_run_diff has no expected block")
    try:
        return Expected.model_validate(block)
    except ValidationError:
        raise Refused(
            "malformed_action", "dry_run_diff.expected is not the documented shape"
        ) from None


def _expected_configmap(action: ActionSpec) -> ExpectedConfigMap:
    block = (action.dry_run_diff or {}).get("expected")
    if block is None:
        raise Refused("malformed_action", "dry_run_diff has no expected block")
    try:
        return ExpectedConfigMap.model_validate(block)
    except ValidationError:
        raise Refused(
            "malformed_action", "dry_run_diff.expected is not a valid ConfigMap plan"
        ) from None


class Executor:
    def __init__(
        self,
        kube: KubeApi,
        audit: AuditSink,
        key: Any = None,  # pydantic SecretStr; only execute needs it
        *,
        services: frozenset[str] | None = None,
        configmap_resolver: Callable[[Any], HistoricalConfigMapChange | None] | None = None,
        rollout_timeout_s: float = ROLLOUT_TIMEOUT_S,
        poll_s: float = POLL_S,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], object] = time.sleep,
    ) -> None:
        self._kube = kube
        self._audit = audit
        self._key = key
        self._services = shop_services() if services is None else services
        self._configmap_resolver = configmap_resolver
        self._timeout = rollout_timeout_s
        self._poll = poll_s
        self._now = now
        self._monotonic = monotonic
        self._sleep = sleep
        # First results by action id. Across processes the cluster remembers instead:
        # the action id is on the ReplicaSet the rollback created.
        self._done: dict[str, ExecuteResult] = {}

    # -------------------------------------------------------- checks

    def _parse(self, raw: Any, call: _Call) -> ActionSpec:
        row = _row(raw)
        call.action_id = _text(row, "id")
        call.type = _text(row, "action_id")
        namespace, kind, target_name = _dry_run_target(row)
        call.target = f"{namespace}/{kind}/{target_name}"
        kind_of_action = row.get("action_id")
        # Asked before validation: a delete or scale proposal of any shape says so.
        if (
            isinstance(kind_of_action, str)
            and kind_of_action not in _ALLOWED_ACTION_TYPES
        ):
            raise Refused("type_not_allowed", "type not allowed")
        try:
            return ActionSpec.model_validate(dict(row))
        except ValidationError as exc:
            fields = sorted({".".join(map(str, e["loc"])) for e in exc.errors()})
            raise Refused(
                "malformed_action", f"malformed action: {', '.join(fields)[:200]}"
            ) from None

    def _check_target(self, action: ActionSpec) -> None:
        namespace, kind, name = _dry_run_target(action.model_dump())
        if namespace != NAMESPACE:
            raise Refused(
                "namespace_not_allowed", f"only namespace {NAMESPACE} is allowed"
            )
        if action.action_id == CONFIGMAP_ACTION_TYPE:
            if kind != CONFIGMAP_KIND:
                raise Refused(
                    "kind_not_allowed", f"only a {CONFIGMAP_KIND} can be reverted"
                )
            if action.target not in CONFIGMAP_ALLOWED_TARGETS:
                raise Refused(
                    "config_target_mismatch",
                    f"target {action.target!r} is not an allowed ShopLite ConfigMap target",
                )
            expected_cm = validate_configmap_target(
                action.target,
                name,
                action.target,
                namespace,
            )
            if name != expected_cm:
                raise Refused(
                    "config_target_mismatch",
                    f"ConfigMap {name!r} does not match expected {expected_cm!r}",
                )
            if action.params:
                raise Refused(
                    "params_not_allowed", "a ConfigMap revert takes no params"
                )
            return

        if kind != KIND:
            raise Refused("kind_not_allowed", f"only a {KIND} can be rolled back")
        if action.target not in self._services:
            raise Refused(
                "deployment_not_allowed", "the Deployment is not a ShopLite service"
            )
        if name != action.target:
            raise Refused(
                "malformed_action", "the dry run is of another Deployment than target"
            )
        if str(action.params.get("replicas")) == "0":
            raise Refused("scale_to_zero", "scaling to 0 is refused")
        if action.params:
            raise Refused("params_not_allowed", "a rollback takes no params")

    def _read(self, name: str) -> tuple[dict, list[dict]]:
        deployment = self._kube.get_deployment(NAMESPACE, name)
        return deployment, self._kube.list_replicasets(NAMESPACE)

    def _record(self, operation: str, call: _Call, result: Any, outcome: str) -> None:
        record = AuditRecord(
            at=self._now(),
            operation=operation,
            action_id=call.action_id,
            type=call.type,
            target=call.target,
            outcome=outcome,
            code=getattr(result, "code", None),
            reason=getattr(result, "reason", None),
            configmap_restored=getattr(result, "configmap_restored", None),
            restart_confirmed=getattr(result, "restart_confirmed", None),
            needs_inspection=getattr(result, "needs_inspection", None),
            approver=call.approver,
            action_hash=call.action_hash,
        )
        try:
            self._audit.write(record)
        except Exception as exc:  # noqa: BLE001 - a sink must not lose the result
            logger.error(
                "audit write failed (%s) for action %s %s %s",
                type(exc).__name__,
                record.action_id,
                operation,
                outcome,
            )
            if result is not None:
                result.audited = False

    # -------------------------------------------------------- dry run

    def dry_run(
        self,
        raw: Any,
        *,
        history: HistoricalConfigMapChange | None = None,
    ) -> DryRunResult | DryRunConfigMapResult:
        """What executing would change, from a server-side dry run."""
        call = _Call()
        result: DryRunResult | DryRunConfigMapResult | None = None
        outcome = "error"
        try:
            try:
                result = self._dry_run(raw, call, history=history)
                outcome = "ok"
            except Refused as exc:
                if call.type == CONFIGMAP_ACTION_TYPE:
                    result = DryRunConfigMapResult(
                        False, call.action_id, exc.code, exc.reason
                    )
                else:
                    result = DryRunResult(False, call.action_id, exc.code, exc.reason)
                outcome = "refused"
            except K8sError as exc:
                if call.type == CONFIGMAP_ACTION_TYPE:
                    result = DryRunConfigMapResult(
                        False, call.action_id, "kubernetes_error", "Kubernetes dry run failed"
                    )
                else:
                    result = DryRunResult(
                        False, call.action_id, "kubernetes_error", str(exc)
                    )
                outcome = "refused"
        finally:
            self._record("dry_run", call, result, outcome)
        return result

    def _dry_run(
        self,
        raw: Any,
        call: _Call,
        *,
        history: HistoricalConfigMapChange | None = None,
    ) -> DryRunResult | DryRunConfigMapResult:
        action = self._parse(raw, call)
        self._check_target(action)
        if action.action_id == CONFIGMAP_ACTION_TYPE:
            resolved = (
                history
                if history is not None
                else (
                    self._configmap_resolver(raw)
                    if self._configmap_resolver is not None
                    else None
                )
            )
            cm_result = plan_configmap_dry_run(
                self._kube,
                action_row=action.model_dump(),
                history=resolved,
            )
            cm_result.action_hash = call.action_hash = compute_action_hash(
                cm_result.action
            )
            return cm_result
        deployment, replicasets = self._read(action.target)
        plan = plan_rollback(deployment, replicasets)
        patch = build_patch(deployment, plan, action.id)
        after = self._kube.patch_deployment(
            NAMESPACE, action.target, patch, dry_run=True
        )
        replicas = after["spec"].get("replicas", 1)
        if replicas < 1:
            raise Refused("scale_to_zero", "the patch would leave 0 replicas")
        result = DryRunResult(
            ok=True,
            action_id=action.id,
            action=action.model_dump(),
            expected=Expected(
                from_revision=plan.from_revision,
                from_images=plan.from_images,
                to_revision=plan.to_revision,
                to_images=plan.to_images,
            ).model_dump(),
            from_revision=plan.from_revision,
            to_revision=plan.to_revision,
            revision_history_limit=deployment["spec"].get("revisionHistoryLimit"),
            **diff_templates(
                deployment["spec"]["template"],
                after["spec"]["template"],
                (plan.replicas, replicas),
            ),
        )
        result.action["dry_run_diff"] = result.ui_diff()
        result.action_hash = call.action_hash = compute_action_hash(result.action)
        return result

    # -------------------------------------------------------- observe

    def observe_action(self, raw: Any) -> Observation:
        """What the cluster says about this action now, for MS's reconcile_action.

        Reads only (the Deployment and its ReplicaSets, with the executor's identity).
        Raises ObserveError when the action is not one the executor runs, the
        Deployment is missing, or the API server cannot be read: the state is unknown.
        """
        call = _Call()
        outcome, code, reason = "unknown", None, None
        try:
            try:
                action = self._parse(raw, call)
                self._check_target(action)
                if action.action_id == CONFIGMAP_ACTION_TYPE:
                    expected_cm = _expected_configmap(action)
                    live_cm = self._kube.get_configmap(NAMESPACE, expected_cm.configmap)
                    deployment, replicasets = self._read(expected_cm.deployment)
                    obs = self._observation(action, deployment, replicasets)
                    cm_meta = live_cm.get("metadata") or {}
                    cm_data = live_cm.get("data") or {}
                    uid_matches = cm_meta.get("uid") == expected_cm.configmap_uid
                    cm_rv = cm_meta.get("resourceVersion")
                    values_match = all(
                        cm_data.get(c.key) == c.to_value for c in expected_cm.changes
                    )
                    unchanged_pre = (
                        uid_matches
                        and cm_rv == expected_cm.configmap_resource_version
                        and all(
                            cm_data.get(c.key) == c.from_value
                            for c in expected_cm.changes
                        )
                    )
                    row = _row(raw)
                    row_result = (
                        row.get("result")
                        if isinstance(row.get("result"), Mapping)
                        else {}
                    )
                    dep_meta = deployment.get("metadata") or {}
                    dep_tmpl_ann = template_annotations(deployment)
                    dep_rev = revision_of(deployment)
                    expected_restarted_at = row_result.get("restarted_at")
                    expected_images = row_result.get("images")
                    expected_new_rev = row_result.get("new_revision")
                    newer_rs = any(
                        (revision_of(rs) or 0) > expected_cm.deployment_revision + 1
                        for rs in replicasets
                        if (rs.get("metadata") or {})
                        .get("name", "")
                        .startswith(f"{expected_cm.deployment}-")
                        or any(
                            ref.get("kind") == "Deployment"
                            and ref.get("name") == expected_cm.deployment
                            for ref in (rs.get("metadata") or {}).get("ownerReferences")
                            or []
                        )
                    )
                    restarted_by_action = (
                        dep_meta.get("uid") == expected_cm.deployment_uid
                        and dep_meta.get("generation")
                        == expected_cm.deployment_generation + 1
                        and dep_tmpl_ann.get(ACTION_ANNOTATION) == action.id
                        and dep_tmpl_ann.get(COMMIT_ANNOTATION)
                        == restart_commit_note(action.id)
                        and bool(dep_tmpl_ann.get(RESTARTED_AT_ANNOTATION))
                        and (
                            expected_restarted_at is None
                            or dep_tmpl_ann.get(RESTARTED_AT_ANNOTATION)
                            == expected_restarted_at
                        )
                        and (
                            not expected_images
                            or obs.images == dict(expected_images)
                        )
                        and (
                            dep_rev == expected_cm.deployment_revision + 1
                            and (expected_new_rev is None or dep_rev == expected_new_rev)
                        )
                        and not newer_rs
                    )
                    observation = Observation(
                        applied=obs.applied,
                        current=obs.current,
                        revision=obs.revision,
                        images=obs.images,
                        rollout_complete=obs.rollout_complete,
                        observed_at=obs.observed_at,
                        configmap_uid_matches=uid_matches,
                        configmap_rv=str(cm_rv) if cm_rv is not None else None,
                        configmap_values_match=values_match,
                        configmap_unchanged_prestate=unchanged_pre,
                        deployment_restarted_by_action=restarted_by_action,
                        restarted_at=dep_tmpl_ann.get(RESTARTED_AT_ANNOTATION),
                    )
                    outcome = "observed"
                    reason = (
                        f"applied={observation.applied} current={observation.current} "
                        f"cm_uid_ok={uid_matches} cm_values_ok={values_match} "
                        f"rollout_complete={observation.rollout_complete}"
                    )
                    return observation
                deployment, replicasets = self._read(action.target)
            except Refused as exc:
                code, reason = exc.code, exc.reason
                raise ObserveError(
                    f"cannot observe this action: {exc.reason}"
                ) from None
            except K8sError as exc:
                code = "deployment_missing" if exc.status == 404 else "kubernetes_error"
                reason = "Kubernetes observation failed" if call.type == CONFIGMAP_ACTION_TYPE else str(exc)[:300]
                raise ObserveError(f"cannot read the cluster: {reason}") from None
            observation = self._observation(action, deployment, replicasets)
            wanted = _expected(action).to_images if action.dry_run_diff else None
            outcome = "observed"
            reason = (
                f"applied={observation.applied} current={observation.current} "
                f"revision={observation.revision} "
                f"rollout_complete={observation.rollout_complete} "
                f"images_match={observation.images == wanted}"
            )
            return observation
        except Refused as exc:  # from _expected: a malformed expected block
            code, reason = exc.code, exc.reason
            raise ObserveError(f"cannot observe this action: {exc.reason}") from None
        finally:
            self._record(OP_OBSERVE, call, _Note(code, reason), outcome)

    def _observation(
        self, action: ActionSpec, deployment: dict, replicasets: list[dict]
    ) -> Observation:
        """applied: the action id is on the Deployment or a ReplicaSet it created.
        current: the Deployment's template still carries it (nothing replaced it).
        images: the running template's container -> image (reconcile compares them
        with dry_run_diff.expected.to_images). rollout_complete: the controller has
        seen this generation and every replica is updated and available."""
        generation = deployment["metadata"]["generation"]
        return Observation(
            applied=self._created_by(action.id, deployment, replicasets) is not None,
            current=template_annotations(deployment).get(ACTION_ANNOTATION)
            == action.id,
            revision=revision_of(deployment),
            images=images_of(deployment["spec"]["template"]),
            rollout_complete=self._rollout_state(deployment, generation) == "succeeded",
            observed_at=self._now(),
        )

    # -------------------------------------------------------- execute

    def execute(
        self,
        raw: Any,
        token: str | None,
        *,
        fence: AbstractContextManager[Any] | None = None,
        restart_fence: AbstractContextManager[Any] | None = None,
    ) -> ExecuteResult:
        """Roll back or revert ConfigMap, once, if the token approves exactly this action.

        `fence` (and `restart_fence` for `revert_configmap`) are entered strictly around
        each individual Kubernetes PATCH; if entering either raises Fenced, nothing is
        sent for that step and Fenced is re-raised after the audit record.
        """
        call = _Call()
        result: ExecuteResult | None = None
        outcome = "error"
        try:
            try:
                result = self._execute(
                    raw,
                    token,
                    call,
                    fence or nullcontext(),
                    restart_fence or nullcontext(),
                )
                outcome = "replayed" if result.replayed else result.outcome
            except Refused as exc:
                result = ExecuteResult(
                    "refused",
                    call.action_id,
                    exc.code,
                    exc.reason,
                    action_hash=call.action_hash,
                )
                outcome = "refused"
            except K8sError as exc:
                result = ExecuteResult(
                    "refused",
                    call.action_id,
                    "kubernetes_error",
                    "Kubernetes request failed" if call.type == CONFIGMAP_ACTION_TYPE else str(exc),
                    action_hash=call.action_hash,
                )
                outcome = "refused"
            except Exception as exc:
                if not is_fenced_error(exc):
                    raise
                # The worker lost its lease or the row: no PATCH was sent for the fenced step.
                result = ExecuteResult(
                    "refused",
                    call.action_id,
                    "fenced",
                    str(exc)[:300] or "execution fenced",
                    action_hash=call.action_hash,
                )
                outcome = "refused"
                raise
        finally:
            self._record("execute", call, result, outcome)
        return result

    def _execute(
        self,
        raw: Any,
        token: str | None,
        call: _Call,
        fence: AbstractContextManager[Any],
        restart_fence: AbstractContextManager[Any],
    ) -> ExecuteResult:
        action = self._parse(raw, call)
        # Before the hash: MS's hash refuses these shapes, and the refusal code is
        # more useful than "malformed_action".
        self._check_target(action)
        digest = call.action_hash = _hash(action)
        if action.action_id == CONFIGMAP_ACTION_TYPE:
            cm_expected = _expected_configmap(action)
            claims = check_token(
                token,
                load_key(self._key),
                action_id=action.id,
                action_hash=digest,
                now=self._now(),
            )
            call.approver = claims.user_id
            first = self._done.get(action.id)
            if first is not None:
                if first.action_hash != digest:
                    raise Refused(
                        "action_id_reused", "this action id ran a different action"
                    )
                return replace(first, replayed=True)
            return self._execute_configmap(
                action,
                cm_expected,
                digest,
                _row(raw).get("status"),
                fence,
                restart_fence,
            )

        expected = _expected(action)
        claims = check_token(
            token,
            load_key(self._key),
            action_id=action.id,
            action_hash=digest,
            now=self._now(),
        )
        call.approver = claims.user_id

        first = self._done.get(action.id)
        if first is not None:
            if first.action_hash != digest:
                raise Refused(
                    "action_id_reused", "this action id ran a different action"
                )
            return replace(first, replayed=True)
        return self._apply(action, expected, digest, _row(raw).get("status"), fence)

    def _execute_configmap(
        self,
        action: ActionSpec,
        expected: ExpectedConfigMap,
        digest: str,
        status: Any,
        patch_fence: AbstractContextManager[Any],
        restart_fence: AbstractContextManager[Any],
    ) -> ExecuteResult:
        started = self._monotonic()
        if status in _DEAD_STATUSES:
            raise Refused("status_not_allowed", f"the action is {status}")
        if not self._audit.ready():
            raise Refused(
                "audit_unavailable", "the audit log cannot be written: not acting"
            )

        # Operation 1 preflight: validate ConfigMap and settled Deployment.
        live_cm = self._kube.get_configmap(NAMESPACE, expected.configmap)
        key_changes = validate_live_configmap_for_execute(live_cm, expected)
        live_dep = self._kube.get_deployment(NAMESPACE, expected.deployment)
        validate_deployment_for_configmap_restart(
            live_dep,
            expected_name=expected.deployment,
            expected_state=expected.model_dump(),
        )
        cm_patch = build_configmap_patch(live_cm, key_changes)

        # Operation 1: ConfigMap PATCH inside durable pre-write intent fence.
        patched_cm: dict[str, Any] | None = None
        try:
            with patch_fence:
                patched_cm = self._kube.patch_configmap(
                    NAMESPACE, expected.configmap, cm_patch, dry_run=False
                )
        except K8sError as exc:
            code, definitive, reason = classify_k8s_write_error(
                exc, resource_name=expected.configmap, is_configmap=True
            )
            if definitive:
                return ExecuteResult(
                    "refused",
                    action.id,
                    code,
                    reason,
                    action_hash=digest,
                    configmap_restored=False,
                    restart_confirmed=False,
                )
            res = ExecuteResult(
                "indeterminate",
                action.id,
                code,
                reason,
                action_hash=digest,
                configmap_restored=None,
                restart_confirmed=False,
                needs_inspection=True,
            )
            self._done[action.id] = res
            return replace(res)

        try:
            post_patch_rv = validate_configmap_patch_response(
                live_cm, patched_cm, expected
            )
        except UncertainWriteError as exc:
            res = ExecuteResult(
                "indeterminate",
                action.id,
                exc.code,
                exc.reason,
                action_hash=digest,
                configmap_restored=None,
                restart_confirmed=False,
                needs_inspection=True,
            )
            self._done[action.id] = res
            return replace(res)

        # Inter-step verification: re-read ConfigMap and Deployment before restart.
        try:
            live_cm_after = self._kube.get_configmap(NAMESPACE, expected.configmap)
            live_dep_after = self._kube.get_deployment(NAMESPACE, expected.deployment)
        except K8sError:
            return ExecuteResult(
                "failed",
                action.id,
                "kubernetes_error",
                "ConfigMap restored, but pre-restart cluster read failed",
                action_hash=digest,
                configmap_restored=True,
                restart_confirmed=False,
                post_patch_rv=post_patch_rv,
                needs_inspection=True,
            )

        after_meta = live_cm_after.get("metadata") or {}
        after_data = live_cm_after.get("data") or {}
        if (
            after_meta.get("uid") != expected.configmap_uid
            or after_meta.get("resourceVersion") != post_patch_rv
            or any(after_data.get(c.key) != c.to_value for c in expected.changes)
        ):
            return ExecuteResult(
                "failed",
                action.id,
                "config_resource_changed",
                f"ConfigMap {expected.configmap} changed independently before Deployment restart; partial execution halted",
                action_hash=digest,
                configmap_restored=True,
                restart_confirmed=False,
                post_patch_rv=post_patch_rv,
                needs_inspection=True,
            )

        restarted_at_iso = self._now().isoformat().replace("+00:00", "Z")
        try:
            validate_deployment_for_configmap_restart(
                live_dep_after,
                expected_name=expected.deployment,
                expected_state=expected.model_dump(),
            )
            restart_patch = build_deployment_restart_patch(
                live_dep_after,
                action.id,
                restarted_at_iso=restarted_at_iso,
            )
        except Refused as exc:
            return ExecuteResult(
                "failed",
                action.id,
                exc.code,
                f"ConfigMap restored, but Deployment restart refused: {exc.reason}",
                action_hash=digest,
                configmap_restored=True,
                restart_confirmed=False,
                post_patch_rv=post_patch_rv,
                needs_inspection=True,
            )

        # Operation 2: Deployment restart PATCH inside separate restart_sent_at fence.
        patched_dep: dict[str, Any] | None = None
        try:
            with restart_fence:
                patched_dep = self._kube.patch_deployment(
                    NAMESPACE, expected.deployment, restart_patch, dry_run=False
                )
        except K8sError as exc:
            code, definitive, reason = classify_k8s_write_error(
                exc, resource_name=expected.deployment, is_configmap=False
            )
            if definitive:
                return ExecuteResult(
                    "failed",
                    action.id,
                    code,
                    f"ConfigMap restored, but Deployment restart rejected: {reason}",
                    action_hash=digest,
                    configmap_restored=True,
                    restart_confirmed=False,
                    post_patch_rv=post_patch_rv,
                    needs_inspection=True,
                )
            res = ExecuteResult(
                "indeterminate",
                action.id,
                code,
                reason,
                action_hash=digest,
                configmap_restored=True,
                restart_confirmed=None,
                restarted_at=restarted_at_iso,
                images=images_of(live_dep_after["spec"]["template"]),
                post_patch_rv=post_patch_rv,
                needs_inspection=True,
            )
            self._done[action.id] = res
            return replace(res)

        if not isinstance(patched_dep, Mapping) or not isinstance(
            (patched_dep.get("metadata") or {}).get("generation"), int
        ):
            res = ExecuteResult(
                "indeterminate",
                action.id,
                "malformed_k8s_response",
                "Deployment restart PATCH response missing metadata.generation",
                action_hash=digest,
                configmap_restored=True,
                restart_confirmed=None,
                restarted_at=restarted_at_iso,
                images=images_of(live_dep_after["spec"]["template"]),
                post_patch_rv=post_patch_rv,
                needs_inspection=True,
            )
            self._done[action.id] = res
            return replace(res)

        rollout_outcome = self._wait(
            action, expected.deployment_generation + 1,
            restart=(expected, restarted_at_iso, images_of(live_dep_after["spec"]["template"])),
        )
        duration_s = round(self._monotonic() - started, 1)
        if rollout_outcome != "succeeded":
            return ExecuteResult(
                "failed",
                action.id,
                f"rollout_{rollout_outcome}",
                f"ConfigMap restored, but Deployment restart rollout ended with {rollout_outcome}",
                action_hash=digest,
                duration_s=duration_s,
                configmap_restored=True,
                restart_confirmed=False,
                post_patch_rv=post_patch_rv,
                needs_inspection=True,
            )

        result = ExecuteResult(
            "succeeded",
            action.id,
            action_hash=digest,
            duration_s=duration_s,
            configmap_restored=True,
            restart_confirmed=True,
            post_patch_rv=post_patch_rv,
            restarted_at=restarted_at_iso,
            images=images_of(patched_dep["spec"]["template"]),
        )
        try:
            created = self._created_by(action.id, *self._read(expected.deployment))
        except K8sError:
            created = None
        if created is not None:
            result.new_replicaset = created["metadata"]["name"]
            result.new_revision = revision_of(created)
        self._done[action.id] = result
        return replace(result)

    def _send_patch(
        self, name: str, patch: list[dict], fence: AbstractContextManager[Any]
    ) -> dict | None:
        """The one request that changes the cluster, and the only code inside the fence.

        Returns the API server's answer, or None when no answer came (the PATCH may
        have landed). Raises K8sError when the server answered with an error (nothing
        applied; the fence rolls back), Fenced or Refused when the fence could not be
        entered (nothing sent), and _Unconfirmed when the PATCH went out but the fence
        could not record it. Never sends twice.
        """
        entered = sent = False
        answer: dict | None = None
        try:
            with fence:
                entered = True
                try:
                    answer = self._kube.patch_deployment(
                        NAMESPACE, name, patch, dry_run=False
                    )
                except K8sError as exc:
                    if exc.status is not None:
                        raise  # answered no: not applied, so leave patch_sent_at NULL
                    # No answer: leave the fence cleanly so patch_sent_at is recorded.
                    logger.warning("PATCH %s sent, no answer: %s", name, exc)
                sent = True
        except Exception as exc:
            if sent:
                raise _Unconfirmed(
                    "fence_commit_failed",
                    f"the patch was sent but the fence could not record it "
                    f"({type(exc).__name__}): reconcile before doing anything else",
                ) from None
            if entered or is_fenced_error(exc):
                raise  # an answered K8sError (or a bug) from the PATCH, or Fenced
            raise Refused(
                "fence_unavailable",
                f"the execution fence could not be taken ({type(exc).__name__}): "
                "nothing was sent",
            ) from None
        return answer

    def _apply(
        self,
        action: ActionSpec,
        expected: Expected,
        digest: str,
        status: Any,
        fence: AbstractContextManager[Any],
    ) -> ExecuteResult:
        started = self._monotonic()
        for attempt in range(1, _PATCH_ATTEMPTS + 1):
            deployment, replicasets = self._read(action.target)
            if self._created_by(action.id, deployment, replicasets):
                return self._earlier_result(
                    action, expected, digest, deployment, replicasets
                )
            # After the replay check: an action that already ran keeps its result.
            if status in _DEAD_STATUSES:
                raise Refused("status_not_allowed", f"the action is {status}")
            if not self._audit.ready():
                raise Refused(
                    "audit_unavailable", "the audit log cannot be written: not acting"
                )
            self._check_not_stale(expected, deployment)
            plan = plan_rollback(deployment, replicasets)
            self._check_rollback_target(expected, plan)
            patch = build_patch(deployment, plan, action.id)
            try:
                patched = self._send_patch(action.target, patch, fence)
            except _Unconfirmed as exc:
                return self._indeterminate(action, digest, plan, exc.code, exc.reason)
            except K8sError as exc:
                # 409/422: the server refused it because the Deployment changed since
                # it was read; nothing was applied. Read and check everything again.
                if exc.status not in (409, 422) or attempt == _PATCH_ATTEMPTS:
                    raise
                continue
            if patched is not None:
                break
            # No answer: the patch may or may not have landed. Look, never resend.
            try:
                patched = self._kube.get_deployment(NAMESPACE, action.target)
            except K8sError:
                return self._indeterminate(
                    action,
                    digest,
                    plan,
                    "outcome_unknown",
                    "the patch was sent but no answer came and the Deployment cannot "
                    "be read: reconcile before doing anything else",
                )
            if template_annotations(patched).get(ACTION_ANNOTATION) == action.id:
                break
            return self._indeterminate(
                action,
                digest,
                plan,
                "outcome_unknown",
                "the patch was sent but no answer came and it is not on the "
                "Deployment yet: reconcile before doing anything else",
            )

        # From here on the cluster has changed: report it, never "refused".
        result = ExecuteResult(
            outcome=self._wait(action, patched["metadata"]["generation"]),
            action_id=action.id,
            action_hash=digest,
            from_revision=plan.from_revision,
            to_revision=plan.to_revision,
        )
        result.duration_s = round(self._monotonic() - started, 1)
        try:
            created = self._created_by(action.id, *self._read(action.target))
        except K8sError as exc:
            logger.warning("cannot read the new ReplicaSet: %s", exc)
            created = None
        if created is not None:
            result.new_replicaset = created["metadata"]["name"]
            result.new_revision = revision_of(created)
        self._done[action.id] = result
        return replace(result)

    def _indeterminate(
        self, action: ActionSpec, digest: str, plan: Plan, code: str, reason: str
    ) -> ExecuteResult:
        """The PATCH may have landed. Remembered, so this process never sends it again."""
        result = ExecuteResult(
            "indeterminate",
            action.id,
            code,
            reason,
            action_hash=digest,
            from_revision=plan.from_revision,
            to_revision=plan.to_revision,
        )
        self._done[action.id] = result
        return replace(result)

    @staticmethod
    def _created_by(
        action_id: str, deployment: dict, replicasets: list[dict]
    ) -> dict | None:
        """The first ReplicaSet this action id created, if any."""
        marked = [
            rs
            for rs in owned_replicasets(deployment, replicasets)
            if template_annotations(rs).get(ACTION_ANNOTATION) == action_id
        ]
        if marked:
            return min(marked, key=lambda rs: revision_of(rs) or 0)
        if template_annotations(deployment).get(ACTION_ANNOTATION) == action_id:
            # Patched, and the controller has not made the ReplicaSet yet.
            return {"metadata": {"name": None}, "spec": {"template": {}}}
        return None

    def _earlier_result(
        self,
        action: ActionSpec,
        expected: Expected,
        digest: str,
        deployment: dict,
        replicasets: list[dict],
    ) -> ExecuteResult:
        """This action id already ran in another process: describe it, change nothing."""
        created = self._created_by(action.id, deployment, replicasets)
        current = template_annotations(deployment).get(ACTION_ANNOTATION)
        if current != action.id:
            outcome = "superseded"
        else:
            outcome = (
                self._rollout_state(deployment, deployment["metadata"]["generation"])
                or "in_progress"
            )
        return ExecuteResult(
            outcome=outcome,
            action_id=action.id,
            action_hash=digest,
            from_revision=expected.from_revision,
            to_revision=expected.to_revision,
            new_revision=revision_of(created),
            new_replicaset=created["metadata"]["name"],
            replayed=True,
        )

    @staticmethod
    def _check_not_stale(expected: Expected, deployment: dict) -> None:
        """The Deployment still runs what the approver saw it running."""
        current = (
            revision_of(deployment),
            images_of(deployment["spec"]["template"]),
        )
        if current != (expected.from_revision, expected.from_images):
            raise Refused(
                "stale_approval",
                f"the Deployment is now at revision {current[0]}, not the approved "
                f"revision {expected.from_revision} with its images: dry run again",
            )

    @staticmethod
    def _check_rollback_target(expected: Expected, plan: Plan) -> None:
        """The previous ReplicaSet is still the one the approver saw."""
        if (plan.to_revision, plan.to_images) != (
            expected.to_revision,
            expected.to_images,
        ):
            raise Refused(
                "rollback_target_changed",
                f"the previous ReplicaSet is revision {plan.to_revision} running "
                f"{plan.to_images}, approved was revision {expected.to_revision} "
                f"running {expected.to_images}: dry run again",
            )

    @staticmethod
    def _rollout_state(deployment: dict, generation: int) -> str | None:
        """succeeded, failed, or None while still rolling out."""
        return rollout_state(deployment, generation)

    def _wait(
        self, action: ActionSpec, generation: int, *,
        restart: tuple[ExpectedConfigMap, str, dict[str, str]] | None = None,
    ) -> str:
        deadline = self._monotonic() + self._timeout
        while True:
            try:
                deployment = self._kube.get_deployment(NAMESPACE, action.target)
            except K8sError as exc:
                logger.warning("waiting for the rollout: %s", exc if restart is None else exc.status)
            else:
                marker = template_annotations(deployment).get(ACTION_ANNOTATION)
                if marker != action.id:
                    return "superseded"
                if restart is not None:
                    expected, restarted_at, images = restart
                    meta = deployment["metadata"]
                    annotations = template_annotations(deployment)
                    if (
                        meta.get("uid") != expected.deployment_uid
                        or meta.get("generation") != generation
                        or annotations.get(COMMIT_ANNOTATION) != restart_commit_note(action.id)
                        or annotations.get(RESTARTED_AT_ANNOTATION) != restarted_at
                        or images_of(deployment["spec"]["template"]) != images
                    ):
                        return "superseded"
                state = self._rollout_state(deployment, generation)
                if (
                    restart is not None
                    and state == "succeeded"
                    and revision_of(deployment) != restart[0].deployment_revision + 1
                ):
                    return "superseded"
                if state:
                    return state
            if self._monotonic() >= deadline:
                return "timeout"
            self._sleep(self._poll)


def observe_action(action: Any) -> Observation:
    """MS's reconcile_action entry point (app.actions.fencing.default_observe_action):
    a read-only look with the executor's own client and audit sink."""
    from executor.__main__ import build_executor  # it imports this module

    return build_executor().observe_action(action)
