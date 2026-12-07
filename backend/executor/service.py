"""dry_run and execute. Every path through either one writes exactly one audit record.

Refusals are returned, not raised. The only request that changes the cluster is the
last one in `_apply`, after the type, target, token, audit and staleness checks.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from executor.approval import action_hash, load_key, verify_token
from executor.audit import AuditRecord, AuditSink
from executor.k8s import K8sError, KubeApi
from executor.models import (
    ACTION_TYPE,
    KIND,
    NAMESPACE,
    ActionSpec,
    DryRunResult,
    ExecuteResult,
    Expected,
    Refused,
)
from executor.rollback import (
    ACTION_ANNOTATION,
    build_patch,
    diff_templates,
    images_of,
    owned_replicasets,
    plan_rollback,
    revision_of,
    shop_services,
    template_annotations,
)

logger = logging.getLogger("executor")

ROLLOUT_TIMEOUT_S = 180.0
POLL_S = 2.0
_PATCH_ATTEMPTS = 3


@dataclass
class _Call:
    """What the audit record needs, filled in as it becomes known."""

    action_id: str = "unknown"
    type: str = "unknown"
    target: str = "unknown"
    action_hash: str | None = None
    approver: str | None = None


def _text(raw: Any, key: str, limit: int = 64) -> str:
    value = raw.get(key) if isinstance(raw, Mapping) else None
    return value[:limit] if isinstance(value, str) and value else "unknown"


class Executor:
    def __init__(
        self,
        kube: KubeApi,
        audit: AuditSink,
        key: Any = None,  # pydantic SecretStr; only execute needs it
        *,
        services: frozenset[str] | None = None,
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
        self._timeout = rollout_timeout_s
        self._poll = poll_s
        self._now = now
        self._monotonic = monotonic
        self._sleep = sleep
        # First results by action id. Across processes the cluster remembers instead:
        # the action id is on the ReplicaSet the rollback created.
        self._done: dict[str, ExecuteResult] = {}

    # -------------------------------------------------------- checks

    def _parse(self, raw: Mapping[str, Any] | ActionSpec, call: _Call) -> ActionSpec:
        if isinstance(raw, ActionSpec):
            raw = raw.model_dump()
        call.action_id = _text(raw, "action_id")
        call.type = _text(raw, "type")
        call.target = "/".join(_text(raw, k) for k in ("namespace", "kind", "name"))
        kind_of_action = raw.get("type") if isinstance(raw, Mapping) else None
        # Asked before validation: a delete or scale proposal of any shape says so.
        if isinstance(kind_of_action, str) and kind_of_action != ACTION_TYPE:
            raise Refused("type_not_allowed", "type not allowed")
        try:
            return ActionSpec.model_validate(raw)
        except ValidationError as exc:
            fields = sorted({".".join(map(str, e["loc"])) for e in exc.errors()})
            raise Refused(
                "malformed_action", f"malformed action: {', '.join(fields)[:200]}"
            ) from None

    def _check_target(self, action: ActionSpec) -> None:
        if action.namespace != NAMESPACE:
            raise Refused(
                "namespace_not_allowed", f"only namespace {NAMESPACE} is allowed"
            )
        if action.kind != KIND:
            raise Refused("kind_not_allowed", f"only a {KIND} can be rolled back")
        if action.name not in self._services:
            raise Refused(
                "deployment_not_allowed", "the Deployment is not a ShopLite service"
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

    def dry_run(self, raw: Mapping[str, Any] | ActionSpec) -> DryRunResult:
        """What executing would change, from a server-side dry run."""
        call = _Call()
        result: DryRunResult | None = None
        outcome = "error"
        try:
            try:
                result = self._dry_run(raw, call)
                outcome = "ok"
            except Refused as exc:
                result = DryRunResult(False, call.action_id, exc.code, exc.reason)
                outcome = "refused"
            except K8sError as exc:
                result = DryRunResult(
                    False, call.action_id, "kubernetes_error", str(exc)
                )
                outcome = "refused"
        finally:
            self._record("dry_run", call, result, outcome)
        return result

    def _dry_run(self, raw: Any, call: _Call) -> DryRunResult:
        action = self._parse(raw, call)
        self._check_target(action)
        deployment, replicasets = self._read(action.name)
        plan = plan_rollback(deployment, replicasets)
        patch = build_patch(deployment, plan, action.action_id)
        after = self._kube.patch_deployment(NAMESPACE, action.name, patch, dry_run=True)
        replicas = after["spec"].get("replicas", 1)
        if replicas < 1:
            raise Refused("scale_to_zero", "the patch would leave 0 replicas")
        approved = action.model_copy(
            update={
                "expected": Expected(
                    from_revision=plan.from_revision,
                    from_images=plan.from_images,
                    to_revision=plan.to_revision,
                    to_images=plan.to_images,
                )
            }
        )
        call.action_hash = action_hash(approved)
        return DryRunResult(
            ok=True,
            action_id=action.action_id,
            action=approved.model_dump(),
            action_hash=call.action_hash,
            from_revision=plan.from_revision,
            to_revision=plan.to_revision,
            revision_history_limit=deployment["spec"].get("revisionHistoryLimit"),
            **diff_templates(
                deployment["spec"]["template"],
                after["spec"]["template"],
                (plan.replicas, replicas),
            ),
        )

    # -------------------------------------------------------- execute

    def execute(
        self, raw: Mapping[str, Any] | ActionSpec, token: str | None
    ) -> ExecuteResult:
        """Roll back, once, if the token approves exactly this action."""
        call = _Call()
        result: ExecuteResult | None = None
        outcome = "error"
        try:
            try:
                result = self._execute(raw, token, call)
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
                    str(exc),
                    action_hash=call.action_hash,
                )
                outcome = "refused"
        finally:
            self._record("execute", call, result, outcome)
        return result

    def _execute(self, raw: Any, token: str | None, call: _Call) -> ExecuteResult:
        action = self._parse(raw, call)
        if action.expected is not None:
            call.action_hash = action_hash(action)
        self._check_target(action)
        digest = call.action_hash = action_hash(action)
        approval = verify_token(token, load_key(self._key), digest, self._now())
        call.approver = approval.approver

        first = self._done.get(action.action_id)
        if first is not None:
            if first.action_hash != digest:
                raise Refused(
                    "action_id_reused", "this action id ran a different action"
                )
            return replace(first, replayed=True)
        return self._apply(action, digest)

    def _apply(self, action: ActionSpec, digest: str) -> ExecuteResult:
        started = self._monotonic()
        for attempt in range(1, _PATCH_ATTEMPTS + 1):
            deployment, replicasets = self._read(action.name)
            if self._created_by(action.action_id, deployment, replicasets):
                return self._earlier_result(action, digest, deployment, replicasets)
            if not self._audit.ready():
                raise Refused(
                    "audit_unavailable", "the audit log cannot be written: not acting"
                )
            plan = self._check_not_stale(action.expected, deployment, replicasets)
            patch = build_patch(deployment, plan, action.action_id)
            try:
                patched = self._kube.patch_deployment(
                    NAMESPACE, action.name, patch, dry_run=False
                )
                break
            except K8sError as exc:
                if exc.status is None:
                    # No answer: the patch may or may not have landed. Look.
                    try:
                        patched = self._kube.get_deployment(NAMESPACE, action.name)
                    except K8sError:
                        return ExecuteResult(
                            "failed",
                            action.action_id,
                            "outcome_unknown",
                            "the patch was sent but no answer came: check the "
                            "Deployment before doing anything else",
                            action_hash=digest,
                        )
                    marker = template_annotations(patched).get(ACTION_ANNOTATION)
                    if marker == action.action_id:
                        break
                    raise
                # 409/422: changed since it was read. Read and check again.
                if exc.status not in (409, 422) or attempt == _PATCH_ATTEMPTS:
                    raise

        # From here on the cluster has changed: report it, never "refused".
        result = ExecuteResult(
            outcome=self._wait(action, patched["metadata"]["generation"]),
            action_id=action.action_id,
            action_hash=digest,
            from_revision=plan.from_revision,
            to_revision=plan.to_revision,
        )
        result.duration_s = round(self._monotonic() - started, 1)
        try:
            created = self._created_by(action.action_id, *self._read(action.name))
        except K8sError as exc:
            logger.warning("cannot read the new ReplicaSet: %s", exc)
            created = None
        if created is not None:
            result.new_replicaset = created["metadata"]["name"]
            result.new_revision = revision_of(created)
        self._done[action.action_id] = result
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
        digest: str,
        deployment: dict,
        replicasets: list[dict],
    ) -> ExecuteResult:
        """This action id already ran in another process: describe it, change nothing."""
        created = self._created_by(action.action_id, deployment, replicasets)
        current = template_annotations(deployment).get(ACTION_ANNOTATION)
        if current != action.action_id:
            outcome = "superseded"
        else:
            outcome = (
                self._rollout_state(deployment, deployment["metadata"]["generation"])
                or "in_progress"
            )
        return ExecuteResult(
            outcome=outcome,
            action_id=action.action_id,
            action_hash=digest,
            from_revision=action.expected.from_revision,
            to_revision=action.expected.to_revision,
            new_revision=revision_of(created),
            new_replicaset=created["metadata"]["name"],
            replayed=True,
        )

    @staticmethod
    def _check_not_stale(expected: Expected, deployment: dict, replicasets: list[dict]):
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
        plan = plan_rollback(deployment, replicasets)
        if (plan.to_revision, plan.to_images) != (
            expected.to_revision,
            expected.to_images,
        ):
            raise Refused(
                "stale_approval",
                "the previous revision is no longer the approved one: dry run again",
            )
        return plan

    @staticmethod
    def _rollout_state(deployment: dict, generation: int) -> str | None:
        """succeeded, failed, or None while still rolling out."""
        status = deployment.get("status") or {}
        if status.get("observedGeneration", 0) < generation:
            return None
        for condition in status.get("conditions") or []:
            if (
                condition.get("type") == "Progressing"
                and condition.get("reason") == "ProgressDeadlineExceeded"
            ):
                return "failed"
        wanted = deployment["spec"].get("replicas", 1)
        counts = ("replicas", "updatedReplicas", "availableReplicas")
        if all(status.get(k, 0) == wanted for k in counts):
            return "succeeded"
        return None

    def _wait(self, action: ActionSpec, generation: int) -> str:
        deadline = self._monotonic() + self._timeout
        while True:
            try:
                deployment = self._kube.get_deployment(NAMESPACE, action.name)
            except K8sError as exc:
                logger.warning("waiting for the rollout: %s", exc)
            else:
                marker = template_annotations(deployment).get(ACTION_ANNOTATION)
                if marker != action.action_id:
                    return "superseded"
                state = self._rollout_state(deployment, generation)
                if state:
                    return state
            if self._monotonic() >= deadline:
                return "timeout"
            self._sleep(self._poll)
