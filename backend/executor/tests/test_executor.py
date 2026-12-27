"""dry_run and execute against the fake API server."""

from __future__ import annotations

import base64
import copy
import uuid
from datetime import timedelta

import pytest

from app.actions.hashing import compute_action_hash
from app.db.models import Action
from executor.k8s import K8sError, UnavailableKube
from executor.rollback import ACTION_ANNOTATION, HASH_LABEL
from executor.service import Executor
from executor.tests.fakes import (
    ACT_1,
    ACT_2,
    COMMIT,
    EXPECTED,
    NEW,
    NOW,
    OLD,
    REVISION,
    SERVICES,
    FakeAudit,
    FakeKube,
    approved,
    diff,
    make_executor,
    proposal,
    replicaset,
    template,
)
from executor.tests.signing import APPROVER_ID, sign


def token(action=None, **kw) -> str:
    return sign(action or approved(), now=NOW, **kw)


# ------------------------------------------------------------------ dry run


def test_dry_run_shows_the_diff_and_changes_nothing():
    executor, kube, audit = make_executor()
    before = copy.deepcopy(kube.deployment)
    result = executor.dry_run(proposal())

    assert result.ok, result.reason
    assert result.action == proposal(dry_run_diff=result.ui_diff())
    assert result.action_hash == compute_action_hash(result.action)
    assert (result.from_revision, result.to_revision) == (2, 1)
    assert result.images["payment"] == {
        "from": "shoplite:payment-1.5.0",
        "to": "shoplite:payment-1.4.0",
    }
    assert result.env == [
        {"container": "payment", "name": "MODE", "from": "b", "to": "a"}
    ]
    notes = {a["name"]: a["to"] for a in result.template_annotations}
    assert notes[ACTION_ANNOTATION] == ACT_1
    assert notes[COMMIT] == f"rollback to revision 1 by RootTrace action {ACT_1}"
    assert result.replicas == {"from": 2, "to": 2}
    assert result.other_changes == []
    assert "- image (payment): shoplite:payment-1.5.0" in result.changes
    assert "+ image (payment): shoplite:payment-1.4.0" in result.changes
    stored = result.ui_diff()
    assert stored["expected"] == EXPECTED
    assert (stored["namespace"], stored["resource"]) == ("shop", "Deployment/payment")
    assert kube.deployment == before and kube.real_patches == []

    (record,) = audit.records
    assert (record.operation, record.outcome, record.event) == (
        "dry_run",
        "ok",
        "action.dry_run",
    )
    assert record.action_hash == result.action_hash and record.approver is None
    assert record.target == "shop/Deployment/payment" and record.actor == "executor"


def test_the_patch_is_a_rollout_undo():
    executor, kube, _ = make_executor()
    executor.dry_run(proposal())
    ((operations, dry_run),) = kube.patches
    assert dry_run
    check, set_template, set_annotations = operations
    assert check == {"op": "test", "path": "/metadata/generation", "value": 2}
    assert set_template["path"] == "/spec/template"
    labels = set_template["value"]["metadata"]["labels"]
    assert HASH_LABEL not in labels and labels == {"app": "payment"}
    assert set_template["value"]["spec"] == OLD["spec"]
    # Like kubectl: live revision and last-applied stay, the ReplicaSet's
    # desired-replicas is not copied. Replicas are never patched.
    assert set_annotations == {
        "op": "replace",
        "path": "/metadata/annotations",
        "value": {
            REVISION: "2",
            "kubectl.kubernetes.io/last-applied-configuration": "{}",
        },
    }
    assert not any("replicas" in op["path"] for op in operations)


def test_previous_is_the_highest_revision_below_the_current_one():
    kube = FakeKube()
    kube.replicasets.insert(
        0, replicaset("payment-ancient", 0, template("shoplite:payment-1.0.0", "x"))
    )
    # Revision numbers have gaps after rollbacks; owner uid decides what counts.
    kube.replicasets.append(replicaset("other-high", 1, NEW, uid="someone-else"))
    executor, _, _ = make_executor(kube)
    assert executor.dry_run(proposal()).to_revision == 1


