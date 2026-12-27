"""HTTP, real worker persistence, transactional notifications and audit for ConfigMap actions."""

import copy
import json
from datetime import timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.api.deps import get_current_user
from app.core import events
from app.db.models import Action, Incident, Job
from app.main import create_app
from app.workers.handlers import dry_run_action_handler
from executor.audit import DbAuditSink
from executor.k8s import K8sError
from executor.service import Executor
from executor.settings import VerifySettings
from executor.tests.fakes import SERVICES, Clock
from executor.tests.test_verify import FakeProm
from executor.verify import Verifier
from executor.verify_job import platform_alerts, run_verify_job
from tests.test_configmap_execution_and_reconciliation import (
    _make_registry,
    _OrderRecoveryReader,
    _run_job_kind,
)
from tests.test_configmap_policy_and_approval import _seed_configmap_world


@pytest.fixture
def world(sessions, make_settings):
    ctx = _seed_configmap_world(sessions, make_settings)
    kube = ctx["kube"]
    template = kube.deployments["order"]["spec"]["template"]
    template["metadata"]["labels"]["app"] = "order"
    template["spec"]["containers"][0]["name"] = "order"
    settings = ctx["settings"]
    executor = Executor(
        kube, DbAuditSink(sessions), settings.approval_hmac_key, services=SERVICES
    )
    registry = _make_registry(sessions, settings, executor)
    registry.add("dry_run_action", dry_run_action_handler(settings, lambda: executor))
    app = create_app(settings)
    ctx["role"] = "approver"
    app.dependency_overrides[get_current_user] = lambda: ctx[ctx["role"]]
    with TestClient(app) as client:
        ctx["client"] = client
        ctx["url"] = f"/api/actions/{ctx['action_id']}"
        ctx["run"] = lambda kind: _run_job_kind(sessions, settings, registry, kind)
        yield ctx


def _read(w):
    client = w["client"]
    detail = client.get(w["url"])
    assert detail.status_code == 200
    assert client.get(f"/api/incidents/{w['incident_id']}/actions").json() == [
        detail.json()
    ]
    return detail.json()


def _audit(w):
    client = w["client"]
    rows = client.get("/api/audit").json()
    assert client.get("/api/audit/verify").json() == {
        "valid": True,
        "checked_entries": len(rows),
        "broken_at_id": None,
    }
    assert "PRIVATE_SENTINEL" not in json.dumps(rows)
    return [r for r in reversed(rows) if r["entity_id"] == str(w["action_id"])]


def _preview(w):
    w["role"] = "responder"
    assert w["client"].post(w["url"] + "/dry-run", json={}).status_code == 202
    w["run"]("dry_run_action")
    w["role"] = "approver"
    assert _read(w)["status"] == "dry_run_done"


def _queue(w):
    _preview(w)
    client, url = w["client"], w["url"]
    approval = client.post(url + "/approve", json={"typed_target": "order"})
    assert approval.status_code == 200, approval.text
    assert approval.json()["action"] == _read(w)
    queued = client.post(url + "/execute", json={})
    assert queued.status_code == 202, queued.text
    assert queued.json()["action"] == _read(w)
    assert client.post(url + "/execute").status_code == 409


def _verify(w, sessions, *, drift=False):
    clock = Clock()
    with sessions() as session:
        start = session.get(Action, w["action_id"]).executed_at
    verifier = Verifier(
        FakeProm(clock),
        _OrderRecoveryReader(w["kube"]),
        DbAuditSink(sessions),
        VerifySettings(
            _env_file=None,
            verify_interval_s=30,
            verify_stable_s=60,
            verify_timeout_s=90,
        ),
        other_alerts=platform_alerts(sessions),
        now=lambda: start + timedelta(seconds=clock.t),
    )
    if drift:
        w["kube"].deployments["order"]["metadata"]["generation"] += 1
    for _ in range(4 if drift else 3):
        with sessions.begin() as session:
            job = session.scalars(
                select(Job).where(Job.kind == "verify_action", Job.status == "queued")
            ).one()
            job.status = "done"
        run_verify_job(sessions, job.payload, verifier=verifier)
        run_verify_job(sessions, job.payload, verifier=verifier)  # duplicate delivery
        clock.t += 30


