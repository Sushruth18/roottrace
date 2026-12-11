"""execute with MS's fence, and observe_action, against the fake API server (no DB)."""

from __future__ import annotations

import copy
from typing import Any

import httpx
import pytest

from app.actions import fencing
from app.actions.fencing import Fenced, Observation, ObserveError
from app.telemetry.k8s import KubeConfig
from executor.k8s import ExecutorK8s, K8sError, UnavailableKube
from executor.rollback import ACTION_ANNOTATION
from executor.service import Executor
from executor.tests.fakes import (
    ACT_1,
    EXPECTED,
    NEW,
    NOW,
    REVISION,
    SERVICES,
    FakeAudit,
    FakeKube,
    NoAnswer,
    approved,
    make_executor,
    template,
)
from executor.tests.signing import sign


def token(action=None) -> str:
    return sign(action or approved(), now=NOW)


class FakeFence:
    """MS's action_patch_fence as the executor sees it: a reusable context manager.
    Records what the fake API server had seen when it was entered and left."""

    def __init__(
        self,
        kube: FakeKube | None = None,
        *,
        on_enter: BaseException | None = None,
        on_exit: BaseException | None = None,
    ) -> None:
        self.kube = kube
        self.on_enter = on_enter
        self.on_exit = on_exit
        self.entered = 0
        self.exits: list[type[BaseException] | None] = []  # exception type per exit
        self.patches_at_enter: list[int] = []

    def _real(self) -> int:
        return len(self.kube.real_patches) if self.kube else 0

    def __enter__(self) -> None:
        if self.on_enter is not None:
            raise self.on_enter
        self.entered += 1
        self.patches_at_enter.append(self._real())

    def __exit__(self, exc_type, exc, tb) -> None:
        self.exits.append(exc_type)
        if self.on_exit is not None and exc_type is None:
            raise self.on_exit


def _real_patch_calls(kube: Any) -> list[bool]:
    """Wrap patch_deployment to count every real PATCH attempt, landed or not."""
    calls: list[bool] = []
    original = kube.patch_deployment

    def patch(namespace, name, operations, *, dry_run):
        if not dry_run:
            calls.append(True)
        return original(namespace, name, operations, dry_run=dry_run)

    kube.patch_deployment = patch
    return calls


# ------------------------------------------------------------------ fence


def test_the_fence_is_held_around_the_one_patch_only():
    kube = FakeKube()
    fence = FakeFence(kube)
    executor, _, audit = make_executor(kube)
    done = executor.execute(approved(), token(), fence=fence)

    assert done.outcome == "succeeded", done.reason
    assert len(kube.real_patches) == 1
    assert fence.entered == 1 and fence.exits == [None]  # clean exit: commit
    assert fence.patches_at_enter == [0]  # entered right before the PATCH
    assert [r.outcome for r in audit.records] == ["succeeded"]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (
            lambda k: k.deployment["metadata"]["annotations"].update({REVISION: "5"}),
            "stale_approval",
        ),
        (
            lambda k: k.replicasets[0]["metadata"]["annotations"].update(
                {REVISION: "0"}
            ),
            "rollback_target_changed",
        ),
    ],
)
def test_every_check_runs_before_the_fence(change, code):
    kube = FakeKube()
    change(kube)
    fence = FakeFence(kube)
    executor, _, _ = make_executor(kube)
    done = executor.execute(approved(), token(), fence=fence)
    assert (done.outcome, done.code) == ("refused", code)
    assert fence.entered == 0 and kube.patches == []


def test_a_bad_token_never_reaches_the_fence():
    kube = FakeKube()
    fence = FakeFence(kube)
    executor, _, _ = make_executor(kube)
    assert executor.execute(approved(), None, fence=fence).code == "unsigned"
    assert fence.entered == 0 and kube.patches == []


def test_fenced_sends_nothing_and_is_raised_and_audited():
    kube = FakeKube()
    fence = FakeFence(kube, on_enter=Fenced("lease_token mismatch for action x"))
    executor, _, audit = make_executor(kube)
    calls = _real_patch_calls(kube)

    with pytest.raises(Fenced, match="lease_token mismatch"):
        executor.execute(approved(), token(), fence=fence)

    assert calls == [] and kube.real_patches == []
    (record,) = audit.records
    assert (record.operation, record.outcome, record.code, record.event) == (
        "execute",
        "refused",
        "fenced",
        "action.blocked",
    )
    assert record.action_hash is not None and record.approver is not None