def test_changes_outside_images_and_env_are_shown():
    old = copy.deepcopy(OLD)
    old["spec"]["containers"][0]["resources"]["limits"]["memory"] = "32Mi"
    executor, _, _ = make_executor(FakeKube(old=old))
    result = executor.dry_run(proposal())
    assert result.other_changes == [
        {
            "name": "spec.containers[payment].resources.limits.memory",
            "from": '"256Mi"',
            "to": '"32Mi"',
        }
    ]


def test_secret_looking_env_values_are_redacted():
    old = template("shoplite:payment-1.4.0", "o", API_KEY="s3cr3t-old", U="a")
    new = template(
        "shoplite:payment-1.5.0",
        "n",
        API_KEY="s3cr3t-new",
        U="postgres://app:hunter2@db:5432/x",
    )
    executor, _, _ = make_executor(FakeKube(old=old, new=new))
    text = str(executor.dry_run(proposal()).to_dict())
    assert "s3cr3t" not in text and "hunter2" not in text


def _no_history(kube: FakeKube) -> None:
    kube.replicasets = [
        r for r in kube.replicasets if r["metadata"]["name"] != "payment-old"
    ]


@pytest.mark.parametrize(
    ("code", "change"),
    [
        ("no_previous_revision", _no_history),
        (
            "history_limit_too_low",
            lambda k: k.deployment["spec"].update(revisionHistoryLimit=0),
        ),
        ("scale_to_zero", lambda k: k.deployment["spec"].update(replicas=0)),
        ("paused", lambda k: k.deployment["spec"].update(paused=True)),
        ("not_settled", lambda k: k.deployment["metadata"].update(generation=3)),
    ],
)
def test_dry_run_refusals_from_the_cluster_state(code, change):
    kube = FakeKube()
    change(kube)
    executor, _, audit = make_executor(kube)
    result = executor.dry_run(proposal())
    assert (result.ok, result.code) == (False, code)
    assert kube.patches == []
    assert [(r.outcome, r.code, r.event) for r in audit.records] == [
        ("refused", code, "action.blocked")
    ]


def test_same_template_is_refused():
    executor, _, _ = make_executor(FakeKube(old=NEW))
    assert executor.dry_run(proposal()).code == "same_template"


# ------------------------------------------------------------------ static refusals

BAD_ACTIONS = [
    ("type_not_allowed", {"action_id": "delete"}),
    ("type_not_allowed", {"action_id": "delete_deployment"}),
    ("type_not_allowed", {"action_id": "scale_deployment", "params": {"replicas": 0}}),
    ("type_not_allowed", {"action_id": "scale_deployment", "params": {"replicas": 3}}),
    ("type_not_allowed", {"action_id": "restart_deployment"}),
    (
        "config_target_mismatch",
        {"action_id": "revert_configmap", "target": "postgres", "dry_run_diff": None},
    ),
    (
        "namespace_not_allowed",
        {
            "action_id": "revert_configmap",
            "target": "order",
            "dry_run_diff": {"namespace": "default"},
        },
    ),
    ("type_not_allowed", {"action_id": "rollback"}),
    ("scale_to_zero", {"params": {"replicas": 0}}),
    ("params_not_allowed", {"params": {"force": True}}),
    ("namespace_not_allowed", {"dry_run_diff": diff(namespace="default")}),
    ("namespace_not_allowed", {"dry_run_diff": diff(namespace="chaos-testing")}),
    ("namespace_not_allowed", {"dry_run_diff": diff(namespace=None)}),
    ("kind_not_allowed", {"dry_run_diff": diff(resource="StatefulSet/payment")}),
    ("malformed_action", {"dry_run_diff": diff(resource="Deployment/order")}),
    ("deployment_not_allowed", {"target": "postgres", "dry_run_diff": None}),
    ("deployment_not_allowed", {"target": "nosuch", "dry_run_diff": None}),
    ("deployment_not_allowed", {"target": "../secrets", "dry_run_diff": None}),
    ("malformed_action", {"id": "act-1"}),
    ("malformed_action", {"id": ACT_1.replace("-", "")}),
    ("malformed_action", {"incident_id": None}),
]