def test_public_plan_and_role_boundaries(world):
    w = world
    client, url = w["client"], w["url"]
    proposed = _read(w)
    assert proposed["configmap"] == "order-config" and proposed["namespace"] == "shop"
    assert proposed["target"] == "order" and proposed["still_allowed"]
    w["role"] = "viewer"
    assert client.post(url + "/dry-run").status_code == 403
    w["role"] = "responder"
    assert (
        client.post(url + "/dry-run", json={"params": {"key": "X"}}).status_code == 422
    )
    _preview(w)
    diff = _read(w)["dry_run_diff"]
    assert diff["restart_required"] and diff["dry_run_server_side"] == "passed"
    assert diff["key_changes"] == [
        {"key": "PAYMENT_TIMEOUT_MS", "current_value": "40", "restored_value": "1500"}
    ]
    assert "expected" not in diff
    assert (
        client.post(
            url + "/approve", json={"typed_target": "order", "params": {"value": 7}}
        ).status_code
        == 422
    )
    for wrong in ("order-config", "payment", " order "):
        assert (
            client.post(url + "/approve", json={"typed_target": wrong}).status_code
            == 422
        )
    assert (
        client.post(url + "/approve", json={"typed_target": "order"}).status_code == 200
    )
    assert client.post(url + "/execute", json={"to_value": "7"}).status_code == 422
    w["role"] = "responder"
    assert client.post(url + "/execute").status_code == 403
    assert (
        client.post(url + "/cancel", json={"reason": "handled manually"}).status_code
        == 200
    )
    rows = _audit(w)
    assert [r["event"] for r in rows].count("action.approval_rejected") == 3
    assert rows[-1]["event"] == "action.cancelled"


@pytest.mark.parametrize(
    "bad", ["malformed", "no_hash", "changed", "display", "no_success"]
)
def test_invalid_plan_is_never_presented_or_approved(world, sessions, bad):
    w = world
    _preview(w)
    with sessions.begin() as s:
        row = s.get(Action, w["action_id"])
        diff = copy.deepcopy(row.dry_run_diff)
        if bad == "malformed":
            diff["expected"] = ["PRIVATE_SENTINEL"]
        elif bad == "no_hash":
            row.action_hash = None
        elif bad == "changed":
            diff["expected"]["changes"][0]["to_value"] = "PRIVATE_SENTINEL"
        elif bad == "display":
            diff["key_changes"][0]["restored_value"] = "PRIVATE_SENTINEL"
        else:
            del diff["dry_run_server_side"]
        row.dry_run_diff = diff
    body = _read(w)
    assert not body["still_allowed"] and body["not_allowed_reason"]
    assert "PRIVATE_SENTINEL" not in json.dumps(body)
    res = w["client"].post(w["url"] + "/approve", json={"typed_target": "order"})
    assert res.status_code == 409 and "PRIVATE_SENTINEL" not in res.text
    assert _audit(w)[-1]["event"] == "action.approval_rejected"


@pytest.mark.parametrize("stale", [True, False])
def test_stale_and_policy_refusals_are_audited(world, sessions, stale):
    w = world
    with sessions.begin() as s:
        if stale:
            s.get(Incident, w["incident_id"]).status = "resolved"
        else:
            s.get(Action, w["action_id"]).params = {"value": "PRIVATE_SENTINEL"}
    res = w["client"].post(w["url"] + "/dry-run")
    assert res.status_code == 409
    assert "PRIVATE_SENTINEL" not in res.text + json.dumps(_read(w))
    assert _read(w)["status"] == ("blocked" if stale else "proposed")
    assert _audit(w)[-1]["event"] == "action.blocked"


