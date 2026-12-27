"""Phase F unit tests for ConfigMap recovery verification (Verifier)."""

from __future__ import annotations

from executor.tests.fakes import ACT_1, NOW, Clock, FakeAudit
from executor.tests.test_verify import FakeProm, FakeReader
from executor.settings import VerifySettings
from executor.verify import Verifier, VerifyRequest


def _configmap_reader(
    *,
    configmap_name: str = "order-config",
    cm_uid: str = "cm-uid-order-1",
    data: dict[str, str] | None = None,
    dep_uid: str = "dep-uid-order-1",
    generation: int = 3,
    available_replicas: int = 2,
    updated_replicas: int = 2,
    replicas: int = 2,
    action_id: str = ACT_1,
    commit_note: str | None = None,
    image: str = "shoplite:order-1.4.0",
) -> FakeReader:
    reader = FakeReader()
    cm_data = (
        data
        if data is not None
        else {"PAYMENT_TIMEOUT_MS": "1500", "LOG_LEVEL": "INFO"}
    )
    commit_val = (
        commit_note
        if commit_note is not None
        else f"restart after ConfigMap revert by RootTrace action {action_id}"
    )
    dep = {
        "metadata": {
            "name": "order",
            "namespace": "shop",
            "uid": dep_uid,
            "generation": generation,
        },
        "spec": {
            "replicas": replicas,
            "template": {
                "metadata": {
                    "annotations": {
                        "roottrace.io/action-id": action_id,
                        "roottrace.io/commit": commit_val,
                        "kubectl.kubernetes.io/restartedAt": "2026-12-27T12:00:05Z",
                    }
                },
                "spec": {"containers": [{"name": "order", "image": image}]},
            },
        },
        "status": {
            "observedGeneration": generation,
            "replicas": replicas,
            "updatedReplicas": updated_replicas,
            "availableReplicas": available_replicas,
        },
    }
    cm = {
        "metadata": {
            "name": configmap_name,
            "namespace": "shop",
            "uid": cm_uid,
            "resourceVersion": "43",
        },
        "data": cm_data,
    }
    orig_list_raw = reader.list_raw
    reader.cm_reads = 0  # type: ignore[attr-defined]
    reader.dep_reads = 0  # type: ignore[attr-defined]
    reader.pod_reads = 0  # type: ignore[attr-defined]

    def list_raw(resource: str, namespace: str | None = None):
        reader.calls += 1
        if resource == "configmaps":
            reader.cm_reads += 1  # type: ignore[attr-defined]
            return [cm], None
        if resource == "deployments":
            reader.dep_reads += 1  # type: ignore[attr-defined]
            return [dep], None
        if resource == "pods":
            reader.pod_reads += 1  # type: ignore[attr-defined]
            return [
                {
                    "metadata": {"name": "order-a", "labels": {"app": "order"}},
                    "spec": {"containers": [{"name": "order", "image": image}]},
                    "status": {"conditions": [{"type": "Ready", "status": "True"}]},
                },
                {
                    "metadata": {"name": "order-b", "labels": {"app": "order"}},
                    "spec": {"containers": [{"name": "order", "image": image}]},
                    "status": {"conditions": [{"type": "Ready", "status": "True"}]},
                },
            ], None
        reader.calls -= 1
        return orig_list_raw(resource, namespace)

    reader.list_raw = list_raw  # type: ignore[method-assign]
    return reader


def _cm_verify_request(**overrides) -> VerifyRequest:
    base = {
        "action_id": ACT_1,
        "incident_id": "INC-0001",
        "deployment": "order",
        "namespace": "shop",
        "executed_at": NOW,
        "execute_outcome": "succeeded",
        "services": ["order", "gateway"],
        "action_type": "revert_configmap",
        "configmap": "order-config",
        "expected_configmap_uid": "cm-uid-order-1",
        "expected_config_values": {"PAYMENT_TIMEOUT_MS": "1500"},
        "expected_deployment_uid": "dep-uid-order-1",
        "expected_deployment_generation": 2,
        "expected_images": {"order": "shoplite:order-1.4.0"},
    }
    base.update(overrides)
    return VerifyRequest(**base)


