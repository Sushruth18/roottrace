"""dry_run and execute against the fake API server."""

from __future__ import annotations

import copy

import pytest

from executor.k8s import K8sError, UnavailableKube
from executor.rollback import ACTION_ANNOTATION, HASH_LABEL
from executor.service import Executor
from executor.tests.fakes import (
    COMMIT,
    NEW,
    NOW,
    OLD,
    REVISION,
    SERVICES,
    FakeAudit,
    FakeKube,
    approved,
    make_executor,
    proposal,
    replicaset,
    template,
)
from executor.tests.signing import b64url, canonical, sign, sign_payload


def token(action=None, **kw) -> str:
    return sign(action or approved(), now=NOW, **kw)


# ------------------------------------------------------------------ dry run


def test_dry_run_shows_the_diff_and_changes_nothing():
    executor, kube, audit = make_executor()
    before = copy.deepcopy(kube.deployment)
    result = executor.dry_run(proposal())

    assert result.ok, result.reason
    assert result.action == approved()
    assert (result.from_revision, result.to_revision) == (2, 1)
    assert result.images["payment"] == {
        "from": "shoplite:payment-1.5.0",
        "to": "shoplite:payment-1.4.0",
    }
    assert result.env == [
        {"container": "payment", "name": "MODE", "from": "b", "to": "a"}
    ]
    notes = {a["name"]: a["to"] for a in result.template_annotations}
    assert notes[ACTION_ANNOTATION] == "act-1"
    assert notes[COMMIT] == "rollback to revision 1 by RootTrace action act-1"
    assert result.replicas == {"from": 2, "to": 2}
    assert result.other_changes == []
    assert "- image (payment): shoplite:payment-1.5.0" in result.changes
    assert "+ image (payment): shoplite:payment-1.4.0" in result.changes
    assert result.ui_diff()["expected"] == approved()["expected"]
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
    ("type_not_allowed", {"type": "delete"}),
    ("type_not_allowed", {"type": "delete_deployment"}),
    ("type_not_allowed", {"type": "scale", "params": {"replicas": 0}}),
    ("type_not_allowed", {"type": "scale_deployment", "params": {"replicas": 3}}),
    ("type_not_allowed", {"type": "restart_deployment"}),
    ("type_not_allowed", {"type": "rollback_deployment"}),  # the catalog name
    ("scale_to_zero", {"params": {"replicas": 0}}),
    ("params_not_allowed", {"params": {"force": True}}),
    ("namespace_not_allowed", {"namespace": "default"}),
    ("namespace_not_allowed", {"namespace": "chaos-testing"}),
    ("kind_not_allowed", {"kind": "StatefulSet"}),
    ("deployment_not_allowed", {"name": "postgres"}),
    ("deployment_not_allowed", {"name": "nosuch"}),
    ("deployment_not_allowed", {"name": "../secrets"}),
    ("malformed_action", {"action_id": "a b"}),
    ("malformed_action", {"extra": 1}),
]


@pytest.mark.parametrize(("code", "change"), BAD_ACTIONS)
def test_a_bad_action_is_refused_and_audited_even_when_signed(code, change):
    action = approved(**change)
    executor, kube, audit = make_executor()
    done = executor.execute(action, token(action))
    assert (done.outcome, done.code) == ("refused", code)
    assert kube.patches == [] and kube.reads == 0
    assert [(r.operation, r.outcome, r.code) for r in audit.records] == [
        ("execute", "refused", code)
    ]

    preview = executor.dry_run(proposal(**change))
    assert (preview.ok, preview.code) == (False, code)
    assert kube.patches == [] and len(audit.records) == 2


@pytest.mark.parametrize("raw", [{}, {"type": "delete"}, None, "delete"])
def test_garbage_is_refused_and_audited(raw):
    executor, kube, audit = make_executor()
    assert executor.execute(raw, None).outcome == "refused"
    assert executor.dry_run(raw).ok is False
    assert len(audit.records) == 2 and kube.patches == []