@pytest.mark.parametrize("drift", [False, True])
def test_complete_api_audit_and_notifications(world, sessions, database_url, drift):
    w = world
    dsn = (
        make_url(database_url)
        .set(drivername="postgresql")
        .render_as_string(hide_password=False)
    )
    with psycopg.connect(dsn, autocommit=True) as listener:
        listener.execute(f"LISTEN {events.CHANNEL}")
        _queue(w)
        w["run"]("execute_action")
        assert _read(w)["status"] == "executed"
        _verify(w, sessions, drift=drift)
        notices = [json.loads(n.payload) for n in listener.notifies(timeout=0.2)]
    final = _read(w)
    terminal = "verification_failed" if drift else "verified"
    assert final["status"] == terminal
    assert final["verification"]["outcome"] == ("not_verified" if drift else "verified")
    if drift:
        assert "rollback" not in final["verification"]["next_step"]
    updates = [n["data"] for n in notices if n["event"] == "action.updated"]
    assert updates == [
        events.action_updated_payload(str(w["action_id"]), status)
        for status in ["dry_run_done", "approved", "executing", "executed"]
        + ["executed"] * (3 if drift else 2)
        + [terminal]
    ]
    rows = _audit(w)
    assert [r["event"] for r in rows] == [
        "action.dry_run_requested",
        "action.dry_run",
        "action.approved",
        "action.execute_requested",
        "action.executed",
        "action.verification_started",
        "action." + terminal,
    ]
    assert rows[0]["actor_user_id"] == str(w["responder"].id)
    assert rows[3]["actor_user_id"] == str(w["approver"].id)
    assert rows[-1]["payload"]["type"] == "revert_configmap"
    for key in ("configmap_restored", "restart_confirmed"):
        assert rows[4]["payload"][key] is final["result"][key] is True
    assert "request" not in final["verification"]
    for private in (
        "approval_token",
        "lease_token",
        "expected_config",
        "configmap_uid",
        "patch_sent_at",
        "restart_sent_at",
    ):
        assert private not in json.dumps([final, rows, notices])


@pytest.mark.parametrize(
    "case", ["partial", "cm_unknown", "restart_unknown", "later_rollout"]
)
def test_step_outcomes_and_reconciliation(world, sessions, case, database_url):
    w = world
    _queue(w)
    kube = w["kube"]
    patch = kube.patch_deployment

    def intercept(*args, **kwargs):
        if case == "partial":
            raise K8sError("PRIVATE_SENTINEL", 400)
        if case == "cm_unknown":
            raise K8sError("PRIVATE_SENTINEL", 503)
        result = patch(*args, **kwargs)
        if case == "restart_unknown":
            raise K8sError("PRIVATE_SENTINEL", None)
        dep = kube.deployments["order"]
        dep["metadata"]["generation"] += 1
        dep["status"]["observedGeneration"] += 1
        return result

    if case == "cm_unknown":
        kube.patch_configmap = intercept
    else:
        kube.patch_deployment = intercept
    dsn = (
        make_url(database_url)
        .set(drivername="postgresql")
        .render_as_string(hide_password=False)
    )
    with psycopg.connect(dsn, autocommit=True) as listener:
        listener.execute(f"LISTEN {events.CHANNEL}")
        w["run"]("execute_action")
        body = _read(w)
        assert "PRIVATE_SENTINEL" not in json.dumps(body)
        if case.endswith("unknown"):
            assert (
                body["status"] == "executing"
                and body["result"]["outcome"] == "indeterminate"
            )
            writes = copy.deepcopy((kube.configmap_patches, kube.real_patches))
            w["run"]("reconcile_action")
            assert (kube.configmap_patches, kube.real_patches) == writes
            body = _read(w)
            assert body["result"]["reconciled"]
        notices = [json.loads(n.payload) for n in listener.notifies(timeout=0.2)]
    statuses = ["executing"] if case.endswith("unknown") else []
    statuses.append(body["status"])
    assert [n["data"] for n in notices] == [
        events.action_updated_payload(body["id"], status) for status in statuses
    ]
    if case == "restart_unknown":
        assert body["status"] == "executed" and body["result"]["restart_confirmed"]
        with sessions() as s:
            result = s.get(Action, w["action_id"]).result
            assert result["images"] and result["restarted_at"]
        _verify(w, sessions)
        assert _read(w)["status"] == "verified"
    else:
        assert body["status"] == "failed" and body["result"]["needs_inspection"]
        assert body["result"]["configmap_restored"] is (case != "cm_unknown")
        assert body["result"]["restart_confirmed"] is False
    rows = _audit(w)
    if case.endswith("unknown"):
        assert [r["event"] for r in rows].count("action.reconciled") == 1
    else:
        assert rows[-1]["payload"]["needs_inspection"] is True