def _make_verifier(prom: FakeProm, reader: FakeReader, clock: Clock, *, timeout_s: float = 120) -> Verifier:
    return Verifier(
        prom,
        reader,
        FakeAudit(),
        VerifySettings(
            _env_file=None,
            verify_interval_s=30,
            verify_stable_s=60,
            verify_timeout_s=timeout_s,
        ),
        now=clock.now,
        sleep=clock.sleep,
    )


def test_configmap_verify_succeeds_with_unchanged_image_and_restored_values():
    clock = Clock()
    prom = FakeProm(clock)
    reader = _configmap_reader()
    verifier = _make_verifier(prom, reader, clock)
    state = verifier.run(_cm_verify_request())
    assert state.outcome == "verified"
    assert state.hypothesis_status == "confirmed_by_remediation"


def test_configmap_verify_requires_full_stable_window():
    clock = Clock()
    prom = FakeProm(clock)
    # Unhealthy for the first 30s, then healthy for 60s -> must not verify early.
    prom.error = lambda s, t: 0.35 if (s == "order" and t < 60) else 0.0
    reader = _configmap_reader()
    verifier = _make_verifier(prom, reader, clock, timeout_s=180)
    state = verifier.run(_cm_verify_request())
    assert state.outcome == "verified"
    assert (state.finished_at - state.started_at).total_seconds() == 120
    assert [c.healthy for c in state.checks] == [False, False, True, True, True]


def test_configmap_verify_fails_if_configmap_value_drifted_back():
    clock = Clock()
    prom = FakeProm(clock)
    reader = _configmap_reader(data={"PAYMENT_TIMEOUT_MS": "40", "LOG_LEVEL": "INFO"})
    verifier = _make_verifier(prom, reader, clock, timeout_s=60)
    state = verifier.run(_cm_verify_request())
    assert state.outcome == "not_verified"
    assert reader.calls >= 1
    assert any(
        b.kind == "breach" and "drifted" in b.text for b in state.blockers
    )


def test_configmap_verify_fails_on_recreated_configmap_with_identical_values():
    clock = Clock()
    prom = FakeProm(clock)
    reader = _configmap_reader(
        cm_uid="cm-uid-order-recreated",
        data={"PAYMENT_TIMEOUT_MS": "1500", "LOG_LEVEL": "INFO"},
    )
    verifier = _make_verifier(prom, reader, clock, timeout_s=60)
    state = verifier.run(_cm_verify_request())
    assert state.outcome == "not_verified"
    assert reader.calls >= 1
    assert any(
        b.kind == "breach" and "ConfigMap order-config UID mismatch" in b.text
        for b in state.blockers
    )


def test_configmap_verify_fails_on_recreated_deployment():
    clock = Clock()
    prom = FakeProm(clock)
    reader = _configmap_reader(dep_uid="dep-uid-order-recreated")
    verifier = _make_verifier(prom, reader, clock, timeout_s=60)
    state = verifier.run(_cm_verify_request())
    assert state.outcome == "not_verified"
    assert reader.calls >= 1
    assert any(
        b.kind == "breach" and "Deployment UID mismatch" in b.text
        for b in state.blockers
    )


def test_configmap_verify_fails_on_unrelated_later_rollout_retaining_action_annotation():
    clock = Clock()
    prom = FakeProm(clock)
    # Deployment carries our action_id annotation, but commit/image/generation show an unrelated later rollout.
    reader = _configmap_reader(
        generation=4,
        action_id=ACT_1,
        commit_note="unrelated developer release 1.5.0",
        image="shoplite:order-1.5.0",
    )
    verifier = _make_verifier(prom, reader, clock, timeout_s=60)
    state = verifier.run(_cm_verify_request())
    assert state.outcome == "not_verified"
    assert reader.calls >= 1
    assert any(
        b.kind == "breach" and "restart attribution" in b.text
        for b in state.blockers
    )