def test_a_fence_that_cannot_be_taken_sends_nothing():
    kube = FakeKube()
    fence = FakeFence(kube, on_enter=ConnectionError("database down"))
    executor, _, audit = make_executor(kube)
    done = executor.execute(approved(), token(), fence=fence)
    assert (done.outcome, done.code) == ("refused", "fence_unavailable")
    assert kube.real_patches == []
    assert audit.records[0].event == "action.blocked"


@pytest.mark.parametrize("reads_fail", [False, True])
def test_no_answer_after_send_is_indeterminate_and_never_resent(reads_fail):
    kube = NoAnswer(lands=False, reads_fail=reads_fail)
    fence = FakeFence(kube)
    executor, _, audit = make_executor(kube)
    done = executor.execute(approved(), token(), fence=fence)

    assert (done.outcome, done.code) == ("indeterminate", "outcome_unknown")
    assert kube.sent == 1
    # Clean exit: MS's fence commits patch_sent_at, since the PATCH may have landed.
    assert fence.exits == [None]
    assert (audit.records[0].outcome, audit.records[0].event) == (
        "indeterminate",
        "action.executed",
    )
    again = executor.execute(approved(), token(), fence=fence)
    assert again.replayed and again.outcome == "indeterminate" and kube.sent == 1


def test_no_answer_but_landed_is_followed_up_not_resent():
    kube = NoAnswer(lands=True)
    executor, _, _ = make_executor(kube)
    done = executor.execute(approved(), token(), fence=FakeFence(kube))
    assert done.outcome == "succeeded" and kube.sent == 1


def test_a_real_http_timeout_on_the_patch_is_indeterminate():
    """The real client: httpx raises ReadTimeout after sending, K8sError(status=None)."""
    fake = FakeKube()
    sent: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "PATCH" and "dryRun" not in request.url.params:
            sent.append(request.method)
            raise httpx.ReadTimeout("no answer", request=request)
        return httpx.Response(500, json={"message": "unused"})

    real = ExecutorK8s(
        KubeConfig("https://api.test", "shop", token="t"),
        transport=httpx.MockTransport(handle),
    )
    fake.patch_deployment = real.patch_deployment  # reads stay on the fake
    executor, _, _ = make_executor(fake)
    done = executor.execute(approved(), token(), fence=FakeFence())
    assert (done.outcome, done.code) == ("indeterminate", "outcome_unknown")
    assert sent == ["PATCH"]


def test_an_answered_error_rolls_the_fence_back():
    class Forbidden(FakeKube):
        def patch_deployment(self, namespace, name, operations, *, dry_run):
            raise K8sError("PATCH: HTTP 403", 403)

    kube = Forbidden()
    fence = FakeFence(kube)
    executor, _, _ = make_executor(kube)
    done = executor.execute(approved(), token(), fence=fence)
    assert (done.outcome, done.code) == ("refused", "kubernetes_error")
    assert fence.exits == [K8sError]  # exception exit: patch_sent_at stays NULL


def test_a_conflict_is_checked_again_and_takes_the_fence_again():
    def scale(kube: FakeKube) -> None:
        kube.deployment["spec"]["replicas"] = 3
        kube.deployment["metadata"]["generation"] += 1
        kube._settle()

    kube = FakeKube()
    kube.on_patch = scale  # the first PATCH fails its test op: 422, nothing applied
    fence = FakeFence(kube)
    executor, _, _ = make_executor(kube)
    assert executor.execute(approved(), token(), fence=fence).outcome == "succeeded"
    assert fence.exits == [K8sError, None]
    assert len(kube.real_patches) == 2  # the refused one, then the one that applied


def test_a_fence_that_cannot_record_the_patch_is_indeterminate():
    kube = FakeKube()
    fence = FakeFence(kube, on_exit=ConnectionError("commit failed"))
    executor, _, _ = make_executor(kube)
    done = executor.execute(approved(), token(), fence=fence)
    assert (done.outcome, done.code) == ("indeterminate", "fence_commit_failed")
    assert len(kube.real_patches) == 1


def test_a_replay_does_not_take_the_fence():
    kube = FakeKube()
    executor, _, _ = make_executor(kube)
    executor.execute(approved(), token())
    restarted, _, _ = make_executor(kube)
    fence = FakeFence(kube)
    again = restarted.execute(approved(), token(), fence=fence)
    assert again.replayed and fence.entered == 0 and len(kube.real_patches) == 1