def test_changed_history_invalidates_same_event_and_refuses_approval(world, sessions):
    from app.db.models import ChangeEvent

    w = world
    _preview(w)
    with sessions.begin() as s:
        event = s.get(ChangeEvent, w["event_id"])
        event.old = {"data": {"PAYMENT_TIMEOUT_MS": "900", "LOG_LEVEL": "INFO"}}
    assert not _read(w)["still_allowed"]
    assert (
        w["client"]
        .post(w["url"] + "/approve", json={"typed_target": "order"})
        .status_code
        == 409
    )


def test_dry_run_error_body_is_private(world):
    w = world

    def fail(*args, **kwargs):
        raise K8sError("PRIVATE_SENTINEL", 500)

    w["kube"].get_configmap = fail
    assert w["client"].post(w["url"] + "/dry-run").status_code == 202
    w["run"]("dry_run_action")
    body = _read(w)
    assert body["status"] == "proposed" and body["dry_run_diff"]["refused"]
    assert "PRIVATE_SENTINEL" not in json.dumps(body)
    assert _audit(w)[-1]["event"] == "action.blocked"


def test_stale_verification_job_cannot_replace_partial_failure(world, sessions):
    w = world
    _queue(w)
    w["kube"].deadline_exceeded = True
    w["run"]("execute_action")
    before = _read(w)
    assert before["status"] == "failed" and before["result"]["needs_inspection"]
    clock = Clock()
    verifier = Verifier(
        FakeProm(clock),
        _OrderRecoveryReader(w["kube"]),
        DbAuditSink(sessions),
        VerifySettings(_env_file=None),
        now=clock.now,
    )
    run_verify_job(sessions, {"action_id": before["id"], "check": 0}, verifier=verifier)
    assert _read(w) == before


def test_legacy_error_text_and_private_state_are_filtered(world, sessions):
    w = world
    with sessions.begin() as s:
        action = s.get(Action, w["action_id"])
        action.status = "failed"
        action.result = {
            "code": "kubernetes_error",
            "reason": "HTTP 400 PRIVATE_SENTINEL",
            "observe_error": "PRIVATE_SENTINEL",
            "outcome": "failed",
            "needs_inspection": True,
            "configmap_restored": True,
            "restart_confirmed": False,
        }
        action.rationale = "Authorization: Bearer PRIVATE_SENTINEL"
        action.expected_effect = "password=PRIVATE_SENTINEL"
        action.verification = {
            "request": {"expected_config_values": {"key": "PRIVATE_SENTINEL"}}
        }
    body = _read(w)
    assert body["result"]["configmap_restored"] and body["result"]["needs_inspection"]
    assert "PRIVATE_SENTINEL" not in json.dumps(body)


def test_invalid_approval_id_and_empty_target_are_client_errors(world):
    response = world["client"].post(
        "/api/actions/bad/approve", json={"typed_target": ""}
    )
    assert response.status_code in (404, 422)


def test_expired_execution_api_refusal_is_audited(world, sessions):
    w = world
    _preview(w)
    assert (
        w["client"]
        .post(w["url"] + "/approve", json={"typed_target": "order"})
        .status_code
        == 200
    )
    with sessions.begin() as s:
        s.get(Action, w["action_id"]).approval_token_expires_at = w["now"] - timedelta(
            minutes=1
        )
    assert not _read(w)["still_allowed"]
    response = w["client"].post(w["url"] + "/execute")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "approval_token_expired"
    assert _audit(w)[-1]["event"] == "action.blocked"
    assert not w["kube"].real_patches


@pytest.mark.parametrize("queued", [False, True])
def test_policy_is_rechecked_before_execution_and_dispatch(world, sessions, queued):
    from app.db.models import Hypothesis

    w = world
    if queued:
        _queue(w)
    else:
        _preview(w)
        assert (
            w["client"]
            .post(w["url"] + "/approve", json={"typed_target": "order"})
            .status_code
            == 200
        )
    with sessions.begin() as s:
        s.get(Hypothesis, w["hypothesis_id"]).status = "remediation_inconclusive"
    assert not _read(w)["still_allowed"]
    if queued:
        w["run"]("execute_action")
        assert _read(w)["status"] == "failed"
    else:
        assert w["client"].post(w["url"] + "/execute").status_code == 409
        assert _read(w)["status"] == "blocked"
    assert not any(not dry_run for _, _, dry_run in w["kube"].configmap_patches)
    assert not w["kube"].real_patches