def test_configmap_verify_fails_when_restart_incomplete():
    clock = Clock()
    prom = FakeProm(clock)
    incomplete_reader = _configmap_reader(available_replicas=0)
    state_inc = _make_verifier(prom, incomplete_reader, clock, timeout_s=60).run(
        _cm_verify_request()
    )
    assert state_inc.outcome == "not_verified"
    assert incomplete_reader.calls >= 1
    assert incomplete_reader.dep_reads >= 1  # type: ignore[attr-defined]
    assert any(
        b.kind == "breach" and "rollout state" in b.text
        for b in state_inc.blockers
    )


def test_configmap_verify_fails_when_telemetry_unhealthy():
    clock = Clock()
    bad_prom = FakeProm(clock)
    bad_prom.error = lambda s, t: 0.40 if s == "order" else 0.0
    healthy_reader = _configmap_reader()
    state_bad = _make_verifier(bad_prom, healthy_reader, clock, timeout_s=60).run(
        _cm_verify_request()
    )
    assert state_bad.outcome == "not_verified"
    assert healthy_reader.calls >= 1
    assert any(b.kind == "breach" and "5xx" in b.text for b in state_bad.blockers)


def test_configmap_verify_start_and_check_interface_matches_verify_job():
    clock = Clock()
    prom = FakeProm(clock)
    reader = _configmap_reader()
    verifier = _make_verifier(prom, reader, clock, timeout_s=120)
    state = verifier.start(_cm_verify_request())
    assert state.outcome is None
    while state.outcome is None:
        state = verifier.check(state)
        clock.t += 30
    assert state.outcome == "verified"


def test_configmap_verify_fails_when_subsequent_rollout_retains_all_three_annotations():
    # Subsequent unrelated rollout retains ALL THREE annotations (action-id, commit, identical restartedAt)
    # while advancing generation=4 / revision=4 and changing spec/image -> must NOT verify.
    clock = Clock()
    prom = FakeProm(clock)
    reader = _configmap_reader(
        generation=4,
        action_id=ACT_1,
        commit_note=None,  # keeps exact restart_commit_note(ACT_1)
        image="shoplite:order-1.4.0",  # even if image wasn't changed (e.g. env/spec tweak)
    )
    req = _cm_verify_request(
        expected_deployment_generation=2,
        expected_deployment_revision=2,
        expected_restarted_at="2026-12-27T12:00:05Z",
    )
    state = _make_verifier(prom, reader, clock, timeout_s=60).run(req)
    assert state.outcome == "not_verified"
    assert reader.calls >= 1
    assert any(
        b.kind == "breach" and "generation 4 does not match expected restart generation 3" in b.text
        for b in state.blockers
    )
    assert any(
        b.kind == "breach" and "revision" in b.text
        for b in state.blockers
    )


def test_configmap_verify_fails_when_restarted_at_or_image_diverges_with_all_annotations():
    clock = Clock()
    prom = FakeProm(clock)
    reader = _configmap_reader(
        generation=3,
        action_id=ACT_1,
        commit_note=None,
        image="shoplite:order-9.9.9",
    )
    req = _cm_verify_request(
        expected_deployment_generation=2,
        expected_restarted_at="2026-12-27T12:00:06Z",  # differs from deployment's 12:00:05Z
        expected_images={"order": "shoplite:order-1.4.0"},
    )
    state = _make_verifier(prom, reader, clock, timeout_s=60).run(req)
    assert state.outcome == "not_verified"
    assert reader.calls >= 1
    assert any(
        b.kind == "breach" and "restart attribution" in b.text
        for b in state.blockers
    )
    assert any(
        b.kind == "breach" and "Ready" in b.text
        for b in state.blockers
    )
