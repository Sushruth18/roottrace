"""Phase F tests for crash-safe two-step revert_configmap execution and reconciliation."""

from __future__ import annotations

import copy
import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.actions.service import approve_action, queue_execute_action
from app.db.models import Action, AuditLog, Hypothesis, Job
from app.workers.handlers import (
    Registry,
    execute_action_handler,
    reconcile_action_handler,
)
from app.workers.loop import claim_job, recover_stale_jobs, run_job
from executor.audit import DbAuditSink
from executor.k8s import K8sError
from executor.service import Executor
from executor.settings import VerifySettings
from executor.tests.fakes import SERVICES, Clock, FakeKube
from executor.tests.test_verify import FakeProm
from executor.verify import Verifier
from executor.verify_job import platform_alerts, run_verify_job
from tests.test_configmap_policy_and_approval import (
    _seed_configmap_world,
    enabled_configmap_catalog,  # noqa: F401
)


def _approved_and_queued(
    sessions,
    make_settings,
    *,
    kube: FakeKube | None = None,
    service: str = "order",
    now: datetime | None = None,
):
    ctx = _seed_configmap_world(
        sessions,
        make_settings,
        service=service,
        with_dry_run_done=True,
        kube=kube,
        now=now,
    )
    with sessions.begin() as session:
        approve_action(
            session,
            ctx["action_id"],
            typed_target=service,
            user=ctx["approver"],
            settings=ctx["settings"],
            now=ctx["now"],
        )
    with sessions.begin() as session:
        queue_execute_action(
            session,
            ctx["action_id"],
            user=ctx["approver"],
            settings=ctx["settings"],
            now=ctx["now"],
        )
    return ctx


def _make_registry(sessions, settings, executor: Executor) -> Registry:
    registry = Registry()
    registry.add(
        "execute_action", execute_action_handler(settings, lambda: executor)
    )
    registry.add(
        "reconcile_action",
        reconcile_action_handler(settings, observer_fn=executor.observe_action),
    )
    return registry


def _run_job_kind(sessions, settings, registry: Registry, kind: str) -> None:
    job = claim_job(sessions, f"test:{kind}")
    assert job is not None and job.kind == kind, job
    run_job(sessions, job, settings, registry)


# ------------------------------------------------------------------ Batch F1: Successful Execution


class _OrderRecoveryReader:
    """Read the executed FakeKube resources and model Ready pods from the rollout."""

    def __init__(self, kube: FakeKube):
        self.kube = kube

    def list_raw(self, resource: str, namespace: str):
        assert namespace == "shop"
        deployment = self.kube.deployments["order"]
        if resource == "configmaps":
            return [self.kube.configmaps["order-config"]], None
        if resource == "deployments":
            return [deployment], None
        assert resource == "pods"
        template = deployment["spec"]["template"]
        return [
            {
                "metadata": {"name": f"order-{i}", "labels": template["metadata"]["labels"]},
                "spec": template["spec"],
                "status": {"conditions": [{"type": "Ready", "status": "True"}]},
            }
            for i in range(deployment["status"]["availableReplicas"])
        ], None


def test_f1_valid_two_step_execution_restores_configmap_restarts_deployment_and_verifies(
    sessions, make_settings, enabled_configmap_catalog
):
    kube = FakeKube()
    # FakeKube's shared template defaults to payment, even for order.
    template = kube.deployments["order"]["spec"]["template"]
    template["metadata"]["labels"]["app"] = "order"
    template["spec"]["containers"][0]["name"] = "order"
    kube.configmaps["order-config"]["data"]["EXTRA_KEEP"] = "untouched"
    kube.configmaps["order-config"]["metadata"]["labels"]["custom"] = "keep"
    kube.configmaps["order-config"]["metadata"]["annotations"]["note"] = "keep"

    ctx = _approved_and_queued(sessions, make_settings, kube=kube)
    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    registry = _make_registry(sessions, ctx["settings"], executor)
    _run_job_kind(sessions, ctx["settings"], registry, "execute_action")

    assert len([p for p in kube.configmap_patches if not p[2]]) == 1
    assert len(kube.real_patches) == 1
    assert kube.configmaps["order-config"]["data"]["PAYMENT_TIMEOUT_MS"] == "1500"
    assert kube.configmaps["order-config"]["data"]["LOG_LEVEL"] == "INFO"
    assert kube.configmaps["order-config"]["data"]["EXTRA_KEEP"] == "untouched"
    assert kube.configmaps["order-config"]["metadata"]["labels"]["custom"] == "keep"
    assert kube.configmaps["order-config"]["metadata"]["annotations"]["note"] == "keep"

    dep_ann = kube.deployments["order"]["spec"]["template"]["metadata"]["annotations"]
    assert dep_ann["roottrace.io/action-id"] == str(ctx["action_id"])
    assert "kubectl.kubernetes.io/restartedAt" in dep_ann

    with sessions() as session:
        action = session.get(Action, ctx["action_id"])
        assert action is not None
        assert action.status == "executed"
        assert action.patch_sent_at is not None
        assert action.restart_sent_at is not None
        assert action.patch_sent_at <= action.restart_sent_at
        assert action.result["configmap_restored"] is True
        assert action.result["restart_confirmed"] is True

        verify_jobs = session.scalars(
            select(Job).where(Job.kind == "verify_action").order_by(Job.id)
        ).all()
        assert len(verify_jobs) == 1

        executed_at = action.executed_at
        assert executed_at is not None
        assert action.result["images"] == {"order": "shoplite:order-1.4.0"}

    clock = Clock()
    verifier = Verifier(
        FakeProm(clock),
        _OrderRecoveryReader(kube),
        DbAuditSink(sessions),
        VerifySettings(
            _env_file=None,
            verify_interval_s=30,
            verify_stable_s=60,
            verify_timeout_s=90,
        ),
        other_alerts=platform_alerts(sessions),
        now=lambda: executed_at + timedelta(seconds=clock.t),
    )
    while True:
        with sessions() as session:
            vj = session.scalars(
                select(Job)
                .where(Job.kind == "verify_action", Job.status == "queued")
                .order_by(Job.id)
            ).first()
        if vj is None:
            break
        run_verify_job(sessions, vj.payload, verifier=verifier)
        with sessions.begin() as session:
            row = session.get(Job, vj.id)
            row.status = "done"
        clock.t += 30

    with sessions() as session:
        action = session.get(Action, ctx["action_id"])
        hyp = session.get(Hypothesis, ctx["hypothesis_id"])
        assert action.status == "verified"
        assert action.verified_at is not None
        assert action.verified_at == executed_at + timedelta(seconds=60)
        assert action.verification["outcome"] == "verified"
        assert hyp.status == "confirmed_by_remediation"