@pytest.mark.parametrize(("code", "change"), BAD_ACTIONS)
def test_a_bad_action_is_refused_and_audited_even_when_signed(code, change):
    action = approved(**change)
    executor, kube, audit = make_executor()
    signed = token() if "id" in change else token(action)
    done = executor.execute(action, signed)
    assert (done.outcome, done.code) == ("refused", code)
    assert kube.patches == [] and kube.reads == 0
    assert [(r.operation, r.outcome, r.code) for r in audit.records] == [
        ("execute", "refused", code)
    ]

    preview = executor.dry_run(proposal(**change))
    assert (preview.ok, preview.code) == (False, code)
    assert kube.patches == [] and len(audit.records) == 2


@pytest.mark.parametrize("raw", [{}, {"action_id": "delete"}, None, "delete"])
def test_garbage_is_refused_and_audited(raw):
    executor, kube, audit = make_executor()
    assert executor.execute(raw, None).outcome == "refused"
    assert executor.dry_run(raw).ok is False
    assert len(audit.records) == 2 and kube.patches == []


def test_type_reason_is_the_words_type_not_allowed():
    executor, _, _ = make_executor()
    done = executor.execute({"action_id": "delete"}, None)
    assert done.reason == "type not allowed"


def test_revert_configmap_execution_requires_dry_run_expected_state():
    executor, kube, _ = make_executor()
    proposal_row = proposal(
        action_id="revert_configmap", target="order", dry_run_diff=None
    )
    done = executor.execute(proposal_row, "v1.dummy.token")
    assert (done.outcome, done.code) == ("refused", "missing_dry_run_expected")
    assert kube.patches == []
    assert kube.configmap_patches == []
    assert kube.reads == 0
    assert kube.configmap_reads == 0


