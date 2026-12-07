"""The edges: the HTTP requests, settings, the shop list, the hash, the audit table,
the CLI, and that nothing outside the tests can sign."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.actions.catalog import ACTION_CATALOG, DEPLOYMENT_ALLOWED_TARGETS
from app.actions.hashing import compute_action_hash
from app.config import BACKEND_DIR
from app.core import audit as core_audit
from app.db.models import AuditLog
from app.telemetry.k8s import KubeConfig
from executor.__main__ import main
from executor.audit import AuditRecord, DbAuditSink
from executor.k8s import ExecutorK8s, K8sError
from executor.models import ACTION_TYPE
from executor.rollback import shop_services
from executor.settings import ExecutorSettings
from executor.tests.fakes import ACT_1, EXPECTED, NOW, SERVICES, make_executor
from executor.tests.signing import sign


def client(handler) -> ExecutorK8s:
    config = KubeConfig("https://api.test", "shop", token="very-secret-token")
    return ExecutorK8s(config, transport=httpx.MockTransport(handler))


def test_the_requests_it_sends():
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"items": []})

    kube = client(handle)
    kube.get_deployment("shop", "payment")
    kube.list_replicasets("shop")
    kube.patch_deployment("shop", "payment", [{"op": "test"}], dry_run=True)
    kube.patch_deployment("shop", "payment", [{"op": "test"}], dry_run=False)

    base = "/apis/apps/v1/namespaces/shop"
    assert [(r.method, r.url.path) for r in seen] == [
        ("GET", f"{base}/deployments/payment"),
        ("GET", f"{base}/replicasets"),
        ("PATCH", f"{base}/deployments/payment"),
        ("PATCH", f"{base}/deployments/payment"),
    ]
    dry, real = seen[2], seen[3]
    assert dry.url.params["dryRun"] == "All" and "dryRun" not in real.url.params
    assert real.url.params["fieldManager"] == "roottrace-executor"
    assert dry.headers["content-type"] == "application/json-patch+json"
    assert json.loads(dry.content) == [{"op": "test"}]


def test_errors_carry_the_status_and_never_the_token():
    kube = client(lambda r: httpx.Response(401, json={"message": "Unauthorized"}))
    with pytest.raises(K8sError) as error:
        kube.get_deployment("shop", "payment")
    assert error.value.status == 401 and "rbac-tokens" in str(error.value)
    assert "very-secret-token" not in str(error.value)

    def refuse(request):
        raise httpx.ConnectError("no route", request=request)

    with pytest.raises(K8sError) as error:
        client(refuse).list_replicasets("shop")
    assert error.value.status is None


def test_settings_have_no_made_up_key(monkeypatch):
    monkeypatch.delenv("RT_APPROVAL_HMAC_KEY", raising=False)
    monkeypatch.delenv("RT_EXECUTOR_KUBECONFIG", raising=False)
    settings = ExecutorSettings(_env_file=None)
    assert settings.approval_hmac_key is None
    assert settings.executor_kubeconfig.name == "roottrace-executor.kubeconfig"
    assert settings.executor_kubeconfig.is_absolute()


def test_the_shop_list_comes_from_the_manifests():
    assert shop_services() == SERVICES  # six services, not postgres


def test_the_catalog_agrees_with_the_executor():
    entry = ACTION_CATALOG[ACTION_TYPE]
    assert entry.supported and not entry.params_schema
    assert DEPLOYMENT_ALLOWED_TARGETS == SERVICES


def test_records_join_the_hash_chain(sessions):  # needs roottrace-pg
    sink = DbAuditSink(sessions)
    assert sink.ready()
    for outcome in ("ok", "refused"):
        sink.write(
            AuditRecord(
                at=NOW,
                operation="dry_run",
                action_id="act-1",
                type="rollback",
                target="shop/Deployment/payment",
                outcome=outcome,
            )
        )
    with sessions() as session:
        first, second = session.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    assert (first.actor, first.entity, first.entity_id) == (
        "executor",
        "action",
        "act-1",
    )
    assert (first.event, second.event) == ("action.dry_run", "action.blocked")
    assert second.prev_hash == first.hash
    assert second.hash == core_audit.compute_hash(
        first.hash,
        at=second.at,
        actor=second.actor,
        event=second.event,
        entity=second.entity,
        entity_id=second.entity_id,
        payload=second.payload,
    )


def _imports(path: Path) -> list[str]:
    names = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names += [f"{node.module}.{a.name}" for a in node.names]
    return names


def test_only_tests_can_sign():
    """No module outside executor/tests imports from it, and the executor has no
    crypto of its own and cannot issue a token."""
    executor_modules = [*(BACKEND_DIR / "executor").glob("*.py")]
    for path in [*(BACKEND_DIR / "app").rglob("*.py"), *executor_modules]:
        assert not any(n.startswith("executor.tests") for n in _imports(path)), path
    for path in executor_modules:
        names = _imports(path)
        assert not {"hmac", "hashlib", "base64"} & set(names), path
        assert not any(n.endswith("issue_approval_token") for n in names), path


def test_cli(tmp_path: Path, capsys):
    executor, kube, audit = make_executor()
    out = tmp_path / "action.json"
    argv = ["dry-run", "--deployment", "payment", "--id", ACT_1]
    assert main([*argv, "--out", str(out)], executor) == 0
    printed = capsys.readouterr().out
    assert "+ image (payment): shoplite:payment-1.4.0" in printed
    action = json.loads(out.read_text())
    assert (action["id"], action["incident_id"]) == (ACT_1, "cli")
    assert action["dry_run_diff"]["expected"] == EXPECTED
    assert compute_action_hash(action) in printed

    run = ["execute", "--action-file", str(out)]
    assert main(run, executor) == 3
    assert '"code": "unsigned"' in capsys.readouterr().out
    assert main([*run, "--token", sign(action, now=NOW)], executor) == 0
    assert len(kube.real_patches) == 1

    missing = ["execute", "--action-file", str(tmp_path / "none.json")]
    assert main(missing, executor) == 3
    assert main(["dry-run", "--deployment", "postgres"], executor) == 3
    assert len(audit.records) == 5