# ------------------------------------------------------------------ observe


def _reconcile_says_succeeded(obs: Observation, action: dict) -> bool:
    """The rule of app.workers.handlers.reconcile_action for "succeeded"."""
    wanted = action["dry_run_diff"]["expected"]["to_images"]
    return obs.applied and obs.current and obs.images == wanted and obs.rollout_complete


def test_observe_after_a_rollback():
    executor, kube, audit = make_executor()
    executor.execute(approved(), token())
    obs = executor.observe_action(approved())

    assert obs == Observation(
        applied=True,
        current=True,
        revision=3,
        images={"payment": "shoplite:payment-1.4.0"},
        rollout_complete=True,
        observed_at=NOW,
    )
    assert _reconcile_says_succeeded(obs, approved())
    assert kube.real_patches and len(kube.real_patches) == 1  # observe sent none
    record = audit.records[-1]
    assert (record.operation, record.outcome, record.event) == (
        "observe",
        "observed",
        "action.observed",
    )
    assert "images_match=True" in record.reason


def test_observe_still_on_the_bad_image():
    executor, kube, audit = make_executor()
    obs = executor.observe_action(approved())
    assert (obs.applied, obs.current, obs.revision) == (False, False, 2)
    assert obs.images == EXPECTED["from_images"]
    assert not _reconcile_says_succeeded(obs, approved())
    assert kube.patches == [] and len(audit.records) == 1


def test_observe_superseded_by_a_later_deploy():
    executor, kube, _ = make_executor()
    executor.execute(approved(), token())
    later = copy.deepcopy(NEW)
    kube.deployment["spec"]["template"] = later  # someone deployed 1.5.0 again
    kube.deployment["metadata"]["generation"] += 1
    kube._roll(kube.deployment)
    obs = executor.observe_action(approved())
    assert obs.applied and not obs.current
    assert ACTION_ANNOTATION not in later["metadata"]["annotations"]
    assert not _reconcile_says_succeeded(obs, approved())


def test_observe_a_rollout_still_in_progress():
    kube = FakeKube()
    kube.stuck = True
    executor, _, _ = make_executor(kube)
    executor.execute(approved(), token())
    obs = executor.observe_action(approved())
    assert obs.applied and obs.current and not obs.rollout_complete
    assert not _reconcile_says_succeeded(obs, approved())


def test_observe_another_image_is_not_a_match():
    kube = FakeKube(new=template("shoplite:payment-1.6.0", "later"))
    executor, _, _ = make_executor(kube)
    obs = executor.observe_action(approved())
    assert obs.images == {"payment": "shoplite:payment-1.6.0"}
    assert not _reconcile_says_succeeded(obs, approved())


class Missing(FakeKube):
    def get_deployment(self, namespace, name):
        raise K8sError("GET .../deployments/payment: HTTP 404 not found", 404)


@pytest.mark.parametrize(
    ("kube", "code"),
    [
        (Missing(), "deployment_missing"),
        (UnavailableKube("kubeconfig not found"), "kubernetes_error"),
    ],
)
def test_observe_errors_mean_unknown(kube, code):
    audit = FakeAudit()
    executor = Executor(kube, audit, services=SERVICES, now=lambda: NOW)
    with pytest.raises(ObserveError):
        executor.observe_action(approved())
    (record,) = audit.records
    assert (record.operation, record.outcome, record.code, record.event) == (
        "observe",
        "unknown",
        code,
        "action.observed",
    )


@pytest.mark.parametrize(
    "action",
    [approved(target="postgres"), approved(action_id="delete"), approved(id="x"), None],
)
def test_observe_refuses_what_it_does_not_run(action):
    executor, kube, audit = make_executor()
    with pytest.raises(ObserveError):
        executor.observe_action(action)
    assert kube.reads == 0 and audit.records[0].outcome == "unknown"


def test_reconcile_finds_observe_action_in_this_package(monkeypatch):
    """MS's default_observe_action resolves executor.service.observe_action."""
    executor, kube, _ = make_executor()
    executor.execute(approved(), token())
    monkeypatch.setattr("executor.__main__.build_executor", lambda: executor)
    obs = fencing.default_observe_action(approved())
    assert obs.applied and obs.current and obs.images["payment"].endswith("1.4.0")
    assert (
        ACT_1 in kube.deployment["spec"]["template"]["metadata"]["annotations"].values()
    )