@pytest.mark.parametrize(
    ("token_mode", "expected_code"),
    [
        ("malformed", "malformed_token"),
        ("bad_signature", "bad_signature"),
        ("expired", "token_expired"),
        ("wrong_action", "action_mismatch"),
    ],
)
def test_fully_populated_revert_configmap_proposal_refuses_invalid_tokens_with_zero_writes(
    token_mode, expected_code
):
    executor, kube, audit = make_executor()
    populated_diff = {
        "action_type": "revert_configmap",
        "resource": "ConfigMap/order-config",
        "namespace": "shop",
        "service": "order",
        "configmap": "order-config",
        "deployment": "order",
        "change_event_id": "11111111-1111-4111-8111-111111111111",
        "restart_required": True,
        "dry_run_server_side": "passed",
        "key_changes": [
            {
                "key": "PAYMENT_TIMEOUT_MS",
                "current_value": "40",
                "restored_value": "1500",
            }
        ],
        "changes": [
            "- PAYMENT_TIMEOUT_MS: 40",
            "+ PAYMENT_TIMEOUT_MS: 1500",
            "  deployment restart required: order",
        ],
        "warnings": [
            "Applying this revert will restart Deployment/order so pods reload restored ConfigMap values."
        ],
        "expected": {
            "service": "order",
            "configmap": "order-config",
            "namespace": "shop",
            "change_event_id": "11111111-1111-4111-8111-111111111111",
            "configmap_uid": "cm-uid-order-1",
            "configmap_resource_version": "42",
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
    before_cm = copy.deepcopy(kube.configmaps)
    before_deps = copy.deepcopy(kube.deployments)
    action_row = proposal(
        action_id="revert_configmap",
        target="order",
        params={},
        dry_run_diff=populated_diff,
        status="approved",
    )
    if token_mode == "malformed":
        presented = "invalid-token"
    elif token_mode == "bad_signature":
        presented = sign(action_row, key="z" * 32, now=NOW)
    elif token_mode == "expired":
        presented = sign(action_row, now=NOW - timedelta(hours=2))
    else:
        presented = sign(action_row, action_id=ACT_2, now=NOW)

    done = executor.execute(action_row, presented)

    assert (done.outcome, done.code) == ("refused", expected_code)
    assert kube.reads == 0
    assert kube.configmap_reads == 0
    assert kube.patches == []
    assert kube.configmap_patches == []
    assert kube.configmaps == before_cm
    assert kube.deployments == before_deps
    assert [(r.operation, r.outcome, r.code, r.target) for r in audit.records] == [
        ("execute", "refused", expected_code, "shop/ConfigMap/order-config")
    ]


# ------------------------------------------------------------------ token


def _changed_hash() -> str:
    return token(approved(dry_run_diff=diff(expected=EXPECTED | {"to_revision": 7})))


def _forged() -> str:
    body = token().split(".")[0]
    return f"{body}.{base64.urlsafe_b64encode(b'0' * 32).decode().rstrip('=')}"


@pytest.mark.parametrize(
    ("code", "bad"),
    [
        ("unsigned", lambda: None),
        ("unsigned", lambda: ""),
        ("unsigned", lambda: "   "),
        ("malformed_token", lambda: token().split(".")[0]),
        ("malformed_token", lambda: token().split(".")[0] + "."),
        ("malformed_token", lambda: "!!!.???"),
        ("malformed_token", lambda: "a" * 5000),
        ("bad_signature", _forged),
        ("bad_signature", lambda: token(key="z" * 32)),
        ("token_expired", lambda: sign(approved(), now=NOW - timedelta(seconds=300))),
        ("token_expired", lambda: sign(approved(), now=NOW - timedelta(days=1))),
        ("action_mismatch", lambda: token(action_id=ACT_2)),
        ("hash_mismatch", _changed_hash),
    ],
)
def test_bad_tokens_are_refused_and_audited(code, bad):
    executor, kube, audit = make_executor()
    done = executor.execute(approved(), bad())
    assert (done.outcome, done.code) == ("refused", code)
    assert kube.patches == [] and kube.reads == 0
    (record,) = audit.records
    assert (record.code, record.event) == (code, "action.blocked")
    assert record.approver is None and record.action_hash == compute_action_hash(
        approved()
    )


@pytest.mark.parametrize(
    "change",
    [
        {"target": "order", "dry_run_diff": diff(resource="Deployment/order")},
        {"dry_run_diff": diff(expected=EXPECTED | {"to_revision": 7})},
        {"dry_run_diff": diff(expected=EXPECTED | {"to_images": {"payment": "x:1"}})},
    ],
)
def test_an_action_changed_after_approval_is_refused(change):
    executor, kube, _ = make_executor()
    done = executor.execute(approved(**change), token())
    assert done.code == "hash_mismatch" and kube.patches == []


@pytest.mark.parametrize(
    "change",
    [{"incident_id": "INC-0002"}, {"dry_run_diff": diff(changes=["- other text"])}],
)
def test_fields_outside_the_hash_do_not_block(change):
    """MS's hash covers id, target, params and dry_run_diff.expected (the canonical
    payload of app.actions.hashing); what the cluster must match is in `expected`."""
    executor, kube, _ = make_executor()
    assert executor.execute(approved(**change), token()).outcome == "succeeded"
    assert len(kube.real_patches) == 1


@pytest.mark.parametrize(
    "stored",
    [
        None,
        {},
        {"image": "shoplite/payment:1.4.0"},
        diff(expected={}),
        diff(expected=EXPECTED | {"to_revision": "1"}),
        diff(expected=EXPECTED | {"extra": 1}),
    ],
)
def test_without_a_proper_expected_block_nothing_runs(stored):
    action = approved(dry_run_diff=stored)
    executor, kube, _ = make_executor()
    done = executor.execute(action, token(action))
    assert done.code == "malformed_action" and kube.patches == []


def test_the_row_can_be_the_orm_object_with_columns_the_hash_ignores():
    row = Action(**approved(id=uuid.UUID(ACT_1)), status="approved", risk="low")
    executor, _, audit = make_executor()
    done = executor.execute(row, token())
    assert done.outcome == "succeeded", done.reason
    assert audit.records[0].action_id == ACT_1


def _as_row(form: str, status: str):
    if form == "dict":
        return approved(status=status)
    return Action(**approved(id=uuid.UUID(ACT_1)), status=status, risk="low")


@pytest.mark.parametrize("form", ["dict", "orm"])
@pytest.mark.parametrize("status", ["cancelled", "blocked", "rejected", "expired"])
def test_a_dead_row_is_refused_and_audited_even_with_a_valid_token(status, form):
    executor, kube, audit = make_executor()
    done = executor.execute(_as_row(form, status), token())
    assert (done.outcome, done.code) == ("refused", "status_not_allowed")
    assert done.reason == f"the action is {status}"
    assert kube.patches == []
    (record,) = audit.records
    assert (record.outcome, record.code, record.event) == (
        "refused",
        "status_not_allowed",
        "action.blocked",
    )
    assert record.approver == APPROVER_ID and record.action_id == ACT_1


@pytest.mark.parametrize("status", ["approved", "executing"])
def test_approved_and_executing_rows_run(status):
    executor, kube, _ = make_executor()
    done = executor.execute(approved(status=status), token())
    assert done.outcome == "succeeded", done.reason
    assert len(kube.real_patches) == 1


@pytest.mark.parametrize("later", ["executed", "cancelled"])
@pytest.mark.parametrize("restart", [False, True])
def test_a_repeat_of_an_executed_action_returns_the_first_result(restart, later):
    executor, kube, _ = make_executor()
    first = executor.execute(approved(status="approved"), token())
    if restart:
        executor, _, _ = make_executor(kube)
    second = executor.execute(approved(status=later), token())
    assert second.replayed and len(kube.real_patches) == 1
    assert (second.outcome, second.new_replicaset) == (
        first.outcome,
        first.new_replicaset,
    )


@pytest.mark.parametrize("key", [None, "", "short" * 6])
def test_execute_refuses_without_a_proper_key_but_dry_run_works(key):
    executor, kube, audit = make_executor(key=key)
    done = executor.execute(approved(), token())
    assert done.code == "key_missing" and kube.patches == []
    assert audit.records[0].code == "key_missing"
    assert executor.dry_run(proposal()).ok


# ------------------------------------------------------------------ execute


def test_execute_rolls_back_and_reports_it():
    executor, kube, audit = make_executor()
    done = executor.execute(approved(), token())

    assert done.outcome == "succeeded", done.reason
    assert (done.from_revision, done.to_revision, done.new_revision) == (2, 1, 3)
    assert done.new_replicaset.startswith("payment-") and done.duration_s is not None
    assert not done.replayed and done.audited
    live = kube.deployment["spec"]["template"]
    assert live["spec"] == OLD["spec"]
    assert live["metadata"]["annotations"] == {
        ACTION_ANNOTATION: ACT_1,
        COMMIT: f"rollback to revision 1 by RootTrace action {ACT_1}",
    }
    assert kube.deployment["spec"]["replicas"] == 2
    assert len(kube.real_patches) == 1
    (record,) = audit.records
    assert (record.outcome, record.approver, record.event) == (
        "succeeded",
        APPROVER_ID,
        "action.executed",
    )


def test_the_patch_executed_is_the_patch_dry_run():
    executor, kube, _ = make_executor()
    action = executor.dry_run(proposal()).action
    executor.execute(action, token(action))
    assert kube.patches[0][0] == kube.patches[1][0]
    assert [dry_run for _, dry_run in kube.patches] == [True, False]


def test_the_same_action_never_rolls_twice():
    executor, kube, audit = make_executor()
    first = executor.execute(approved(), token())
    second = executor.execute(approved(), token())
    assert second.replayed and len(kube.real_patches) == 1
    assert (second.outcome, second.new_replicaset, second.duration_s) == (
        first.outcome,
        first.new_replicaset,
        first.duration_s,
    )
    assert [r.outcome for r in audit.records] == ["succeeded", "replayed"]


def test_another_process_sees_the_action_in_the_cluster():
    executor, kube, _ = make_executor()
    first = executor.execute(approved(), token())
    restarted, _, audit = make_executor(kube)
    second = restarted.execute(approved(), token())
    assert second.replayed and len(kube.real_patches) == 1
    assert (second.outcome, second.new_revision, second.new_replicaset) == (
        "succeeded",
        3,
        first.new_replicaset,
    )
    assert audit.records[0].outcome == "replayed"


def test_a_replay_still_needs_a_valid_token():
    executor, kube, _ = make_executor()
    executor.execute(approved(), token())
    assert executor.execute(approved(), None).code == "unsigned"
    other = approved(target="order", dry_run_diff=diff(resource="Deployment/order"))
    assert executor.execute(other, token(other)).code == "action_id_reused"
    assert len(kube.real_patches) == 1


def test_stale_revision_is_refused():
    kube = FakeKube()
    kube.deployment["metadata"]["annotations"][REVISION] = "5"
    executor, _, audit = make_executor(kube)
    done = executor.execute(approved(), token())
    assert done.code == "stale_approval" and kube.patches == []
    assert audit.records[0].approver == APPROVER_ID


def test_stale_images_are_refused():
    kube = FakeKube(new=template("shoplite:payment-1.6.0", "later"))
    executor, _, _ = make_executor(kube)
    assert executor.execute(approved(), token()).code == "stale_approval"
    assert kube.patches == []


def _renumber_previous(kube: FakeKube) -> None:
    kube.replicasets[0]["metadata"]["annotations"][REVISION] = "0"


def _other_previous_image(kube: FakeKube) -> None:
    template_ = kube.replicasets[0]["spec"]["template"]
    template_["spec"]["containers"][0]["image"] = "shoplite:payment-1.3.0"


@pytest.mark.parametrize("change", [_renumber_previous, _other_previous_image])
def test_a_different_previous_revision_is_refused(change):
    kube = FakeKube()
    change(kube)
    executor, _, audit = make_executor(kube)
    done = executor.execute(approved(), token())
    assert (done.outcome, done.code) == ("refused", "rollback_target_changed")
    assert "approved was revision 1" in done.reason
    assert kube.patches == []
    (record,) = audit.records
    assert (record.code, record.event) == ("rollback_target_changed", "action.blocked")
    assert record.approver == APPROVER_ID


def test_a_change_between_read_and_patch_is_checked_again():
    def deploy_something_else(kube: FakeKube) -> None:
        kube.deployment["metadata"]["generation"] += 1
        kube.deployment["metadata"]["annotations"][REVISION] = "3"
        kube.deployment["status"]["observedGeneration"] += 1

    kube = FakeKube()
    kube.on_patch = deploy_something_else
    executor, _, _ = make_executor(kube)
    done = executor.execute(approved(), token())
    assert (done.outcome, done.code) == ("refused", "stale_approval")
    assert kube.deployment["spec"]["template"] == NEW


def test_a_scale_between_read_and_patch_is_retried():
    def scale(kube: FakeKube) -> None:
        kube.deployment["spec"]["replicas"] = 3
        kube.deployment["metadata"]["generation"] += 1
        kube._settle()

    kube = FakeKube()
    kube.on_patch = scale
    executor, _, _ = make_executor(kube)
    assert executor.execute(approved(), token()).outcome == "succeeded"
    assert kube.deployment["spec"]["replicas"] == 3  # never overwritten


@pytest.mark.parametrize(
    ("flag", "outcome"), [("stuck", "timeout"), ("deadline_exceeded", "failed")]
)
def test_a_rollout_that_does_not_finish(flag, outcome):
    kube = FakeKube()
    setattr(kube, flag, True)
    executor, _, audit = make_executor(kube)
    done = executor.execute(approved(), token())
    assert done.outcome == outcome and done.new_replicaset
    if outcome == "timeout":
        assert 180 <= done.duration_s < 190
    assert (audit.records[0].outcome, audit.records[0].event) == (
        outcome,
        "action.executed",
    )
    assert executor.execute(approved(), token()).replayed
    assert len(kube.real_patches) == 1


def test_nothing_runs_when_the_audit_log_is_down():
    executor, kube, audit = make_executor()
    audit.up = False
    done = executor.execute(approved(), token())
    assert done.code == "audit_unavailable" and kube.patches == []


def test_a_failed_audit_write_is_reported_on_the_result():
    executor, _, audit = make_executor()
    audit.broken = True
    assert executor.dry_run(proposal()).audited is False
    assert executor.execute(approved(), None).audited is False


class Failing(FakeKube):
    def __init__(self, status: int | None, *, lands: bool = False) -> None:
        super().__init__()
        self.status, self.lands, self.dead = status, lands, False

    def patch_deployment(self, namespace, name, operations, *, dry_run):
        if self.lands:
            super().patch_deployment(namespace, name, operations, dry_run=dry_run)
        raise K8sError("PATCH failed", self.status)


def test_a_refused_patch_is_audited_and_can_be_tried_again():
    executor, _, audit = make_executor(Failing(403))
    done = executor.execute(approved(), token())
    assert (done.outcome, done.code) == ("refused", "kubernetes_error")
    assert audit.records[0].code == "kubernetes_error"
    assert executor.dry_run(proposal()).code == "kubernetes_error"


def test_a_patch_that_landed_without_an_answer_is_followed_up():
    executor, _, _ = make_executor(Failing(None, lands=True))
    assert executor.execute(approved(), token()).outcome == "succeeded"


def test_an_unknown_outcome_is_not_called_refused():
    kube = Failing(None)

    def die(*_):
        raise K8sError("gone")

    original = kube.patch_deployment
    sent: list[bool] = []

    def patch(*args, **kw):
        sent.append(kw["dry_run"])
        kube.get_deployment = die
        return original(*args, **kw)

    kube.patch_deployment = patch
    executor, _, audit = make_executor(kube)
    done = executor.execute(approved(), token())
    assert (done.outcome, done.code) == ("indeterminate", "outcome_unknown")
    assert audit.records[0].outcome == "indeterminate"
    assert sent == [False]  # sent once, never again


def test_an_unexpected_error_still_leaves_a_record():
    class Broken(FakeKube):
        def get_deployment(self, namespace, name):
            raise RuntimeError("boom")

    executor, _, audit = make_executor(Broken())
    with pytest.raises(RuntimeError):
        executor.execute(approved(), token())
    with pytest.raises(RuntimeError):
        executor.dry_run(proposal())
    assert [r.outcome for r in audit.records] == ["error", "error"]


def test_a_missing_kubeconfig_is_audited():
    audit = FakeAudit()
    executor = Executor(
        UnavailableKube("kubeconfig not found"), audit, services=SERVICES
    )
    assert executor.dry_run(proposal()).code == "kubernetes_error"
    assert audit.records[0].outcome == "refused"