# ------------------------------------------------------------------ Batch F2: Refusal and Drift (No False Positives)


def test_f2_drift_or_recreated_or_deployment_changed_before_execution_refuses_zero_writes(
    sessions, make_settings, enabled_configmap_catalog
):
    # 1) ConfigMap RV drifted before execute -> must read cluster and refuse with config_resource_changed
    kube_rv = FakeKube()
    ctx_rv = _approved_and_queued(sessions, make_settings, kube=kube_rv)
    kube_rv.configmaps["order-config"]["metadata"]["resourceVersion"] = "99"
    ex_rv = Executor(
        kube_rv,
        DbAuditSink(sessions),
        SecretStr(ctx_rv["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    _run_job_kind(
        sessions,
        ctx_rv["settings"],
        _make_registry(sessions, ctx_rv["settings"], ex_rv),
        "execute_action",
    )
    assert kube_rv.configmap_reads >= 1
    assert kube_rv.configmap_patches == []
    assert kube_rv.real_patches == []
    with sessions() as session:
        row = session.get(Action, ctx_rv["action_id"])
        assert row.status == "failed"
        assert row.result["code"] == "config_resource_changed"
        assert row.patch_sent_at is None
        assert row.restart_sent_at is None

    # 2) ConfigMap UID recreated before execute -> must refuse with config_resource_recreated
    kube_uid = FakeKube()
    ctx_uid = _approved_and_queued(sessions, make_settings, kube=kube_uid)
    kube_uid.configmaps["order-config"]["metadata"]["uid"] = "cm-recreated"
    ex_uid = Executor(
        kube_uid,
        DbAuditSink(sessions),
        SecretStr(ctx_uid["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    _run_job_kind(
        sessions,
        ctx_uid["settings"],
        _make_registry(sessions, ctx_uid["settings"], ex_uid),
        "execute_action",
    )
    assert kube_uid.configmap_reads >= 1
    assert kube_uid.configmap_patches == []
    with sessions() as session:
        row = session.get(Action, ctx_uid["action_id"])
        assert row.status == "failed"
        assert row.result["code"] == "config_resource_recreated"
        assert row.patch_sent_at is None
        assert row.restart_sent_at is None

    # 3) Deployment paused before execute -> must read Deployment and refuse with paused
    kube_paused = FakeKube()
    ctx_paused = _approved_and_queued(sessions, make_settings, kube=kube_paused)
    kube_paused.deployments["order"]["spec"]["paused"] = True
    ex_paused = Executor(
        kube_paused,
        DbAuditSink(sessions),
        SecretStr(ctx_paused["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    _run_job_kind(
        sessions,
        ctx_paused["settings"],
        _make_registry(sessions, ctx_paused["settings"], ex_paused),
        "execute_action",
    )
    assert kube_paused.reads >= 1
    assert kube_paused.configmap_patches == []
    assert kube_paused.real_patches == []
    with sessions() as session:
        row = session.get(Action, ctx_paused["action_id"])
        assert row.status == "failed"
        assert row.result["code"] == "paused"
        assert row.patch_sent_at is None
        assert row.restart_sent_at is None


# ------------------------------------------------------------------ Batch F3 & F4: Crash Safety, HTTP Errors & Reconciliation


def test_f3_configmap_422_rejected_never_restarts_or_leaves_sent_markers(
    sessions, make_settings, enabled_configmap_catalog
):
    kube = FakeKube()
    attempted_cm_writes = 0

    def reject_cm(namespace, name, operations, *, dry_run):
        nonlocal attempted_cm_writes
        attempted_cm_writes += 1
        raise K8sError("test failed at /metadata/resourceVersion", 422)

    kube.patch_configmap = reject_cm  # type: ignore[method-assign]
    ctx = _approved_and_queued(sessions, make_settings, kube=kube)
    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    _run_job_kind(
        sessions,
        ctx["settings"],
        _make_registry(sessions, ctx["settings"], executor),
        "execute_action",
    )
    assert attempted_cm_writes == 1
    assert kube.configmap_reads >= 1
    assert kube.real_patches == []
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "failed"
        assert row.result["code"] == "config_resource_changed"
        assert row.patch_sent_at is None
        assert row.restart_sent_at is None


def test_f3_http_503_keeps_durable_intent_and_schedules_reconcile(
    sessions, make_settings, enabled_configmap_catalog
):
    # HTTP 503 on ConfigMap PATCH is an uncertain outcome: keep patch_sent_at, schedule reconcile, never restart
    kube_503 = FakeKube()
    attempted = 0

    def error_503(namespace, name, operations, *, dry_run):
        nonlocal attempted
        attempted += 1
        raise K8sError("ServiceUnavailable", 503)

    kube_503.patch_configmap = error_503  # type: ignore[method-assign]
    ctx_503 = _approved_and_queued(sessions, make_settings, kube=kube_503)
    ex_503 = Executor(
        kube_503,
        DbAuditSink(sessions),
        SecretStr(ctx_503["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    reg_503 = _make_registry(sessions, ctx_503["settings"], ex_503)
    _run_job_kind(sessions, ctx_503["settings"], reg_503, "execute_action")
    assert attempted == 1
    assert kube_503.real_patches == []
    with sessions() as session:
        row = session.get(Action, ctx_503["action_id"])
        assert row.status == "executing"
        assert row.patch_sent_at is not None
        assert row.restart_sent_at is None
        assert row.result["outcome"] == "indeterminate"
        assert session.scalars(select(Job).where(Job.kind == "reconcile_action")).all()

    _run_job_kind(sessions, ctx_503["settings"], reg_503, "reconcile_action")
    assert attempted == 1
    assert kube_503.real_patches == []
    with sessions() as session:
        row = session.get(Action, ctx_503["action_id"])
        assert row.status == "failed"
        assert row.result["needs_inspection"] is True


def test_f3_malformed_200_keeps_durable_intent_and_schedules_reconcile(
    sessions, make_settings, enabled_configmap_catalog
):
    # Malformed 200 on ConfigMap PATCH also keeps patch_sent_at and schedules reconcile
    kube_bad = FakeKube()
    attempted = 0

    def malformed_200(namespace, name, operations, *, dry_run):
        nonlocal attempted
        attempted += 1
        return {"metadata": {}}  # missing uid / resourceVersion / data

    kube_bad.patch_configmap = malformed_200  # type: ignore[method-assign]
    ctx_bad = _approved_and_queued(sessions, make_settings, kube=kube_bad)
    ex_bad = Executor(
        kube_bad,
        DbAuditSink(sessions),
        SecretStr(ctx_bad["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    reg_bad = _make_registry(sessions, ctx_bad["settings"], ex_bad)
    _run_job_kind(
        sessions,
        ctx_bad["settings"],
        reg_bad,
        "execute_action",
    )
    assert attempted == 1
    assert kube_bad.real_patches == []
    with sessions() as session:
        row = session.get(Action, ctx_bad["action_id"])
        assert row.status == "executing"
        assert row.patch_sent_at is not None
        assert row.restart_sent_at is None
        assert session.scalars(select(Job).where(Job.kind == "reconcile_action")).all()


def test_f3_crash_immediately_after_configmap_patch_preserves_durable_marker_and_reconciles(
    sessions, make_settings, enabled_configmap_catalog
):
    """Simulate process crash right after Kubernetes accepts ConfigMap PATCH (before post-execute DB save)."""
    kube = FakeKube()
    orig_patch_cm = kube.patch_configmap
    crash_hook_reached = False

    def crash_after_cm_lands(namespace, name, operations, *, dry_run):
        nonlocal crash_hook_reached
        orig_patch_cm(namespace, name, operations, dry_run=dry_run)
        crash_hook_reached = True
        # Durable pre-write fence ALREADY committed patch_sent_at before this crash!
        raise RuntimeError("simulated SIGKILL after ConfigMap PATCH")

    kube.patch_configmap = crash_after_cm_lands  # type: ignore[method-assign]
    ctx = _approved_and_queued(sessions, make_settings, kube=kube)
    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    registry = _make_registry(sessions, ctx["settings"], executor)
    _run_job_kind(sessions, ctx["settings"], registry, "execute_action")
    assert crash_hook_reached is True

    # Even after unhandled crash, patch_sent_at IS durably persisted and restart_sent_at is NULL.
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.patch_sent_at is not None
        assert row.restart_sent_at is None
        assert row.result["outcome"] == "indeterminate"
        exec_job = session.scalars(select(Job).where(Job.kind == "execute_action")).one()
        assert exec_job.status == "failed"
        assert "simulated SIGKILL" in (exec_job.error or "")

    # Reconcile never blindly resends or restarts; flags manual inspection.
    _run_job_kind(sessions, ctx["settings"], registry, "reconcile_action")
    assert kube.real_patches == []
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "failed"
        assert row.result["needs_inspection"] is True
        assert row.restart_sent_at is None


def test_f3_crash_immediately_after_restart_preserves_both_markers_and_reconciles_to_executed(
    sessions, make_settings, enabled_configmap_catalog
):
    """Simulate process crash right after Kubernetes accepts Deployment restart PATCH."""
    kube = FakeKube()
    crash_hook_reached = False

    patch_deployment = kube.patch_deployment

    def crash_after_restart_lands(namespace, name, operations, *, dry_run):
        nonlocal crash_hook_reached
        # Model the controller's new revision as well as the generation and status.
        patch_deployment(namespace, name, operations, dry_run=dry_run)
        crash_hook_reached = True
        raise RuntimeError("simulated SIGKILL after Deployment restart")

    kube.patch_deployment = crash_after_restart_lands  # type: ignore[method-assign]
    ctx = _approved_and_queued(sessions, make_settings, kube=kube)
    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    registry = _make_registry(sessions, ctx["settings"], executor)
    _run_job_kind(sessions, ctx["settings"], registry, "execute_action")
    assert crash_hook_reached is True

    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.patch_sent_at is not None
        assert row.restart_sent_at is not None
        exec_job = session.scalars(select(Job).where(Job.kind == "execute_action")).one()
        assert exec_job.status == "failed"
        assert "simulated SIGKILL" in (exec_job.error or "")

    _run_job_kind(sessions, ctx["settings"], registry, "reconcile_action")
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "executed"
        assert row.result["configmap_restored"] is True
        assert row.result["restart_confirmed"] is True
        assert session.scalars(select(Job).where(Job.kind == "verify_action")).all()


def test_f3_missing_markers_with_changed_external_cluster_state_requires_inspection(
    sessions, make_settings, enabled_configmap_catalog
):
    """If both markers are NULL yet cluster already diverged, reconciliation does NOT assume unattempted."""
    kube = FakeKube()
    ctx = _approved_and_queued(sessions, make_settings, kube=kube)
    # Simulate external/uncertain change while markers are NULL
    kube.configmaps["order-config"]["data"]["PAYMENT_TIMEOUT_MS"] = "1500"
    kube.configmaps["order-config"]["metadata"]["resourceVersion"] = "55"
    with sessions.begin() as session:
        row = session.get(Action, ctx["action_id"])
        row.lease_token = None
        row.result = {"outcome": "indeterminate", "code": "worker_lost_lock"}

    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    registry = _make_registry(sessions, ctx["settings"], executor)
    from app.workers.jobs import enqueue

    with sessions.begin() as session:
        for stale_job in session.scalars(
            select(Job).where(Job.kind == "execute_action")
        ).all():
            stale_job.status = "done"
        enqueue(session, "reconcile_action", {"action_id": str(ctx["action_id"])})

    _run_job_kind(sessions, ctx["settings"], registry, "reconcile_action")
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "failed"
        assert row.result["needs_inspection"] is True


def test_f3_independent_configmap_or_deployment_edit_between_writes_halts_restart(
    sessions, make_settings, enabled_configmap_catalog
):
    # 1) Independent ConfigMap edit after Operation 1 lands
    kube_cm = FakeKube()
    orig_get_cm = kube_cm.get_configmap
    cm_gets = 0

    def mutate_cm_before_restart(namespace, name):
        nonlocal cm_gets
        cm_gets += 1
        res = orig_get_cm(namespace, name)
        if cm_gets >= 2:
            res["metadata"]["resourceVersion"] = "999"
            res["data"]["PAYMENT_TIMEOUT_MS"] = "75"
        return res

    kube_cm.get_configmap = mutate_cm_before_restart  # type: ignore[method-assign]
    ctx_cm = _approved_and_queued(sessions, make_settings, kube=kube_cm)
    ex_cm = Executor(
        kube_cm,
        DbAuditSink(sessions),
        SecretStr(ctx_cm["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    _run_job_kind(
        sessions,
        ctx_cm["settings"],
        _make_registry(sessions, ctx_cm["settings"], ex_cm),
        "execute_action",
    )
    assert len([p for p in kube_cm.configmap_patches if not p[2]]) == 1
    assert kube_cm.real_patches == []
    with sessions() as session:
        row = session.get(Action, ctx_cm["action_id"])
        assert row.status == "failed"
        assert row.patch_sent_at is not None
        assert row.restart_sent_at is None
        assert row.result["configmap_restored"] is True
        assert row.result["restart_confirmed"] is False

    # 2) Independent Deployment edit after Operation 1 lands
    kube_dep = FakeKube()
    orig_get_dep = kube_dep.get_deployment
    dep_gets = 0

    def mutate_dep_before_restart(namespace, name):
        nonlocal dep_gets
        dep_gets += 1
        res = orig_get_dep(namespace, name)
        if dep_gets >= 2:
            res["metadata"]["generation"] = 9
            res["status"]["observedGeneration"] = 9
        return res

    kube_dep.get_deployment = mutate_dep_before_restart  # type: ignore[method-assign]
    ctx_dep = _approved_and_queued(sessions, make_settings, kube=kube_dep)
    ex_dep = Executor(
        kube_dep,
        DbAuditSink(sessions),
        SecretStr(ctx_dep["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    _run_job_kind(
        sessions,
        ctx_dep["settings"],
        _make_registry(sessions, ctx_dep["settings"], ex_dep),
        "execute_action",
    )
    assert len([p for p in kube_dep.configmap_patches if not p[2]]) == 1
    assert kube_dep.real_patches == []
    with sessions() as session:
        row = session.get(Action, ctx_dep["action_id"])
        assert row.status == "failed"
        assert row.patch_sent_at is not None
        assert row.restart_sent_at is None
        assert row.result["configmap_restored"] is True
        assert row.result["restart_confirmed"] is False


def test_f4_lease_loss_before_restart_and_concurrent_workers_and_no_secret_exposure(
    sessions, make_settings, enabled_configmap_catalog
):
    kube = FakeKube()
    ctx = _approved_and_queued(sessions, make_settings, kube=kube)
    orig_get_dep = kube.get_deployment
    dep_gets = 0

    def steal_lease_before_restart(namespace, name):
        nonlocal dep_gets
        dep_gets += 1
        if dep_gets == 2:
            with sessions.begin() as s:
                row = s.get(Action, ctx["action_id"])
                row.lease_token = "other-worker-lease"
        return orig_get_dep(namespace, name)

    kube.get_deployment = steal_lease_before_restart  # type: ignore[method-assign]
    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    _run_job_kind(
        sessions,
        ctx["settings"],
        _make_registry(sessions, ctx["settings"], executor),
        "execute_action",
    )
    assert len([p for p in kube.configmap_patches if not p[2]]) == 1
    assert kube.real_patches == []
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.patch_sent_at is not None
        assert row.restart_sent_at is None
        assert row.lease_token == "other-worker-lease"
        for log in session.scalars(select(AuditLog)).all():
            assert "other-worker-lease" not in str(log.payload)
            assert "approval_token" not in str(log.payload)


def test_f5_crash_before_configmap_patch_reconciles_safely_with_zero_writes(
    sessions, make_settings, enabled_configmap_catalog
):
    kube = FakeKube()
    ctx = _approved_and_queued(sessions, make_settings, kube=kube)
    with sessions.begin() as session:
        for stale_job in session.scalars(
            select(Job).where(Job.kind == "execute_action")
        ).all():
            stale_job.status = "done"
        row = session.get(Action, ctx["action_id"])
        row.lease_token = None
        row.result = {"outcome": "indeterminate", "code": "worker_lost_lock"}

    from app.workers.jobs import enqueue

    with sessions.begin() as session:
        enqueue(session, "reconcile_action", {"action_id": str(ctx["action_id"])})

    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    registry = _make_registry(sessions, ctx["settings"], executor)
    _run_job_kind(sessions, ctx["settings"], registry, "reconcile_action")

    assert kube.configmap_patches == []
    assert kube.real_patches == []
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "failed"
        assert row.result["needs_inspection"] is False
        assert row.patch_sent_at is None
        assert row.restart_sent_at is None

    # Repeated reconcile_action is a no-op once terminal.
    with sessions.begin() as session:
        enqueue(session, "reconcile_action", {"action_id": str(ctx["action_id"])})
    _run_job_kind(sessions, ctx["settings"], registry, "reconcile_action")
    assert kube.configmap_patches == []
    assert kube.real_patches == []


def test_f6_rollout_deadline_exceeded_marks_failed_with_both_markers(
    sessions, make_settings, enabled_configmap_catalog
):
    kube = FakeKube()
    kube.deadline_exceeded = True
    ctx = _approved_and_queued(sessions, make_settings, kube=kube)
    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    _run_job_kind(
        sessions,
        ctx["settings"],
        _make_registry(sessions, ctx["settings"], executor),
        "execute_action",
    )
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "failed"
        assert row.patch_sent_at is not None
        assert row.restart_sent_at is not None
        assert row.result["outcome"] == "failed"


def test_f7_concurrent_workers_only_one_executes_configmap_revert(
    sessions, make_settings, enabled_configmap_catalog
):
    kube = FakeKube()
    ctx = _approved_and_queued(sessions, make_settings, kube=kube)
    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    registry = _make_registry(sessions, ctx["settings"], executor)

    j1 = claim_job(sessions, "worker-1")
    j2 = claim_job(sessions, "worker-2")
    assert j1 is not None and j1.kind == "execute_action"
    assert j2 is None

    run_job(sessions, j1, ctx["settings"], registry)
    assert len([p for p in kube.configmap_patches if not p[2]]) == 1
    assert len(kube.real_patches) == 1
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "executed"


def test_f8_handler_crash_propagates_and_db_finalization_failure_preserves_markers(
    sessions, make_settings, enabled_configmap_catalog
):
    from app.workers.handlers import JobContext, execute_action_handler

    kube = FakeKube()
    orig_patch_cm = kube.patch_configmap

    def fail_after_cm(namespace, name, operations, *, dry_run):
        orig_patch_cm(namespace, name, operations, dry_run=dry_run)
        raise RuntimeError("boom after K8s write")

    kube.patch_configmap = fail_after_cm  # type: ignore[method-assign]
    ctx = _approved_and_queued(sessions, make_settings, kube=kube)
    job = claim_job(sessions, "direct-worker")
    assert job is not None
    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    handler = execute_action_handler(ctx["settings"], lambda: executor)
    with pytest.raises(RuntimeError, match="boom after K8s write"):
        handler(
            JobContext(
                job.id,
                job.kind,
                job.payload,
                job.attempts,
                sessions,
                worker_id=job.worker_id,
                approval_token=job.approval_token,
                lease_token=job.lease_token,
            )
        )
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.patch_sent_at is not None
        assert row.restart_sent_at is None
        assert row.result["outcome"] == "indeterminate"
        assert session.scalars(select(Job).where(Job.kind == "reconcile_action")).all()


def test_f9_ownership_loss_between_intent_and_dispatch_fences_both_operations(
    sessions, make_settings, enabled_configmap_catalog
):
    from app.actions.fencing import (
        Fenced,
        action_configmap_patch_fence,
        action_restart_fence,
    )

    # 1) Ownership loss between TX #1 (intent) and TX #2 (dispatch) for ConfigMap PATCH
    ctx1 = _approved_and_queued(sessions, make_settings)
    job1 = claim_job(sessions, "worker-a")
    assert job1 is not None and job1.lease_token is not None

    with sessions.begin() as s:
        row1 = s.get(Action, ctx1["action_id"])
        row1.lease_token = "stolen-lease-1"

    with pytest.raises(Fenced):
        with action_configmap_patch_fence(sessions, ctx1["action_id"], job1.lease_token):
            raise AssertionError("must not enter ConfigMap PATCH after ownership loss")

    # 2) Ownership loss between TX #1 and TX #2 for Deployment restart
    ctx2 = _approved_and_queued(sessions, make_settings)
    job2 = claim_job(sessions, "worker-b")
    assert job2 is not None and job2.lease_token is not None
    with sessions.begin() as s:
        row2 = s.get(Action, ctx2["action_id"])
        row2.patch_sent_at = ctx2["now"]
        row2.lease_token = "stolen-lease-2"

    with pytest.raises(Fenced):
        with action_restart_fence(sessions, ctx2["action_id"], job2.lease_token):
            raise AssertionError("must not enter Deployment restart after ownership loss")

    # 3) Existing marker prevents another worker from repeating either operation
    with sessions.begin() as s:
        row2 = s.get(Action, ctx2["action_id"])
        row2.lease_token = job2.lease_token
        row2.restart_sent_at = ctx2["now"]

    with pytest.raises(Fenced):
        with action_configmap_patch_fence(sessions, ctx2["action_id"], job2.lease_token):
            raise AssertionError("must not repeat ConfigMap PATCH when patch_sent_at is set")
    with pytest.raises(Fenced):
        with action_restart_fence(sessions, ctx2["action_id"], job2.lease_token):
            raise AssertionError("must not repeat Deployment restart when restart_sent_at is set")


def test_f10_later_independent_rollout_retaining_action_id_is_refused_by_reconcile(
    sessions, make_settings, enabled_configmap_catalog
):
    from app.workers.jobs import enqueue

    kube = FakeKube()
    ctx = _approved_and_queued(sessions, make_settings, kube=kube)
    # Simulate ConfigMap restored and Deployment restarted by an unrelated later rollout
    # that retained roottrace.io/action-id but changed roottrace.io/commit.
    kube.configmaps["order-config"]["data"]["PAYMENT_TIMEOUT_MS"] = "1500"
    kube.configmaps["order-config"]["metadata"]["resourceVersion"] = "43"
    dep = kube.deployments["order"]
    dep["metadata"]["generation"] = 4
    dep["status"]["observedGeneration"] = 4
    dep["spec"]["template"]["metadata"]["annotations"] = {
        "roottrace.io/action-id": str(ctx["action_id"]),
        "roottrace.io/commit": "unrelated manual hotfix",
    }

    with sessions.begin() as session:
        for stale_job in session.scalars(select(Job).where(Job.kind == "execute_action")).all():
            stale_job.status = "done"
        row = session.get(Action, ctx["action_id"])
        row.patch_sent_at = ctx["now"]
        row.restart_sent_at = ctx["now"]
        row.lease_token = None
        row.result = {"outcome": "indeterminate", "code": "fenced_after_patch"}
        enqueue(session, "reconcile_action", {"action_id": str(ctx["action_id"])})

    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    registry = _make_registry(sessions, ctx["settings"], executor)
    _run_job_kind(sessions, ctx["settings"], registry, "reconcile_action")
    assert kube.configmap_patches == []
    assert kube.real_patches == []
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "failed"
        assert row.executed_at is None
        assert row.verified_at is None
        assert row.result["outcome"] == "needs_inspection"
        assert row.result["needs_inspection"] is True
        assert row.result["reconciled"] is True
        assert row.result["code"] == "fenced_after_patch"
        # Truthful partial state: ConfigMap matches expected value on original UID,
        # while Deployment restart is NOT attributable to this action due to unrelated rollout.
        assert row.result["configmap_restored"] is True
        assert row.result["configmap_rv"] == "43"
        assert row.result["restart_confirmed"] is False
        assert row.result["applied"] is False
        assert row.result["current"] is True
        assert row.result["rollout_complete"] is True
        assert session.scalars(select(Job).where(Job.kind == "verify_action")).all() == []

    # Re-running reconcile on the terminal failed action performs no retries or K8s writes.
    with sessions.begin() as session:
        enqueue(session, "reconcile_action", {"action_id": str(ctx["action_id"])})
    _run_job_kind(sessions, ctx["settings"], registry, "reconcile_action")
    assert kube.configmap_patches == []
    assert kube.real_patches == []
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "failed"
        assert row.verified_at is None
        assert session.scalars(select(Job).where(Job.kind == "verify_action")).all() == []


class _NonK8sStatusError(RuntimeError):
    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


@pytest.mark.parametrize("marker_field", ["patch_sent_at", "restart_sent_at"])
@pytest.mark.parametrize(
    ("exc_factory", "should_clear"),
    [
        (lambda: K8sError("unprocessable", 422), True),
        (lambda: K8sError("conflict", 409), True),
        (lambda: _NonK8sStatusError("unrelated app error", 422), False),
        (lambda: _NonK8sStatusError("unrelated conflict error", 409), False),
        (lambda: K8sError("service unavailable", 503), False),
        (lambda: K8sError("request timed out", None), False),
        (lambda: RuntimeError("unexpected crash"), False),
    ],
)
def test_f12_durable_step_fence_clears_only_on_genuine_k8s_4xx_for_both_markers(
    sessions,
    make_settings,
    enabled_configmap_catalog,
    marker_field,
    exc_factory,
    should_clear,
):
    from app.actions.fencing import action_configmap_patch_fence, action_restart_fence

    ctx = _approved_and_queued(sessions, make_settings)
    job = claim_job(sessions, f"fence-{marker_field}")
    assert job is not None and job.lease_token is not None

    if marker_field == "restart_sent_at":
        with sessions.begin() as session:
            row = session.get(Action, ctx["action_id"])
            row.patch_sent_at = ctx["now"]
        fence = action_restart_fence(
            sessions,
            ctx["action_id"],
            job.lease_token,
            job_id=job.id,
            worker_id=job.worker_id,
            attempt=job.attempts,
        )
    else:
        fence = action_configmap_patch_fence(
            sessions,
            ctx["action_id"],
            job.lease_token,
            job_id=job.id,
            worker_id=job.worker_id,
            attempt=job.attempts,
        )

    raised = exc_factory()
    with pytest.raises(type(raised)):
        with fence:
            with sessions() as check_session:
                during = check_session.get(Action, ctx["action_id"])
                assert getattr(during, marker_field) is not None
            raise raised

    with sessions() as fresh:
        after = fresh.get(Action, ctx["action_id"])
        val = getattr(after, marker_field)
        if should_clear:
            assert val is None
        else:
            assert val is not None


def test_f13a_abandoned_execution_before_patch_recovers_safely(
    sessions, make_settings, enabled_configmap_catalog
):
    kube_a = FakeKube()
    ctx_a = _approved_and_queued(sessions, make_settings, kube=kube_a)
    job_a = claim_job(sessions, "dead-worker-a")
    assert job_a is not None
    with sessions.begin() as s:
        row_j = s.get(Job, job_a.id)
        row_j.locked_at = ctx_a["now"] - timedelta(minutes=20)
        row_j.max_attempts = 3  # even if misconfigured > 1, stale execute_action never retries

    assert recover_stale_jobs(sessions, lock_timeout_s=300) == 1
    assert recover_stale_jobs(sessions, lock_timeout_s=300) == 0  # idempotent
    with sessions() as s:
        act = s.get(Action, ctx_a["action_id"])
        assert act.status == "failed"
        assert act.approval_token is None
        assert act.lease_token is None
        assert act.result["code"] == "worker_lost_lock"
        j = s.get(Job, job_a.id)
        assert j.status == "failed"
        rec_jobs = list(
            s.scalars(select(Job).where(Job.dedupe_key == f"reconcile:{ctx_a['action_id']}"))
        )
        assert len(rec_jobs) == 1

    ex_a = Executor(
        kube_a,
        DbAuditSink(sessions),
        SecretStr(ctx_a["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    _run_job_kind(
        sessions,
        ctx_a["settings"],
        _make_registry(sessions, ctx_a["settings"], ex_a),
        "reconcile_action",
    )
    assert kube_a.configmap_patches == []
    assert kube_a.real_patches == []
    with sessions() as s:
        assert s.get(Action, ctx_a["action_id"]).result["needs_inspection"] is False


def test_f13b_abandoned_execution_after_configmap_restoration_never_restarts(
    sessions, make_settings, enabled_configmap_catalog
):
    kube_b = FakeKube()
    ctx_b = _approved_and_queued(sessions, make_settings, kube=kube_b)
    job_b = claim_job(sessions, "dead-worker-b")
    assert job_b is not None
    kube_b.configmaps["order-config"]["data"]["PAYMENT_TIMEOUT_MS"] = "1500"
    kube_b.configmaps["order-config"]["metadata"]["resourceVersion"] = "43"
    with sessions.begin() as s:
        act = s.get(Action, ctx_b["action_id"])
        act.patch_sent_at = ctx_b["now"]
        row_j = s.get(Job, job_b.id)
        row_j.locked_at = ctx_b["now"] - timedelta(minutes=20)
    assert recover_stale_jobs(sessions, lock_timeout_s=300) == 1
    ex_b = Executor(
        kube_b,
        DbAuditSink(sessions),
        SecretStr(ctx_b["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    _run_job_kind(
        sessions,
        ctx_b["settings"],
        _make_registry(sessions, ctx_b["settings"], ex_b),
        "reconcile_action",
    )
    assert kube_b.real_patches == []
    with sessions() as s:
        act = s.get(Action, ctx_b["action_id"])
        assert act.status == "failed"
        assert act.result["needs_inspection"] is True
        assert act.result["configmap_restored"] is True
        assert act.result["restart_confirmed"] is False


def test_f13c_abandoned_execution_after_restart_reconciles_to_executed(
    sessions, make_settings, enabled_configmap_catalog
):
    from executor.configmap import restart_commit_note

    kube_c = FakeKube()
    ctx_c = _approved_and_queued(sessions, make_settings, kube=kube_c)
    job_c = claim_job(sessions, "dead-worker-c")
    assert job_c is not None
    kube_c.configmaps["order-config"]["data"]["PAYMENT_TIMEOUT_MS"] = "1500"
    kube_c.configmaps["order-config"]["metadata"]["resourceVersion"] = "43"
    restarted_at_iso = (ctx_c["now"] + timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    dep_c = kube_c.deployments["order"]
    dep_c["metadata"]["generation"] = 3
    dep_c["metadata"]["annotations"]["deployment.kubernetes.io/revision"] = "3"
    dep_c["status"]["observedGeneration"] = 3
    dep_c["spec"]["template"]["metadata"]["annotations"] = {
        "roottrace.io/action-id": str(ctx_c["action_id"]),
        "roottrace.io/commit": restart_commit_note(str(ctx_c["action_id"])),
        "kubectl.kubernetes.io/restartedAt": restarted_at_iso,
    }
    with sessions.begin() as s:
        act = s.get(Action, ctx_c["action_id"])
        act.patch_sent_at = ctx_c["now"]
        act.restart_sent_at = ctx_c["now"]
        row_j = s.get(Job, job_c.id)
        row_j.locked_at = ctx_c["now"] - timedelta(minutes=20)
    assert recover_stale_jobs(sessions, lock_timeout_s=300) == 1
    ex_c = Executor(
        kube_c,
        DbAuditSink(sessions),
        SecretStr(ctx_c["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    _run_job_kind(
        sessions,
        ctx_c["settings"],
        _make_registry(sessions, ctx_c["settings"], ex_c),
        "reconcile_action",
    )
    with sessions() as s:
        act = s.get(Action, ctx_c["action_id"])
        assert act.status == "executed"
        assert act.result["restart_confirmed"] is True
        assert list(
            s.scalars(
                select(Job).where(
                    Job.kind == "verify_action",
                    Job.dedupe_key == f"verify:{ctx_c['action_id']}:0",
                )
            )
        )


def test_f13d_stale_worker_lost_job_ownership_fenced_at_dispatch(
    sessions, make_settings, enabled_configmap_catalog
):
    from app.actions.fencing import (
        Fenced,
        action_configmap_patch_fence,
        action_restart_fence,
    )

    ctx_d = _approved_and_queued(sessions, make_settings)
    job_d = claim_job(sessions, "stale-worker-d")
    assert job_d is not None and job_d.lease_token is not None
    with sessions.begin() as s:
        row_jd = s.get(Job, job_d.id)
        row_jd.locked_by = "replacement-worker"
    with pytest.raises(Fenced, match="lost ownership of execute_action job"):
        with action_configmap_patch_fence(
            sessions,
            ctx_d["action_id"],
            job_d.lease_token,
            job_id=job_d.id,
            worker_id=job_d.worker_id,
            attempt=job_d.attempts,
        ):
            raise AssertionError("must not dispatch PATCH without Job lock")
    with sessions.begin() as s:
        s.get(Action, ctx_d["action_id"]).patch_sent_at = ctx_d["now"]
    with pytest.raises(Fenced, match="lost ownership of execute_action job"):
        with action_restart_fence(
            sessions,
            ctx_d["action_id"],
            job_d.lease_token,
            job_id=job_d.id,
            worker_id=job_d.worker_id,
            attempt=job_d.attempts,
        ):
            raise AssertionError("must not dispatch restart without Job lock")


def test_f14_subsequent_rollout_retaining_all_three_annotations_fails_reconcile(
    sessions, make_settings, enabled_configmap_catalog
):
    from app.workers.jobs import enqueue
    from executor.configmap import restart_commit_note

    kube = FakeKube()
    ctx = _approved_and_queued(sessions, make_settings, kube=kube)
    kube.configmaps["order-config"]["data"]["PAYMENT_TIMEOUT_MS"] = "1500"
    kube.configmaps["order-config"]["metadata"]["resourceVersion"] = "43"
    # Subsequent unrelated rollout retains ALL THREE annotations including identical restartedAt,
    # while advancing generation=4, revision=4, and container image=1.9.0.
    restarted_at_iso = (ctx["now"] + timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    dep = kube.deployments["order"]
    dep["metadata"]["generation"] = 4
    dep["metadata"]["annotations"]["deployment.kubernetes.io/revision"] = "4"
    dep["status"]["observedGeneration"] = 4
    dep["spec"]["template"]["spec"]["containers"][0]["image"] = "shoplite:order-1.9.0"
    dep["spec"]["template"]["metadata"]["annotations"] = {
        "roottrace.io/action-id": str(ctx["action_id"]),
        "roottrace.io/commit": restart_commit_note(str(ctx["action_id"])),
        "kubectl.kubernetes.io/restartedAt": restarted_at_iso,
    }

    with sessions.begin() as session:
        for stale_job in session.scalars(select(Job).where(Job.kind == "execute_action")).all():
            stale_job.status = "done"
        row = session.get(Action, ctx["action_id"])
        row.patch_sent_at = ctx["now"]
        row.restart_sent_at = ctx["now"]
        row.lease_token = None
        row.result = {
            "outcome": "indeterminate",
            "code": "fenced_after_patch",
            "restarted_at": restarted_at_iso,
            "images": {"order": "shoplite:order-1.4.0"},
        }
        enqueue(session, "reconcile_action", {"action_id": str(ctx["action_id"])})

    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    _run_job_kind(
        sessions,
        ctx["settings"],
        _make_registry(sessions, ctx["settings"], executor),
        "reconcile_action",
    )
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "failed"
        assert row.result["needs_inspection"] is True
        assert row.result["restart_confirmed"] is False
        assert session.scalars(select(Job).where(Job.kind == "verify_action")).all() == []


def test_f11_uncertain_patch_with_unchanged_configmap_requires_inspection(
    sessions, make_settings, enabled_configmap_catalog
):
    from app.workers.jobs import enqueue

    kube = FakeKube()
    ctx = _approved_and_queued(sessions, make_settings, kube=kube)
    with sessions.begin() as session:
        for stale_job in session.scalars(select(Job).where(Job.kind == "execute_action")).all():
            stale_job.status = "done"
        row = session.get(Action, ctx["action_id"])
        row.patch_sent_at = ctx["now"]
        row.restart_sent_at = None
        row.lease_token = None
        row.result = {"outcome": "indeterminate", "code": "kubernetes_uncertain_5xx"}
        enqueue(session, "reconcile_action", {"action_id": str(ctx["action_id"])})

    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(ctx["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    _run_job_kind(
        sessions,
        ctx["settings"],
        _make_registry(sessions, ctx["settings"], executor),
        "reconcile_action",
    )
    with sessions() as session:
        row = session.get(Action, ctx["action_id"])
        assert row.status == "failed"
        assert row.result["needs_inspection"] is True
        assert row.result["configmap_restored"] is False


def test_f15_valid_approval_token_is_claimed_and_executed(
    sessions, make_settings, enabled_configmap_catalog
):
    ctx_fresh = _approved_and_queued(sessions, make_settings)
    claimed_fresh = claim_job(sessions, "worker-fresh")
    assert claimed_fresh is not None and claimed_fresh.kind == "execute_action"
    assert claimed_fresh.approval_token is not None
    assert claimed_fresh.lease_token is not None

    executor_fresh = Executor(
        ctx_fresh["kube"],
        DbAuditSink(sessions),
        SecretStr(ctx_fresh["settings"].approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )
    run_job(
        sessions,
        claimed_fresh,
        ctx_fresh["settings"],
        _make_registry(sessions, ctx_fresh["settings"], executor_fresh),
    )
    with sessions() as session:
        fresh_action = session.get(Action, ctx_fresh["action_id"])
        assert fresh_action is not None
        assert fresh_action.status == "executed"
        assert fresh_action.approval_token is None
        assert fresh_action.approval_token_expires_at is None
        assert fresh_action.patch_sent_at is not None
        assert fresh_action.restart_sent_at is not None


def test_f15_expired_approval_token_is_refused_at_claim_without_retry(
    sessions, make_settings, enabled_configmap_catalog
):
    ctx_exp = _seed_configmap_world(sessions, make_settings, with_dry_run_done=True)
    past = ctx_exp["now"] - timedelta(minutes=20)
    with sessions.begin() as session:
        approve_action(
            session,
            ctx_exp["action_id"],
            typed_target="order",
            user=ctx_exp["approver"],
            settings=ctx_exp["settings"],
            now=past,
        )
    with sessions.begin() as session:
        queue_execute_action(
            session,
            ctx_exp["action_id"],
            user=ctx_exp["approver"],
            settings=ctx_exp["settings"],
            now=past,
        )

    assert claim_job(sessions, "worker-expired") is None
    with sessions() as session:
        exp_action = session.get(Action, ctx_exp["action_id"])
        assert exp_action is not None
        assert exp_action.status == "failed"
        assert exp_action.approval_token is None
        assert exp_action.approval_token_expires_at is None
        assert exp_action.lease_token is None
        assert exp_action.patch_sent_at is None
        assert exp_action.restart_sent_at is None
        assert exp_action.result["outcome"] == "refused"
        assert exp_action.result["code"] == "token_expired"
        assert "expired" in exp_action.result["reason"].lower()

        exp_job = session.scalars(
            select(Job).where(
                Job.kind == "execute_action",
                Job.dedupe_key == f"execute:{ctx_exp['action_id']}",
            )
        ).one()
        assert exp_job.status == "failed"
        assert exp_job.attempts == 1
        assert exp_job.max_attempts == 1
        assert "expired" in (exp_job.error or "").lower()

    assert claim_job(sessions, "worker-no-retry") is None
    assert recover_stale_jobs(sessions, lock_timeout_s=0) == 0
    assert ctx_exp["kube"].configmap_patches == []
    assert ctx_exp["kube"].real_patches == []


def test_f15_approval_token_validation_is_date_independent(
    sessions, make_settings, enabled_configmap_catalog
):
    sim_date = datetime(2031, 6, 15, 8, 30, 0, tzinfo=UTC)
    ctx_sim = _seed_configmap_world(
        sessions, make_settings, with_dry_run_done=True, now=sim_date
    )
    with sessions.begin() as session:
        approved_sim, _ = approve_action(
            session,
            ctx_sim["action_id"],
            typed_target="order",
            user=ctx_sim["approver"],
            settings=ctx_sim["settings"],
            now=sim_date,
        )
        sim_token = approved_sim.approval_token
        sim_payload = {
            "id": str(approved_sim.id),
            "incident_id": approved_sim.incident_id,
            "action_id": approved_sim.action_id,
            "target": approved_sim.target,
            "params": dict(approved_sim.params),
            "dry_run_diff": copy.deepcopy(approved_sim.dry_run_diff),
            "status": approved_sim.status,
        }

    sim_key = SecretStr(ctx_sim["settings"].approval_hmac_key.get_secret_value())
    ex_sim_expired = Executor(
        ctx_sim["kube"],
        DbAuditSink(sessions),
        sim_key,
        services=SERVICES,
        now=lambda: sim_date + timedelta(seconds=601),
    )
    res_sim_expired = ex_sim_expired.execute(sim_payload, sim_token)
    assert res_sim_expired.outcome == "refused"
    assert res_sim_expired.code == "token_expired"
    assert ctx_sim["kube"].configmap_patches == []
    assert ctx_sim["kube"].real_patches == []

    ex_sim_valid = Executor(
        ctx_sim["kube"],
        DbAuditSink(sessions),
        sim_key,
        services=SERVICES,
        now=lambda: sim_date + timedelta(seconds=60),
    )
    res_sim_valid = ex_sim_valid.execute(sim_payload, sim_token)
    assert res_sim_valid.outcome == "succeeded"
    assert res_sim_valid.configmap_restored is True
    assert res_sim_valid.restart_confirmed is True