def test_type_reason_is_the_words_type_not_allowed():
    executor, _, _ = make_executor()
    assert executor.execute({"type": "delete"}, None).reason == "type not allowed"


# ------------------------------------------------------------------ token


def _changed_hash() -> str:
    return token(approved(action_id="act-2"))


def _forged() -> str:
    body = token().split(".")[0]
    return f"{body}.{b64url(b'0' * 32)}"


@pytest.mark.parametrize(
    ("code", "bad"),
    [
        ("unsigned", lambda: None),
        ("unsigned", lambda: ""),
        ("unsigned", lambda: token().split(".")[0]),
        ("unsigned", lambda: token().split(".")[0] + "."),
        ("bad_signature", _forged),
        ("bad_signature", lambda: token(key="z" * 32)),
        ("token_expired", lambda: sign(approved(), now=NOW, ttl_s=0)),
        ("token_expired", lambda: sign(approved(), now=NOW, ttl_s=-1)),
        ("hash_mismatch", _changed_hash),
        ("malformed_token", lambda: "!!!.???"),
        ("malformed_token", lambda: sign_payload(b"not json")),
        ("malformed_token", lambda: sign_payload(canonical({"approver": "a"}))),
        (
            "malformed_token",
            lambda: sign_payload(
                canonical(
                    {
                        "action_hash": "0" * 64,
                        "approver": "a",
                        "approved_at": "2026-12-07T12:00:00",
                        "expires_at": "2026-12-07T13:00:00",
                    }
                )
            ),
        ),
    ],
)
def test_bad_tokens_are_refused_and_audited(code, bad):
    executor, kube, audit = make_executor()
    done = executor.execute(approved(), bad())
    assert (done.outcome, done.code) == ("refused", code)
    assert kube.patches == [] and kube.reads == 0
    (record,) = audit.records
    assert (record.code, record.event) == (code, "action.blocked")
    assert record.approver is None and len(record.action_hash) == 64


@pytest.mark.parametrize(
    "change",
    [
        {"name": "order"},
        {"action_id": "act-9"},
        {"expected": approved()["expected"] | {"to_revision": 7}},
        {"expected": approved()["expected"] | {"to_images": {"payment": "x:1"}}},
    ],
)
def test_an_action_changed_after_approval_is_refused(change):
    executor, kube, _ = make_executor()
    done = executor.execute(approved(**change), token())
    assert done.code == "hash_mismatch" and kube.patches == []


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
        ACTION_ANNOTATION: "act-1",
        COMMIT: "rollback to revision 1 by RootTrace action act-1",
    }
    assert kube.deployment["spec"]["replicas"] == 2
    assert len(kube.real_patches) == 1
    (record,) = audit.records
    assert (record.outcome, record.approver, record.event) == (
        "succeeded",
        "asha",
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
    other = approved(params={}, name="order")
    assert executor.execute(other, token(other)).code == "action_id_reused"
    assert len(kube.real_patches) == 1


def test_stale_revision_is_refused():
    kube = FakeKube()
    kube.deployment["metadata"]["annotations"][REVISION] = "5"
    executor, _, audit = make_executor(kube)
    done = executor.execute(approved(), token())
    assert done.code == "stale_approval" and kube.patches == []
    assert audit.records[0].approver == "asha"


def test_stale_images_are_refused():
    kube = FakeKube(new=template("shoplite:payment-1.6.0", "later"))
    executor, _, _ = make_executor(kube)
    assert executor.execute(approved(), token()).code == "stale_approval"
    assert kube.patches == []


def test_a_different_previous_revision_is_refused():
    kube = FakeKube(old=template("shoplite:payment-1.3.0", "older"))
    executor, _, _ = make_executor(kube)
    assert executor.execute(approved(), token()).code == "stale_approval"
    assert kube.patches == []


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

    def patch(*args, **kw):
        kube.get_deployment = die
        return original(*args, **kw)

    kube.patch_deployment = patch
    executor, _, audit = make_executor(kube)
    done = executor.execute(approved(), token())
    assert (done.outcome, done.code) == ("failed", "outcome_unknown")
    assert audit.records[0].event == "action.executed"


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
