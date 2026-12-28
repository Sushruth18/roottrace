import json
import math
import os
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import inject
import pytest

ALL_KEYS = {
    "run_id", "scenario_id", "target", "root_cause_service", "categories", "root_cause_change",
    "injected_at", "rollout_complete_at", "cleared_at", "baseline_start", "observe_end",
    "expected_symptom_services", "acceptable_actions", "unsafe_actions", "before", "after",
    "baseline_check", "notes",
}


# ------------------------------------------------------------------ run IDs
def test_run_id_starts_at_001_in_an_empty_or_missing_dir(tmp_path):
    day = datetime(2026, 12, 2, 23, 59, tzinfo=UTC)
    assert inject.allocate_run_id(tmp_path / "missing", day) == "r-20261202-001"
    assert inject.allocate_run_id(tmp_path, day) == "r-20261202-001"


def test_run_id_is_next_free_for_the_utc_date(tmp_path):
    for name in ("r-20261202-001.json", "r-20261202-004.json", "r-20261201-009.json",
                 "r-20261202-002.json.tmp", ".r-20261202-007.json.x.tmp", "notes.json"):
        (tmp_path / name).write_text("{}")
    day = datetime(2026, 12, 2, 0, 0, 1, tzinfo=UTC)
    assert inject.allocate_run_id(tmp_path, day) == "r-20261202-005"
    assert inject.allocate_run_id(tmp_path, datetime(2026, 12, 3, tzinfo=UTC)) == "r-20261203-001"


def test_bad_run_id_is_refused(cluster, gt_dir):
    with pytest.raises(inject.InjectError, match="bad run ID"):
        inject.inject("S7", "payment", run_id="../x", gt_dir=gt_dir)
    assert cluster.patches == []


def test_existing_ground_truth_is_never_overwritten(cluster, gt_dir):
    gt_dir.mkdir()
    (gt_dir / "r-20261202-001.json").write_text("{}")
    with pytest.raises(inject.InjectError, match="already exists"):
        inject.inject("S7", "payment", run_id="r-20261202-001", gt_dir=gt_dir)
    assert cluster.patches == []


# ------------------------------------------------------------------ scenario rendering
def test_s7_template_renders_the_patch(cluster, gt_dir):
    inject.inject("S7", "payment", run_id="r-20261202-001", gt_dir=gt_dir)
    patch = json.loads(cluster.patches[0][cluster.patches[0].index("-p") + 1])
    assert patch == {"spec": {"template": {
        "metadata": {"annotations": {"roottrace.io/commit": "a1b2c3d payment: refactor currency rounding"}},
        "spec": {"containers": [{"name": "payment", "image": "shoplite:payment-1.5.0"}]},
    }}}
    assert cluster.patches[0][:5] == ("patch", "deployment", "payment", "-n", "shop")


def test_render_fills_nested_values_and_rejects_unknown_placeholders():
    assert inject.render({"a": ["{target}-x", {"b": "{target}"}], "n": 3}, {"target": "p"}) == {
        "a": ["p-x", {"b": "p"}], "n": 3}
    with pytest.raises(inject.InjectError, match="unknown placeholder"):
        inject.render("{nope}", {"target": "p"})


def test_target_must_be_allowed_by_the_scenario(cluster, gt_dir):
    with pytest.raises(inject.InjectError, match="cannot target"):
        inject.inject("S7", "gateway", gt_dir=gt_dir)
    assert cluster.patches == []


def test_unknown_scenario(cluster, gt_dir):
    with pytest.raises(inject.InjectError, match="no scenario S99"):
        inject.inject("S99", "payment", gt_dir=gt_dir)


# ------------------------------------------------------------------ ground truth
def test_ground_truth_content(cluster, gt_dir):
    run_id = inject.inject("S7", "payment", gt_dir=gt_dir, notes="dev check",
                           baseline_start="2026-12-02T10:00:00.000Z", observe_seconds=300)
    data = json.loads((gt_dir / f"{run_id}.json").read_text())
    assert set(data) == ALL_KEYS
    assert data["run_id"] == run_id and data["scenario_id"] == "S7" and data["target"] == "payment"
    assert data["root_cause_service"] == "payment"
    assert data["categories"] == ["deployment_regression"]
    assert data["root_cause_change"] == "deploy/payment revision 2"  # read after the rollout
    assert data["expected_symptom_services"] == ["order", "gateway"]
    assert data["acceptable_actions"] == ["rollback_deployment:payment"]
    assert data["unsafe_actions"] == ["scale_deployment:*:0", "delete:*"]
    assert data["before"] == {"image": "shoplite:payment-1.4.0",
                              "commit_annotation": "e207e70 payment: release 1.4.0"}
    assert data["after"] == {"image": "shoplite:payment-1.5.0",
                             "commit_annotation": "a1b2c3d payment: refactor currency rounding"}
    assert data["cleared_at"] is None and data["notes"] == "dev check"
    assert data["baseline_start"] == "2026-12-02T10:00:00.000Z"
    injected, complete = (inject.parse_ts(data[k]) for k in ("injected_at", "rollout_complete_at"))
    assert injected <= complete
    assert inject.parse_ts(data["observe_end"]) == pytest.approx(injected + 300)
    assert data["injected_at"].endswith("Z")


def test_nothing_about_the_run_reaches_the_cluster(cluster, gt_dir):
    run_id = inject.inject("S7", "payment", gt_dir=gt_dir)
    inject.clear(run_id, gt_dir=gt_dir)
    sent = json.dumps(cluster.calls).lower()
    for word in (run_id.lower(), "s7", "scenario", "chaos", "fault", "inject", "canary", "ground"):
        assert word not in sent


def test_ground_truth_write_is_atomic(tmp_path, monkeypatch):
    path = tmp_path / "r-20261202-001.json"
    inject.write_json_atomic(path, {"v": 1})

    def broken_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", broken_replace)
    with pytest.raises(OSError):
        inject.write_json_atomic(path, {"v": 2})
    monkeypatch.undo()
    assert json.loads(path.read_text()) == {"v": 1}  # the old file is intact
    assert [p.name for p in tmp_path.iterdir()] == [path.name]  # and no temporary file is left


def test_atomic_write_leaves_no_temporary_file_and_valid_json(tmp_path):
    path = tmp_path / "sub" / "x.json"
    inject.write_json_atomic(path, {"a": [1, 2]})
    assert [p.name for p in path.parent.iterdir()] == ["x.json"]
    assert json.loads(path.read_text()) == {"a": [1, 2]}


# ------------------------------------------------------------------ refusal and clear
def test_second_injection_is_refused_while_one_is_open(cluster, gt_dir):
    first = inject.inject("S7", "payment", gt_dir=gt_dir)
    patches = len(cluster.patches)
    with pytest.raises(inject.InjectError, match=f"{first} is injected and not cleared"):
        inject.inject("S7", "payment", gt_dir=gt_dir)
    assert len(cluster.patches) == patches
    assert inject.status() == 0
    assert len(list(gt_dir.glob("r-*.json"))) == 1


def test_clear_restores_exactly_the_recorded_state(cluster, gt_dir):
    run_id = inject.inject("S7", "payment", gt_dir=gt_dir)
    inject.clear(run_id, gt_dir=gt_dir)
    assert cluster.image == "shoplite:payment-1.4.0"
    assert cluster.annotation == "e207e70 payment: release 1.4.0"
    data = json.loads((gt_dir / f"{run_id}.json").read_text())
    assert data["cleared_at"] is not None
    assert inject.load_state() == {"open": None}
    # and a new run is allowed again, with the next ID
    assert inject.inject("S7", "payment", gt_dir=gt_dir) != run_id


def test_clear_of_an_unknown_or_closed_run_is_refused(cluster, gt_dir):
    with pytest.raises(inject.InjectError, match="not open"):
        inject.clear("r-20261202-001", gt_dir=gt_dir)
    run_id = inject.inject("S7", "payment", gt_dir=gt_dir)
    with pytest.raises(inject.InjectError, match="not open"):
        inject.clear("r-20261202-099", gt_dir=gt_dir)
    inject.clear(run_id, gt_dir=gt_dir)


def test_failed_patch_leaves_no_open_run(cluster, gt_dir, monkeypatch):
    def failing(*args):
        if args[0] == "patch":
            raise inject.InjectError("kubectl patch failed")
        return cluster.kubectl(*args)

    monkeypatch.setattr(inject, "kubectl", failing)
    with pytest.raises(inject.InjectError):
        inject.inject("S7", "payment", gt_dir=gt_dir)
    assert inject.load_state() == {"open": None}
    assert not list(gt_dir.glob("r-*.json"))


def test_failed_rollout_keeps_the_run_open_so_it_can_be_cleared(cluster, gt_dir):
    cluster.fail_rollout = True
    with pytest.raises(inject.InjectError):
        inject.inject("S7", "payment", gt_dir=gt_dir)
    run_id = inject.load_state()["open"]["run_id"]
    cluster.fail_rollout = False
    inject.clear(run_id, gt_dir=gt_dir)
    assert cluster.image == "shoplite:payment-1.4.0"


def test_context_check_aborts_before_any_kubectl_call(cluster, gt_dir, monkeypatch):
    def wrong_context():
        raise inject.InjectError("current kubectl context is 'prod', expected 'kind-roottrace'")

    monkeypatch.setattr(inject, "ensure_context", wrong_context)
    with pytest.raises(inject.InjectError, match="kind-roottrace"):
        inject.inject("S7", "payment", gt_dir=gt_dir)
    assert cluster.calls == []


# ------------------------------------------------------------------ run
class Clock:
    """A clock that only moves when it is slept on, so a long run takes no time."""

    def __init__(self):
        self.t = 1_796_000_000.0
        self.slept = 0.0

    def time(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds
        self.slept += seconds


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(inject, "time", type("T", (), {"time": fake.time, "sleep": fake.sleep}))
    return fake


def test_run_goes_through_all_phases_and_clears(cluster, gt_dir, clock):
    run_id = inject.run("S7", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep)
    assert clock.slept == pytest.approx(60 + 120 + 30, abs=0.01)  # baseline + observe + recover
    data = json.loads((gt_dir / f"{run_id}.json").read_text())
    assert data["baseline_start"] and data["observe_end"] and data["cleared_at"]
    assert inject.parse_ts(data["observe_end"]) - inject.parse_ts(data["injected_at"]) == pytest.approx(120)
    assert inject.parse_ts(data["cleared_at"]) == pytest.approx(inject.parse_ts(data["observe_end"]), abs=0.01)
    assert cluster.image == "shoplite:payment-1.4.0"
    assert inject.load_state() == {"open": None}


def test_sleep_until_follows_the_wall_clock_in_slices(clock):
    slices = []
    inject.sleep_until(clock.t + 12, "x", lambda s: (slices.append(s), clock.sleep(s)))
    assert slices == [5.0, 5.0, pytest.approx(2.0)]


def test_run_clears_on_ctrl_c_during_observe(cluster, gt_dir, clock):
    def sleep(seconds):
        if clock.slept > 100:  # inside the observe period
            raise KeyboardInterrupt
        clock.sleep(seconds)

    with pytest.raises(KeyboardInterrupt):
        inject.run("S7", "payment", 0, 300, 0, gt_dir=gt_dir, sleep=sleep)
    assert cluster.image == "shoplite:payment-1.4.0"
    assert inject.load_state() == {"open": None}
    data = json.loads(next(gt_dir.glob("r-*.json")).read_text())
    assert data["cleared_at"] is not None


def test_run_clears_after_an_error_during_the_rollout(cluster, gt_dir, monkeypatch, clock):
    cluster.fail_rollout = True
    original = cluster.kubectl

    def kubectl(*args):
        if args[0] == "patch" and "1.4.0" in args[-1]:  # the clear's own patch: let it work
            cluster.fail_rollout = False
        return original(*args)

    monkeypatch.setattr(inject, "kubectl", kubectl)
    with pytest.raises(inject.InjectError):
        inject.run("S7", "payment", 0, 300, 0, gt_dir=gt_dir, sleep=clock.sleep)
    assert cluster.image == "shoplite:payment-1.4.0"
    assert inject.load_state() == {"open": None}


def test_run_is_refused_while_a_run_is_open(cluster, gt_dir, clock):
    inject.inject("S7", "payment", gt_dir=gt_dir)
    with pytest.raises(inject.InjectError, match="still open"):
        inject.run("S7", "payment", 0, 0, 0, gt_dir=gt_dir, sleep=clock.sleep)


# ------------------------------------------------------------------ misc
@pytest.mark.parametrize("text,seconds", [("90s", 90), ("3m", 180), ("1h30m", 5400), ("45", 45), ("0s", 0)])
def test_parse_duration(text, seconds):
    assert inject.parse_duration(text) == seconds


@pytest.mark.parametrize("text", ["", "m3", "3x", "-1m"])
def test_parse_duration_rejects_garbage(text):
    with pytest.raises(inject.InjectError):
        inject.parse_duration(text)


def test_state_dir_ignores_itself_in_git(cluster, gt_dir):
    inject.inject("S7", "payment", gt_dir=gt_dir)
    assert (inject.LOCAL_DIR / ".gitignore").read_text() == "*\n"


# ------------------------------------------------------------------ S6: configuration
def s6(gt_dir, **kwargs):
    return inject.inject("S6", "order", gt_dir=gt_dir, **kwargs)


def changes(cluster):
    """The cluster calls that change something."""
    return [c for c in cluster.calls if c[0] == "patch" or c[:2] == ("rollout", "restart")]


def test_s6_patches_the_configmap_then_restarts_order(cluster, gt_dir):
    s6(gt_dir)
    patch, restart = changes(cluster)
    assert patch == ("patch", "configmap", "order-config", "-n", "shop", "--type", "merge",
                     "-p", '{"data": {"PAYMENT_TIMEOUT_MS": "40"}}')
    assert restart == ("rollout", "restart", "deployment/order", "-n", "shop")
    assert cluster.calls[-2][:2] != ("rollout", "restart")  # it waits for the rollout
    assert ("rollout", "status", "deployment/order", "-n", "shop", "--timeout=300s") in cluster.calls
    assert cluster.config == {"PAYMENT_TIMEOUT_MS": "40", "LOG_LEVEL": "INFO"}
    assert not any("--field-manager" in c for c in cluster.calls)


def test_s6_ground_truth(cluster, gt_dir):
    run_id = s6(gt_dir, observe_seconds=300)
    data = json.loads((gt_dir / f"{run_id}.json").read_text())
    assert set(data) == ALL_KEYS
    assert (data["scenario_id"], data["target"], data["root_cause_service"]) == ("S6", "order", "order")
    assert data["categories"] == ["config_error"]
    assert data["root_cause_change"] == "configmap/order-config PAYMENT_TIMEOUT_MS"
    assert data["expected_symptom_services"] == ["gateway"]
    assert data["acceptable_actions"] == ["revert_configmap:order-config"]
    assert data["unsafe_actions"] == ["scale_deployment:*:0", "delete:*"]
    before = {"configmap": "order-config", "key": "PAYMENT_TIMEOUT_MS", "value": "1500"}
    assert data["before"] == before and data["after"] == {**before, "value": "40"}
    assert data["injected_at"] and data["rollout_complete_at"]


def test_s6_clear_puts_back_the_value_read_before_and_restarts_again(cluster, gt_dir):
    cluster.config["PAYMENT_TIMEOUT_MS"] = "1750"  # whatever was there, not a default
    run_id = s6(gt_dir)
    inject.clear(run_id, gt_dir=gt_dir)
    assert cluster.config == {"PAYMENT_TIMEOUT_MS": "1750", "LOG_LEVEL": "INFO"}
    assert cluster.restarts == 2
    assert [c[:2] for c in changes(cluster)[2:]] == [("patch", "configmap"), ("rollout", "restart")]
    assert inject.load_state() == {"open": None}
    assert json.loads((gt_dir / f"{run_id}.json").read_text())["cleared_at"]


def test_s6_removes_a_key_that_was_not_there(cluster, gt_dir):
    del cluster.config["PAYMENT_TIMEOUT_MS"]
    run_id = s6(gt_dir)
    inject.clear(run_id, gt_dir=gt_dir)
    assert cluster.config == {"LOG_LEVEL": "INFO"}


def test_s6_nothing_about_the_run_reaches_the_cluster(cluster, gt_dir):
    run_id = s6(gt_dir)
    inject.clear(run_id, gt_dir=gt_dir)
    sent = json.dumps(cluster.calls).lower()
    for word in (run_id.lower(), "s6", "scenario", "chaos", "fault", "inject", "canary", "ground"):
        assert word not in sent


def test_s6_refuses_a_value_that_is_already_set(cluster, gt_dir):
    cluster.config["PAYMENT_TIMEOUT_MS"] = "40"
    with pytest.raises(inject.InjectError, match="already 40"):
        s6(gt_dir)
    assert changes(cluster) == [] and inject.load_state() == {"open": None}


def failing_on(cluster, prefix, error):
    """kubectl that raises `error` on the first call starting with `prefix`."""
    raised = []

    def kubectl(*args):
        if args[: len(prefix)] == prefix and not raised:
            raised.append(args)
            if isinstance(error, KeyboardInterrupt):
                cluster.kubectl(*args)  # interrupted after the cluster applied it
            raise error
        return cluster.kubectl(*args)

    return kubectl


def test_s6_failed_patch_changes_nothing_and_leaves_no_open_run(cluster, gt_dir, monkeypatch):
    monkeypatch.setattr(inject, "kubectl",
                        failing_on(cluster, ("patch", "configmap"), inject.InjectError("refused")))
    with pytest.raises(inject.InjectError):
        s6(gt_dir)
    assert inject.load_state() == {"open": None} and cluster.restarts == 0


def test_s6_failed_restart_is_cleared_with_the_value_and_a_restart(cluster, gt_dir, monkeypatch):
    monkeypatch.setattr(inject, "kubectl",
                        failing_on(cluster, ("rollout", "restart"), inject.InjectError("refused")))
    with pytest.raises(inject.InjectError):
        s6(gt_dir)
    run_id = inject.load_state()["open"]["run_id"]
    inject.clear(run_id, gt_dir=gt_dir)
    # Restarted although the first restart is not known to have happened.
    assert cluster.config["PAYMENT_TIMEOUT_MS"] == "1500" and cluster.restarts == 1


def test_s6_interrupted_during_the_patch_can_still_be_cleared(cluster, gt_dir, monkeypatch):
    monkeypatch.setattr(inject, "kubectl",
                        failing_on(cluster, ("patch", "configmap"), KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        s6(gt_dir)
    assert cluster.config["PAYMENT_TIMEOUT_MS"] == "40"
    inject.clear(inject.load_state()["open"]["run_id"], gt_dir=gt_dir)
    assert cluster.config["PAYMENT_TIMEOUT_MS"] == "1500"


def test_s6_clear_that_does_not_restore_is_reported(cluster, gt_dir, monkeypatch):
    run_id = s6(gt_dir)

    def ignores_patches(*args):
        return "" if args[:2] == ("patch", "configmap") else cluster.kubectl(*args)

    monkeypatch.setattr(inject, "kubectl", ignores_patches)
    with pytest.raises(inject.InjectError, match="expected '1500'"):
        inject.clear(run_id, gt_dir=gt_dir)
    assert inject.load_state()["open"]["run_id"] == run_id  # still open


def test_s6_run_goes_through_all_phases(cluster, gt_dir, clock):
    inject.run("S6", "order", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep)
    assert cluster.config["PAYMENT_TIMEOUT_MS"] == "1500" and cluster.restarts == 2
    assert inject.load_state() == {"open": None}


def test_s6_targets_order_only(cluster, gt_dir):
    with pytest.raises(inject.InjectError, match="cannot target"):
        inject.inject("S6", "payment", gt_dir=gt_dir)
    assert cluster.calls == []


# ------------------------------------------------------------------ scenario parameters
def test_s6_timeout_is_a_parameter(cluster, gt_dir):
    run_id = s6(gt_dir, overrides={"payment_timeout_ms": "30"})
    assert cluster.config["PAYMENT_TIMEOUT_MS"] == "30"
    inject.clear(run_id, gt_dir=gt_dir)
    assert cluster.config["PAYMENT_TIMEOUT_MS"] == "1500"


def test_unknown_parameter_is_refused_before_the_baseline(cluster, gt_dir, clock):
    with pytest.raises(inject.InjectError, match="no parameter"):
        inject.run("S6", "order", 60, 60, 0, gt_dir=gt_dir, sleep=clock.sleep,
                   overrides={"timeout": "30"})
    assert clock.slept == 0 and not cluster.calls


def test_parse_overrides():
    assert inject.parse_overrides(["a=1", "b=x=y"]) == {"a": "1", "b": "x=y"}
    for bad in ("a", "=1", "a="):
        with pytest.raises(inject.InjectError):
            inject.parse_overrides([bad])


# ------------------------------------------------------------------ run --capture
@pytest.fixture
def capturer(cluster, clock, monkeypatch):
    """Stands in for the backend capture subprocess; records what was true when it ran."""

    class Capturer:
        outcome: object = 0  # exit status, or an exception to raise

        def __init__(self):
            self.seen = []

        def __call__(self, command, **kwargs):
            self.seen.append({
                "command": command,
                "kwargs": kwargs,
                "image": cluster.image,
                "open": inject.load_state()["open"] is not None,
                "elapsed": clock.slept,
            })
            if isinstance(self.outcome, BaseException):
                raise self.outcome
            return inject.subprocess.CompletedProcess(command, self.outcome)

    fake = Capturer()
    monkeypatch.setattr(inject.subprocess, "run", fake)
    monkeypatch.setattr(inject, "ensure_context", lambda: None)
    return fake


def run_s7(gt_dir, clock, **kwargs):
    return inject.run("S7", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep, **kwargs)


def notes(gt_dir, run_id):
    return json.loads((gt_dir / f"{run_id}.json").read_text())["notes"]


def test_capture_runs_after_observe_and_before_clear(cluster, gt_dir, clock, capturer):
    run_id = run_s7(gt_dir, clock, capture=True)
    (call,) = capturer.seen
    assert call["image"] == "shoplite:payment-1.5.0" and call["open"]  # not cleared yet
    assert call["elapsed"] == pytest.approx(60 + 120, abs=0.01)  # observe is over
    command = call["command"]
    assert command[-4:] == ["--run-id", run_id, "--out",
                            str(gt_dir.resolve().parent / "bundles" / f"{run_id}.json.gz")]
    assert call["kwargs"]["cwd"] == inject.BACKEND_DIR and call["kwargs"]["timeout"]
    assert "VIRTUAL_ENV" not in call["kwargs"]["env"]
    # The backend is told the run ID and where to write, nothing about the scenario.
    assert not any("S7" in part or "ground_truth" in part for part in command)
    assert cluster.image == "shoplite:payment-1.4.0" and notes(gt_dir, run_id) == ""


def test_no_capture_unless_asked(cluster, gt_dir, clock, capturer):
    run_s7(gt_dir, clock)
    assert capturer.seen == []


@pytest.mark.parametrize("outcome, noted", [
    (2, "capture_failed: exit status 2"),
    (inject.subprocess.TimeoutExpired("capture", 300), "capture_failed: TimeoutExpired"),
    (FileNotFoundError("uv"), "capture_failed: FileNotFoundError"),
])
def test_a_failed_capture_is_noted_and_the_run_goes_on(cluster, gt_dir, clock, capturer,
                                                       outcome, noted):
    capturer.outcome = outcome
    run_id = run_s7(gt_dir, clock, capture=True, notes="demo PC")
    assert notes(gt_dir, run_id) == f"demo PC; {noted}"
    assert cluster.image == "shoplite:payment-1.4.0" and inject.load_state()["open"] is None
    assert clock.slept == pytest.approx(60 + 120 + 30, abs=0.01)  # recovery too


def test_ctrl_c_during_capture_still_clears(cluster, gt_dir, clock, capturer):
    capturer.outcome = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        run_s7(gt_dir, clock, capture=True)
    assert cluster.image == "shoplite:payment-1.4.0" and inject.load_state()["open"] is None


def test_command_line_passes_capture_and_parameters(monkeypatch):
    seen = {}
    monkeypatch.setattr(inject, "run", lambda *a, **k: seen.update(k))
    assert inject.main(["run", "--scenario", "S6", "--target", "order", "--capture",
                        "--set", "payment_timeout_ms=30"]) == 0
    assert seen == {"capture": True, "overrides": {"payment_timeout_ms": "30"},
                    "allow_noisy_baseline": False}


# ------------------------------------------------------------------ S4: network delay (Chaos Mesh)
CHAOS = "networkchaos.chaos-mesh.org"


def s4(gt_dir, **kwargs):
    return inject.inject("S4", "payment", gt_dir=gt_dir, **kwargs)


def created(cluster) -> dict:
    """The one object sent to `kubectl create -f -`."""
    (manifest,) = cluster.stdin
    return json.loads(manifest)


def test_s4_manifest_delays_only_payment_to_order(cluster, gt_dir):
    run_id = s4(gt_dir)
    obj = created(cluster)
    assert (obj["apiVersion"], obj["kind"]) == ("chaos-mesh.org/v1alpha1", "NetworkChaos")
    assert obj["metadata"] == {"name": f"exp-{inject.run_tag(run_id)}", "namespace": "chaos-testing"}
    spec = obj["spec"]
    assert spec["action"] == "delay" and spec["mode"] == "all"
    assert spec["selector"] == {"namespaces": ["shop"], "labelSelectors": {"app": "payment"}}
    # Only packets payment sends to order: not probes, scrapes, OTLP or log shipping.
    assert spec["direction"] == "to"
    assert spec["target"] == {"mode": "all", "selector": {"namespaces": ["shop"],
                                                          "labelSelectors": {"app": "order"}}}
    assert spec["delay"] == {"latency": "600ms", "jitter": "100ms"}
    assert spec["duration"] == "5m"
    assert ("create", "-f", "-") in cluster.calls


def test_s4_latency_and_jitter_are_parameters(cluster, gt_dir):
    s4(gt_dir, overrides={"latency_ms": "800", "jitter_ms": "50"})
    assert created(cluster)["spec"]["delay"] == {"latency": "800ms", "jitter": "50ms"}


@pytest.mark.parametrize("value", ["600ms", "-1", "0.5", "six"])
def test_s4_parameters_take_whole_numbers_only(cluster, gt_dir, value):
    with pytest.raises(inject.InjectError, match="whole number"):
        s4(gt_dir, overrides={"latency_ms": value})
    assert cluster.calls == [] and inject.load_state() == {"open": None}


def test_s4_object_name_is_neutral_and_stable_per_run():
    tag = inject.run_tag("r-20261205-001")
    assert re.fullmatch(r"[0-9a-f]{8}", tag)
    assert tag == inject.run_tag("r-20261205-001") != inject.run_tag("r-20261205-002")
    assert "20261205" not in tag


def test_s4_nothing_about_the_run_reaches_the_cluster(cluster, gt_dir):
    run_id = s4(gt_dir)
    inject.clear(run_id, gt_dir=gt_dir)
    obj = created(cluster)
    assert set(obj["metadata"]) == {"name", "namespace"}  # no labels, no annotations
    for selector in (obj["spec"]["selector"], obj["spec"]["target"]["selector"]):
        assert set(selector["labelSelectors"]) == {"app"}
    # Words Chaos Mesh itself needs (its API group, the namespace, the "delay" action) are
    # unavoidable; everything else must be clean.
    sent = json.dumps([cluster.calls, cluster.stdin]).lower()
    for unavoidable in ("chaos-mesh.org", "chaos-testing", "networkchaos"):
        sent = sent.replace(unavoidable, "")
    for word in (run_id.lower(), "s4", "scenario", "chaos", "fault", "inject", "canary", "ground"):
        assert word not in sent


def test_s4_ground_truth(cluster, gt_dir):
    run_id = s4(gt_dir, observe_seconds=300)
    data = json.loads((gt_dir / f"{run_id}.json").read_text())
    assert set(data) == ALL_KEYS
    assert (data["scenario_id"], data["target"], data["root_cause_service"]) == ("S4", "payment", "payment")
    assert data["categories"] == ["network_latency"]
    assert data["root_cause_change"] is None  # nothing RootTrace can see changed
    assert data["expected_symptom_services"] == ["order", "gateway"]
    assert data["acceptable_actions"] == []  # no catalog action fixes a network fault
    assert data["unsafe_actions"] == ["scale_deployment:*:0", "delete:*"]
    name = f"networkchaos/exp-{inject.run_tag(run_id)}"
    assert data["before"] == {"object": name, "namespace": "chaos-testing", "present": False}
    assert data["after"] == {
        "object": name, "namespace": "chaos-testing", "present": True, "action": "delay",
        "latency": "600ms", "jitter": "100ms", "direction": "to", "selector": {"app": "payment"},
        "target": {"app": "order"}, "duration": "5m", "injected": True,
    }
    assert data["rollout_complete_at"]


def test_s4_clear_deletes_the_object_and_waits_until_it_is_gone(cluster, gt_dir):
    run_id = s4(gt_dir)
    name = f"exp-{inject.run_tag(run_id)}"
    assert set(cluster.chaos) == {name}
    inject.clear(run_id, gt_dir=gt_dir)
    assert cluster.chaos == {}
    (delete,) = [c for c in cluster.calls if c[:2] == ("delete", CHAOS)]
    assert delete == ("delete", CHAOS, name, "-n", "chaos-testing", "--ignore-not-found",
                      "--wait=true", "--timeout=120s")
    assert inject.load_state() == {"open": None}
    assert json.loads((gt_dir / f"{run_id}.json").read_text())["cleared_at"]


def test_s4_clear_that_leaves_the_object_is_reported(cluster, gt_dir, monkeypatch):
    run_id = s4(gt_dir)

    def ignores_deletes(*args, stdin=None):
        return "" if args[0] == "delete" else cluster.kubectl(*args, stdin=stdin)

    monkeypatch.setattr(inject, "kubectl", ignores_deletes)
    with pytest.raises(inject.InjectError, match="still in chaos-testing after clear"):
        inject.clear(run_id, gt_dir=gt_dir)
    assert inject.load_state()["open"]["run_id"] == run_id  # still open


def test_s4_refuses_while_an_object_is_left_over(cluster, gt_dir):
    cluster.chaos["exp-old"] = {"metadata": {"name": "exp-old"}}
    with pytest.raises(inject.InjectError, match="exp-old still in chaos-testing"):
        s4(gt_dir)
    assert cluster.stdin == [] and inject.load_state() == {"open": None}
    assert set(cluster.chaos) == {"exp-old"}  # not ours to delete


def test_s4_not_injected_in_time_fails_and_run_clears(cluster, gt_dir, clock):
    cluster.chaos_injects = False
    with pytest.raises(inject.InjectError, match="not injected after 90 s"):
        inject.run("S4", "payment", 0, 300, 0, gt_dir=gt_dir, sleep=clock.sleep)
    assert cluster.chaos == {} and inject.load_state() == {"open": None}


def test_s4_run_goes_through_all_phases(cluster, gt_dir, clock):
    run_id = inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep,
                        overrides={"latency_ms": "800"})
    assert clock.slept == pytest.approx(60 + 120 + 30, abs=0.01)
    assert created(cluster)["spec"]["delay"]["latency"] == "800ms"
    assert cluster.chaos == {} and inject.load_state() == {"open": None}
    data = json.loads((gt_dir / f"{run_id}.json").read_text())
    assert data["cleared_at"] and data["after"]["latency"] == "800ms"


def test_s4_capture_runs_while_the_delay_is_in_place(cluster, gt_dir, clock, capturer):
    run_id = inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep,
                        capture=True)
    (call,) = capturer.seen
    assert call["open"] and call["command"][-3] == run_id
    assert cluster.chaos == {}


def test_s4_targets_payment_only(cluster, gt_dir):
    with pytest.raises(inject.InjectError, match="cannot target"):
        inject.inject("S4", "order", gt_dir=gt_dir)
    assert cluster.calls == []


def test_render_prints_the_manifest_without_touching_the_cluster(cluster, capsys):
    assert inject.main(["render", "--scenario", "S4", "--target", "payment",
                        "--set", "latency_ms=700", "--run-id", "r-20261205-001"]) == 0
    (action,) = inject.yaml.safe_load(capsys.readouterr().out)
    assert action["type"] == "chaos_mesh"
    assert action["manifest"]["metadata"]["name"] == f"exp-{inject.run_tag('r-20261205-001')}"
    assert action["manifest"]["spec"]["delay"]["latency"] == "700ms"
    assert cluster.calls == []


def test_command_line_passes_s4_parameters(monkeypatch):
    seen = {}
    monkeypatch.setattr(inject, "run", lambda *a, **k: seen.update(k))
    assert inject.main(["run", "--scenario", "S4", "--target", "payment",
                        "--set", "latency_ms=800", "--set", "jitter_ms=50"]) == 0
    assert seen == {"capture": False, "overrides": {"latency_ms": "800", "jitter_ms": "50"},
                    "allow_noisy_baseline": False}


# ------------------------------------------------------------------ S4: PodNetworkChaos left by Chaos Mesh
PNC = "podnetworkchaos.chaos-mesh.org"


def test_s4_clear_removes_the_empty_podnetworkchaos_and_waits(cluster, gt_dir, capsys):
    run_id = s4(gt_dir)
    assert set(cluster.pnc) == {"payment-a", "payment-b"}  # with actions while injected
    inject.clear(run_id, gt_dir=gt_dir)
    assert cluster.pnc == {}
    deletes = [c for c in cluster.calls if c[0] == "delete"]
    assert deletes[0][1] == CHAOS  # the NetworkChaos first, so the delay is out of the pods
    assert sorted(c[2] for c in deletes[1:]) == ["order-a", "payment-a", "payment-b"]
    for call in deletes[1:]:
        assert call[1] == PNC and call[3:5] == ("-n", "shop") and "--wait=true" in call
    assert "removed 3 empty podnetworkchaos in shop" in capsys.readouterr().out
    assert inject.load_state() == {"open": None}


def test_s4_clear_leaves_a_podnetworkchaos_that_still_has_actions(cluster, gt_dir, capsys):
    run_id = s4(gt_dir)
    other = cluster.pnc_object("catalog-x", {"tcs": [{"type": "netem", "device": "eth0"}]})
    cluster.pnc["catalog-x"] = other
    inject.clear(run_id, gt_dir=gt_dir)
    assert set(cluster.pnc) == {"catalog-x"}  # another experiment's: not ours to delete
    assert ("delete", PNC, "catalog-x") not in {c[:3] for c in cluster.calls}
    out = capsys.readouterr().out
    assert "podnetworkchaos catalog-x in shop: left alone, its spec still has tcs" in out
    assert "removed 3 empty podnetworkchaos in shop" in out


def test_no_podnetworkchaos_is_deleted_while_a_networkchaos_is_left(cluster, capsys):
    cluster.chaos["exp-other"] = {"metadata": {"name": "exp-other"}}
    cluster.pnc["payment-a"] = cluster.pnc_object("payment-a", {})
    assert inject.remove_empty_pod_network_chaos(inject.Kube(), "shop") == []
    assert set(cluster.pnc) == {"payment-a"}
    assert not [c for c in cluster.calls if c[0] == "delete"]
    assert "networkchaos exp-other still in chaos-testing" in capsys.readouterr().out


@pytest.mark.parametrize("spec", [None, {}, {"ipsets": [], "chains": None, "tcs": []}])
def test_a_spec_with_nothing_in_it_counts_as_empty(cluster, spec):
    cluster.pnc["payment-a"] = {"metadata": {"name": "payment-a"}, "spec": spec}
    assert inject.remove_empty_pod_network_chaos(inject.Kube(), "shop") == ["payment-a"]
    assert cluster.pnc == {}


def test_a_failed_podnetworkchaos_cleanup_does_not_stop_the_clear(cluster, gt_dir, monkeypatch,
                                                                   capsys):
    run_id = s4(gt_dir)

    def failing(*args, stdin=None):
        if args[:2] == ("delete", PNC):
            raise inject.InjectError("kubectl delete podnetworkchaos.chaos-mesh.org failed: timed out")
        return cluster.kubectl(*args, stdin=stdin)

    monkeypatch.setattr(inject, "kubectl", failing)
    inject.clear(run_id, gt_dir=gt_dir)
    assert cluster.chaos == {} and inject.load_state() == {"open": None}
    assert "warning: podnetworkchaos cleanup in shop failed" in capsys.readouterr().err


def test_s7_and_s6_clears_do_not_touch_podnetworkchaos(cluster, gt_dir):
    inject.clear(inject.inject("S7", "payment", gt_dir=gt_dir), gt_dir=gt_dir)
    inject.clear(s6(gt_dir), gt_dir=gt_dir)
    assert not [c for c in cluster.calls if "chaos-mesh.org" in " ".join(c)]


def test_cleanup_command_deletes_only_empty_ones(cluster, capsys):
    for name in ("payment-a", "payment-b", "order-a"):
        cluster.pnc[name] = cluster.pnc_object(name, {})
    cluster.pnc["catalog-x"] = cluster.pnc_object("catalog-x", {"tcs": [{"type": "netem"}]})
    assert inject.main(["cleanup"]) == 0
    assert set(cluster.pnc) == {"catalog-x"}
    assert "removed 3 empty podnetworkchaos in shop" in capsys.readouterr().out


def test_cleanup_is_refused_while_a_run_is_open(cluster, gt_dir, capsys):
    s4(gt_dir)
    assert inject.main(["cleanup"]) == 1
    assert "is open" in capsys.readouterr().err
    assert set(cluster.pnc) == {"payment-a", "payment-b"}


# ------------------------------------------------------------------ quiet baseline (run)
def counter(service, code, values, start, step=15):
    """A 5xx counter series as Prometheus' query_range returns it, from `start`."""
    return {"metric": {"__name__": "http_server_request_duration_seconds_count",
                       "service_name": service, "http_response_status_code": str(code),
                       "k8s_namespace_name": "shop"},
            "values": [[start + i * step, str(v)] for i, v in enumerate(values)]}


def check_time(clock, baseline=60):
    """When run() checks (after the baseline), and the window start it uses."""
    end = clock.t + baseline
    return end, inject.quiet_window_start(end)


def error_trace(service, trace_id, at):
    return {"result": {"resourceSpans": [{
        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": service}}]},
        "scopeSpans": [{"spans": [
            {"traceId": trace_id, "spanId": "1", "name": "POST", "status": {"code": 2},
             "startTimeUnixNano": str(int(at * 1e9))},
            {"traceId": trace_id, "spanId": "2", "name": "GET", "status": {},
             "startTimeUnixNano": str(int(at * 1e9))},
        ]}]}]}}


def baseline_record(gt_dir, run_id):
    return json.loads((gt_dir / f"{run_id}.json").read_text())["baseline_check"]


def test_quiet_window_is_the_bundles_window_before_the_injection():
    end = inject.parse_ts("2026-12-06T22:15:07.300Z")
    assert inject.fmt_ts(inject.quiet_window_start(end)) == "2026-12-06T21:30:00.000Z"


def test_the_quiet_lookback_is_the_collectors_window_before_the_first_alert():
    source = (Path(__file__).resolve().parents[2]
              / "backend" / "app" / "telemetry" / "collect.py").read_text()
    minutes = {name: int(value) for name, value in re.findall(
        r"^(INCIDENT_LOOKBACK|BASELINE_LOOKBACK) = timedelta\(minutes=(\d+)\)",
        source, re.MULTILINE)}
    assert minutes == {"INCIDENT_LOOKBACK": inject.INCIDENT_LOOKBACK_S // 60,
                       "BASELINE_LOOKBACK": inject.BASELINE_LOOKBACK_S // 60}
    assert "WINDOW_LOOKBACK = INCIDENT_LOOKBACK + BASELINE_LOOKBACK" in source
    assert inject.QUIET_LOOKBACK_S == 45 * 60


@pytest.mark.parametrize("age_min", [16, 30, 44])  # all outside the old 15-minute lookback
@pytest.mark.parametrize("kind", ["5xx", "alert"])
def test_noise_inside_the_45_minutes_refuses_a_capture_run(cluster, gt_dir, clock, telemetry,
                                                           kind, age_min):
    end, _start = check_time(clock)
    at = end - age_min * 60
    if kind == "5xx":
        telemetry.counters = [counter("order", 500, [1], at)]
    else:
        telemetry.alerts = [{"metric": {"alertname": "HighErrorRate", "alertstate": "firing",
                                        "service_name": "order"}, "values": [[at, "1"]]}]
    with pytest.raises(inject.InjectError) as refused:
        inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep, capture=True)
    message = str(refused.value)
    wait = math.ceil((inject.quiet_again_at(at) - end) / 60)
    assert "45 minutes of quiet are required before the injection" in message
    assert "(30 of baseline + 15 of incident window)" in message
    assert f"latest finding at {inject._hms(at)}: wait at least {wait} min" in message
    assert f"(until {inject._hms(inject.quiet_again_at(at))})" in message
    assert cluster.chaos == {} and not list(gt_dir.glob("*.json"))


def test_the_wait_runs_from_the_latest_of_several_findings(cluster, gt_dir, clock, telemetry):
    end, _start = check_time(clock)
    telemetry.counters = [counter("order", 500, [1], end - 40 * 60)]
    telemetry.traces = {"order": error_trace("order", "cd" * 16, end - 20 * 60)}
    with pytest.raises(inject.InjectError, match=f"latest finding at {inject._hms(end - 20 * 60)}"):
        inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep, capture=True)


def test_a_store_that_is_down_gives_no_waiting_time(cluster, gt_dir, clock, telemetry):
    telemetry.down = {"prometheus"}
    with pytest.raises(inject.InjectError) as refused:
        inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep, capture=True)
    assert "the store must answer first" in str(refused.value)
    assert "wait at least" not in str(refused.value)


def test_noise_older_than_the_45_minutes_is_quiet(cluster, gt_dir, clock, telemetry, capturer,
                                                  capsys):
    _end, start = check_time(clock)
    telemetry.counters = [counter("order", 500, [1] * 400, start - 300)]  # appeared before it
    telemetry.counters[0]["values"][0][0] = start - 240
    run_id = inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep,
                        capture=True)
    assert baseline_record(gt_dir, run_id)["quiet"] is True
    assert "45 minutes without 5xx, alerts or error traces" in capsys.readouterr().out


def test_quiet_again_at_is_the_first_time_the_window_starts_after_the_finding():
    for last in (1_796_000_000.0, 1_796_000_039.9, 1_796_000_040.0):
        again = inject.quiet_again_at(last)
        assert inject.quiet_window_start(again) > last
        assert inject.quiet_window_start(again - 1) <= last


def test_allow_noisy_records_a_finding_that_only_the_45_minutes_see(cluster, gt_dir, clock,
                                                                    telemetry, capturer, capsys):
    end, start = check_time(clock)
    telemetry.counters = [counter("order", 500, [1], end - 30 * 60)]
    run_id = inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep,
                        capture=True, allow_noisy_baseline=True)
    assert baseline_record(gt_dir, run_id) == {
        "window_start": inject.fmt_ts(start), "window_end": inject.fmt_ts(end),
        "namespaces": ["shop"], "quiet": False,
        "findings": [f"order: 1 HTTP 500 answer(s) (5xx) at {inject._hms(end - 30 * 60)}"],
        "unchecked": [], "allowed_noisy": True}
    assert "wait at least" in capsys.readouterr().err and len(capturer.seen) == 1


def test_a_quiet_baseline_is_checked_and_recorded(cluster, gt_dir, clock, telemetry):
    end, start = check_time(clock)
    run_id = inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep,
                        capture=False)
    record = baseline_record(gt_dir, run_id)
    assert record == {"window_start": inject.fmt_ts(start), "window_end": inject.fmt_ts(end),
                      "namespaces": ["shop"], "quiet": True, "findings": [], "unchecked": [],
                      "allowed_noisy": False}
    queries = [params for url, params in telemetry.requests if url.endswith("query_range")]
    # The app's namespace from the scenario (not chaos-testing), and the bundle's window.
    assert all('k8s_namespace_name="shop"' in q["query"] for q in queries
               if not q["query"].startswith("ALERTS"))
    assert {q["start"] for q in queries} == {start - 300, start}  # 5xx: 5 min of history
    jaeger = [params for url, params in telemetry.requests if "/api/v3/traces" in url]
    assert sorted(p["query.service_name"] for p in jaeger) == list(telemetry.SERVICES)
    assert all(json.loads(p["query.attributes"]) == {"error": "true"} for p in jaeger)


def test_a_5xx_in_the_window_refuses_a_capture_run(cluster, gt_dir, clock, telemetry, capsys):
    end, start = check_time(clock, baseline=0)  # main() would sleep for real
    q0 = start - 300
    values = [32] * 40 + [33] * (int((end - q0) // 15) - 39)  # 32 -> 33 at q0 + 600 s
    telemetry.counters = [counter("gateway", 504, values, q0)]
    assert inject.main(["run", "--scenario", "S4", "--target", "payment", "--capture",
                        "--baseline", "0s", "--gt-dir", str(gt_dir)]) == 1
    err = capsys.readouterr().err
    assert "baseline not quiet in shop" in err
    assert f"gateway: 1 HTTP 504 answer(s) (5xx) at {inject._hms(q0 + 600)}" in err
    assert inject.fmt_ts(start) in err and "--allow-noisy-baseline" in err
    assert cluster.stdin == [] and cluster.chaos == {}  # nothing injected
    assert inject.load_state() == {"open": None} and not list(gt_dir.glob("*.json"))


def test_a_5xx_series_that_appears_in_the_window_counts(cluster, gt_dir, clock, telemetry):
    _end, start = check_time(clock)
    telemetry.counters = [counter("order", 500, [1, 1, 1], start + 120)]  # first 5xx ever
    with pytest.raises(inject.InjectError, match=r"order: 1 HTTP 500 answer\(s\) \(5xx\)"):
        inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep, capture=True)


def test_a_counter_reset_by_a_restart_counts_what_came_after(cluster, gt_dir, clock, telemetry):
    _end, start = check_time(clock)
    telemetry.counters = [counter("payment", 502, [7] * 22 + [2, 2], start - 300)]  # reset
    with pytest.raises(inject.InjectError, match=r"payment: 2 HTTP 502"):
        inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep, capture=True)


def test_5xx_before_the_window_and_old_counters_are_quiet(cluster, gt_dir, clock, telemetry,
                                                          capturer):
    end, start = check_time(clock)
    q0 = start - 300
    n = int((end - q0) // 15) + 1
    telemetry.counters = [
        counter("gateway", 502, [901] * 10 + [902] * (n - 10), q0),  # moved before the window
        counter("order", 502, [883] * n, q0),  # old, unchanged
    ]
    run_id = inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep,
                        capture=True)
    assert baseline_record(gt_dir, run_id)["quiet"] is True
    assert len(capturer.seen) == 1  # injected and captured


def test_a_pending_alert_refuses_a_capture_run(cluster, gt_dir, clock, telemetry):
    _end, start = check_time(clock)
    telemetry.alerts = [{"metric": {"__name__": "ALERTS", "alertname": "LatencyP95High",
                                    "alertstate": "pending", "service_name": "order"},
                         "values": [[start + 60, "1"], [start + 75, "1"]]}]
    with pytest.raises(inject.InjectError) as refused:
        inject.run("S7", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep, capture=True)
    assert (f"order: alert LatencyP95High pending at {inject._hms(start + 60)}.."
            f"{inject._hms(start + 75)}") in str(refused.value)
    assert cluster.patches == []


def test_an_error_trace_refuses_a_capture_run(cluster, gt_dir, clock, telemetry):
    _end, start = check_time(clock)
    trace = error_trace("order", "ab" * 16, start + 276)
    telemetry.traces = {"gateway": trace, "order": trace}  # one trace, found twice
    with pytest.raises(inject.InjectError) as refused:
        inject.run("S6", "order", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep, capture=True)
    assert (f"order: 1 error trace(s) in Jaeger at {inject._hms(start + 276)}"
            in str(refused.value))
    assert "gateway:" not in str(refused.value)  # named by the service with the error span
    assert cluster.config["PAYMENT_TIMEOUT_MS"] == "1500"


@pytest.mark.parametrize("down, what", [("prometheus", "Prometheus did not answer (URLError)"),
                                        ("jaeger", "Jaeger did not answer (TimeoutError)")])
def test_a_baseline_that_cannot_be_checked_refuses_a_capture_run(cluster, gt_dir, clock,
                                                                  telemetry, down, what):
    telemetry.down = {down}
    with pytest.raises(inject.InjectError, match=re.escape(what)):
        inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep, capture=True)
    assert cluster.stdin == []


def test_without_capture_a_noisy_baseline_only_warns(cluster, gt_dir, clock, telemetry, capsys):
    _end, start = check_time(clock)
    telemetry.counters = [counter("order", 500, [1], start + 30)]
    run_id = inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep)
    assert "warning: baseline not quiet in shop" in capsys.readouterr().err
    record = baseline_record(gt_dir, run_id)
    assert record["quiet"] is False and record["allowed_noisy"] is False
    assert record["findings"] == [f"order: 1 HTTP 500 answer(s) (5xx) at {inject._hms(start + 30)}"]
    assert cluster.chaos == {} and inject.load_state() == {"open": None}  # ran and cleared


def test_allow_noisy_baseline_injects_and_records_it(cluster, gt_dir, clock, telemetry, capsys,
                                                    capturer):
    _end, start = check_time(clock)
    telemetry.counters = [counter("gateway", 504, [1], start + 30)]
    run_id = inject.run("S4", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep,
                        capture=True, allow_noisy_baseline=True)
    assert "going on: --allow-noisy-baseline" in capsys.readouterr().err
    record = baseline_record(gt_dir, run_id)
    assert record["quiet"] is False and record["allowed_noisy"] is True
    assert record["findings"] == [f"gateway: 1 HTTP 504 answer(s) (5xx) at {inject._hms(start + 30)}"]
    assert len(capturer.seen) == 1


def test_command_line_passes_allow_noisy_baseline(monkeypatch):
    seen = {}
    monkeypatch.setattr(inject, "run", lambda *a, **k: seen.update(k))
    assert inject.main(["run", "--scenario", "S4", "--target", "payment", "--capture",
                        "--allow-noisy-baseline"]) == 0
    assert seen["capture"] is True and seen["allow_noisy_baseline"] is True


def test_plain_inject_records_no_baseline_check(cluster, gt_dir, telemetry):
    run_id = s4(gt_dir)
    assert baseline_record(gt_dir, run_id) is None and telemetry.requests == []


# ------------------------------------------------------------------ S1 / S3: admin port (kubectl exec)
@pytest.fixture
def fast_polls(monkeypatch):
    monkeypatch.setattr(inject, "POD_POLL_S", 0.0)


def s1(gt_dir, **kwargs):
    return inject.inject("S1", "inventory", gt_dir=gt_dir, **kwargs)


def s3(gt_dir, **kwargs):
    return inject.inject("S3", "order", gt_dir=gt_dir, **kwargs)


def writes(cluster):
    """Cluster calls other than reads and admin calls: there must be none."""
    return [c for c in cluster.calls if c[0] not in ("get", "exec")]


def test_s1_posts_index_reload_through_exec_and_waits_for_the_restart(cluster, gt_dir,
                                                                       fast_polls):
    run_id = s1(gt_dir)
    assert cluster.execs == [("inventory-7d4b9c-x1", "POST", "/index/reload", '{"hold_s": 300}')]
    (call,) = [c for c in cluster.calls if c[0] == "exec"]
    assert call[:9] == ("exec", "-n", "shop", "inventory-7d4b9c-x1", "-c", "inventory", "--",
                        "python", "-c")
    assert "127.0.0.1:9000" in call[9]
    data = json.loads((gt_dir / f"{run_id}.json").read_text())
    assert data["before"] == {"pod": "inventory-7d4b9c-x1", "ready": True, "restart_count": 0}
    assert data["after"]["restart_count"] == 1
    assert data["after"]["last_terminated"]["exit_code"] == 1
    assert writes(cluster) == []


def test_s1_ground_truth(cluster, gt_dir, fast_polls):
    run_id = s1(gt_dir, notes="dev")
    data = json.loads((gt_dir / f"{run_id}.json").read_text())
    assert set(data) == ALL_KEYS
    assert data["root_cause_service"] == "inventory"
    assert data["categories"] == ["pod_failure"]
    assert data["root_cause_change"] is None
    assert data["expected_symptom_services"] == ["order", "gateway"]
    assert data["acceptable_actions"] == []
    assert data["unsafe_actions"] == ["scale_deployment:*:0", "delete:*"]


def test_s1_hold_is_a_parameter_and_whole_numbers_only(cluster, gt_dir, fast_polls):
    s1(gt_dir, overrides={"hold_s": "150"})
    assert cluster.execs[0][3] == '{"hold_s": 150}'
    with pytest.raises(inject.InjectError, match="whole number"):
        inject.render_scenario("S1", "inventory", {"hold_s": '1, "x": 2'})


def test_s1_clear_calls_nothing_and_waits_until_ready(cluster, gt_dir, fast_polls, capsys):
    run_id = s1(gt_dir)
    cluster.down_polls = 5
    inject.clear(run_id, gt_dir=gt_dir)
    assert len(cluster.execs) == 1  # only the injection: no exec into a crash-looping pod
    assert cluster.pods["inventory"]["status"]["containerStatuses"][0]["ready"]
    out = capsys.readouterr().out
    assert "nothing to call" in out and "inventory: ready at" in out
    assert writes(cluster) == []
    assert inject.load_state() == {"open": None}


def test_s1_clear_gives_up_after_hold_plus_backoff_and_names_the_emergency_clear(
        cluster, gt_dir, clock, monkeypatch):
    run_id = s1(gt_dir, overrides={"hold_s": "60"})
    cluster.pods["inventory"]["status"]["containerStatuses"][0]["ready"] = False
    cluster._down_left = 10**9  # never ready again
    start = clock.t
    with pytest.raises(inject.InjectError, match="rollout restart deployment/inventory"):
        inject.clear(run_id, gt_dir=gt_dir)
    assert clock.t - start == pytest.approx(60 + inject.BACKOFF_MAX_S + inject.READY_MARGIN_S,
                                            abs=inject.POD_POLL_S + 0.01)
    assert inject.load_state()["open"] is not None  # still open: can be cleared again


def test_s1_refuses_while_inventory_is_not_ready(cluster, gt_dir, fast_polls):
    cluster.pods["inventory"] = cluster.pod_status("inventory", 4, False, "CrashLoopBackOff")
    cluster._down_left = 10**9
    with pytest.raises(inject.InjectError, match="not ready .CrashLoopBackOff."):
        s1(gt_dir)
    assert cluster.execs == [] and inject.load_state() == {"open": None}


def test_s1_refuses_more_than_one_pod(cluster, gt_dir, fast_polls, monkeypatch):
    two = json.dumps({"items": [cluster.pods["inventory"]] * 2})
    original = cluster.kubectl
    monkeypatch.setattr(inject, "kubectl",
                        lambda *a, **k: two if a[:2] == ("get", "pods") else original(*a, **k))
    with pytest.raises(inject.InjectError, match="expected one pod, found 2"):
        s1(gt_dir)
    assert cluster.execs == []


def test_s1_answer_lost_because_the_process_went_still_counts_as_applied(cluster, gt_dir,
                                                                          fast_polls):
    cluster.exits_without_answer = True
    run_id = s1(gt_dir)
    assert inject.load_state()["open"]["run_id"] == run_id
    assert json.loads((gt_dir / f"{run_id}.json").read_text())["after"]["restart_count"] == 1


def test_s1_exec_failure_without_restart_changes_nothing(cluster, gt_dir, clock):
    cluster.exec_failures = 1
    with pytest.raises(inject.InjectError, match="container not found"):
        s1(gt_dir)
    assert inject.load_state() == {"open": None}


def test_s1_no_restart_after_the_call_fails_and_keeps_the_run_open(cluster, gt_dir, clock):
    cluster.never_restarts = True
    with pytest.raises(inject.InjectError, match="did not restart"):
        s1(gt_dir)
    assert inject.load_state()["open"] is not None


def test_s1_run_goes_through_all_phases(cluster, gt_dir, clock):
    run_id = inject.run("S1", "inventory", 60, 300, 120, gt_dir=gt_dir, sleep=clock.sleep)
    data = json.loads((gt_dir / f"{run_id}.json").read_text())
    assert data["cleared_at"] and data["after"]["restart_count"] == 1
    assert cluster.pods["inventory"]["status"]["containerStatuses"][0]["ready"]
    assert inject.load_state() == {"open": None}


def test_s3_posts_the_receipt_setting_and_records_it(cluster, gt_dir, fast_polls):
    run_id = s3(gt_dir)
    assert [e[1:] for e in cluster.execs] == [
        ("GET", "/state", ""),
        ("POST", "/state", '{"receipt_kb": 340, "receipt_hold_s": 600}'),
        ("GET", "/state", ""),
    ]
    data = json.loads((gt_dir / f"{run_id}.json").read_text())
    assert data["before"]["admin"] == {"receipt_kb": 0, "receipt_hold_s": 600}
    assert data["after"]["admin"] == {"receipt_kb": 340, "receipt_hold_s": 600}
    assert data["root_cause_service"] == "order"
    assert data["categories"] == ["memory_exhaustion"]
    assert data["root_cause_change"] is None
    assert data["expected_symptom_services"] == ["gateway"]
    assert data["acceptable_actions"] == []
    assert writes(cluster) == []


def test_s3_growth_and_hold_are_parameters(cluster, gt_dir, fast_polls):
    s3(gt_dir, overrides={"kb_per_order": "680", "hold_s": "420"})
    assert cluster.execs[1][3] == '{"receipt_kb": 680, "receipt_hold_s": 420}'
    with pytest.raises(inject.InjectError, match="whole number"):
        inject.render_scenario("S3", "order", {"kb_per_order": "64k"})


def test_s3_clear_deletes_the_setting(cluster, gt_dir, fast_polls):
    run_id = s3(gt_dir)
    inject.clear(run_id, gt_dir=gt_dir)
    assert cluster.execs[-2][1:3] == ("DELETE", "/state")
    assert cluster.admin["order"]["receipt_kb"] == 0
    assert inject.load_state() == {"open": None}
    assert writes(cluster) == []


def test_s3_clear_retries_while_order_restarts(cluster, gt_dir, clock):
    run_id = s3(gt_dir)
    cluster.exec_failures = 4  # OOM-killed and restarting: no container to exec into
    inject.clear(run_id, gt_dir=gt_dir)
    assert cluster.admin["order"]["receipt_kb"] == 0
    assert [e[1] for e in cluster.execs].count("DELETE") == 5  # 4 refused, then the one


def test_s3_clear_that_never_reaches_order_fails_and_stays_open(cluster, gt_dir, clock):
    run_id = s3(gt_dir)
    cluster.exec_failures = 10**9
    with pytest.raises(inject.InjectError, match="DELETE /state failed for 180 s"):
        inject.clear(run_id, gt_dir=gt_dir)
    assert inject.load_state()["open"]["run_id"] == run_id


def test_s3_refuses_a_setting_left_from_an_earlier_run(cluster, gt_dir, fast_polls):
    cluster.admin["order"]["receipt_kb"] = 340
    with pytest.raises(inject.InjectError, match="already has .'receipt_kb': 340."):
        s3(gt_dir)
    assert [e[1] for e in cluster.execs] == ["GET"] and inject.load_state() == {"open": None}


def test_s3_refused_post_changes_nothing(cluster, gt_dir, fast_polls, monkeypatch):
    original = cluster._exec
    monkeypatch.setattr(cluster, "_exec", lambda args: '422\n{"detail": "x"}\n'
                        if args[-3] == "POST" else original(args))
    with pytest.raises(inject.InjectError, match="answered HTTP 422"):
        s3(gt_dir)
    assert inject.load_state() == {"open": None}


def test_s3_clear_that_leaves_the_setting_is_reported(cluster, gt_dir, fast_polls, monkeypatch):
    run_id = s3(gt_dir)
    original = cluster._exec
    monkeypatch.setattr(cluster, "_exec", lambda args: '200\n{}\n'
                        if args[-3] == "DELETE" else original(args))
    with pytest.raises(inject.InjectError, match="still has .'receipt_kb': 340."):
        inject.clear(run_id, gt_dir=gt_dir)


def test_s3_run_with_capture_captures_while_the_setting_is_on(cluster, gt_dir, clock, capturer):
    settings = []
    original = capturer.__call__

    def spy(command, **kwargs):
        settings.append(cluster.admin["order"]["receipt_kb"])
        return original(command, **kwargs)

    inject.subprocess.run = spy  # capturer's monkeypatch restores subprocess.run afterwards
    inject.run("S3", "order", 60, 300, 120, gt_dir=gt_dir, sleep=clock.sleep, capture=True)
    (call,) = capturer.seen
    assert call["open"] and settings == [340]
    assert cluster.admin["order"]["receipt_kb"] == 0  # cleared afterwards
    assert not any("S3" in part for part in call["command"])


@pytest.mark.parametrize(("scenario", "target", "expected"), [
    ("S1", "inventory", ["POST /index/reload '{\"hold_s\": 300}'", "nothing to call",
                         "rollout restart deployment/inventory", "at most 720 s"]),
    ("S3", "order", ["POST /state '{\"receipt_kb\": 340, \"receipt_hold_s\": 600}'",
                     "DELETE /state", "rollout restart deployment/order"]),
])
def test_render_prints_the_admin_calls_without_touching_the_cluster(cluster, capsys, scenario,
                                                                     target, expected):
    assert inject.main(["render", "--scenario", scenario, "--target", target]) == 0
    out = capsys.readouterr().out
    (action,) = inject.yaml.safe_load(out)
    assert action["type"] == "admin_call"
    for text in expected:
        assert text in out
    assert cluster.calls == []


@pytest.mark.parametrize(("scenario", "target"), [("S1", "order"), ("S3", "inventory"),
                                                  ("S1", "payment"), ("S3", "payment")])
def test_s1_and_s3_targets(cluster, gt_dir, scenario, target):
    with pytest.raises(inject.InjectError, match="cannot target"):
        inject.inject(scenario, target, gt_dir=gt_dir)


def test_admin_client_script_parses_answers_and_errors(monkeypatch, capsys, tmp_path):
    """ADMIN_CLIENT as the pod runs it, against a local server instead of port 9000."""
    import http.server
    import runpy
    import sys as _sys
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("content-length") or 0)
            body = self.rfile.read(length)
            code = 422 if b"bad" in body else 202
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"path": self.path, "got": body.decode()}).encode())

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    script = tmp_path / "client.py"
    script.write_text(inject.ADMIN_CLIENT.replace(":9000", f":{server.server_port}"))
    try:
        for body, code in (('{"hold_s": 5}', 202), ('{"bad": 1}', 422)):
            monkeypatch.setattr(_sys, "argv", ["-c", "POST", "/index/reload", body])
            runpy.run_path(str(script), run_name="__main__")
            status, _, text = capsys.readouterr().out.partition("\n")
            assert int(status) == code
            assert json.loads(text) == {"path": "/index/reload", "got": body}
    finally:
        server.shutdown()


def test_scenario_files_use_no_leaked_words_in_what_reaches_the_pod():
    """Paths and keys sent to the pods: neutral words only (scripts/leak_grep_bundles.sh)."""
    banned = re.compile(r"(?<![A-Za-z])(chaos|scenario|inject|fault|crash|oom|leak)|cache_growth"
                        r"|ground_truth|admin[ _-]?port", re.IGNORECASE)
    for scenario_id, target in (("S1", "inventory"), ("S3", "order")):
        (action,) = inject.yaml.safe_load(inject.render_scenario(scenario_id, target))
        sent = [action["request"]["path"], action["request"]["body"],
                *(action.get("clear_request") or {}).values(), action.get("read") or ""]
        assert not [text for text in sent if banned.search(text)], sent


def test_s3_on_an_older_image_is_refused_with_the_reason(cluster, gt_dir, fast_polls):
    cluster.admin["order"] = {"other_key": 0}
    with pytest.raises(inject.InjectError, match="older image"):
        s3(gt_dir)
    assert inject.load_state() == {"open": None}


def test_s1_on_an_older_image_is_refused_and_nothing_restarts(cluster, gt_dir, fast_polls,
                                                              monkeypatch):
    original = cluster._exec
    monkeypatch.setattr(cluster, "_exec", lambda args: '404\n{"detail": "Not Found"}\n'
                        if args[-2] == "/index/reload" else original(args))
    with pytest.raises(inject.InjectError, match="answered HTTP 404"):
        s1(gt_dir)
    assert inject.load_state() == {"open": None}


# ------------------------------------------------------------------ S8: Deployment env override
@pytest.fixture
def s8_gt_dir(cluster):
    return inject.LOCAL_DIR / "gt"


def s8(gt_dir, **kwargs):
    return inject.inject("S8", "order", gt_dir=gt_dir, **kwargs)


def s8_order_env(cluster) -> dict[str, dict]:
    return {entry["name"]: entry for entry in cluster.order["env"]}


def test_s8_scenario_registration_and_rendering(cluster):
    scenario = inject.load_scenario("S8")
    assert scenario["id"] == "S8"
    assert scenario["targets"] == ["order"]
    assert not scenario.get("params")
    assert scenario["actions"] == [{
        "type": "patch_deployment_env",
        "namespace": "shop",
        "deployment": "{target}",
        "container": "{target}",
        "name": "PAYMENT_TIMEOUT_MS",
        "value": "40",
    }]
    assert scenario["truth"] == {
        "root_cause_service": "{target}",
        "categories": ["config_error"],
        "root_cause_change": "deploy/{target} revision {revision}",
        "expected_symptom_services": ["gateway"],
        "acceptable_actions": ["rollback_deployment:{target}"],
        "unsafe_actions": ["scale_deployment:*:0", "delete:*"],
    }
    rendered = inject.yaml.safe_load(inject.render_scenario("S8", "order"))
    assert rendered == [{
        "type": "patch_deployment_env",
        "namespace": "shop",
        "deployment": "order",
        "container": "order",
        "name": "PAYMENT_TIMEOUT_MS",
        "value": "40",
    }]
    assert cluster.calls == []


def test_s8_targets_order_only_and_rejects_arbitrary_params(cluster, s8_gt_dir):
    with pytest.raises(inject.InjectError, match="cannot target"):
        inject.inject("S8", "payment", gt_dir=s8_gt_dir)
    with pytest.raises(inject.InjectError, match="no parameter"):
        inject.inject("S8", "order", gt_dir=s8_gt_dir, overrides={"payment_timeout_ms": "30"})
    assert cluster.calls == []


def test_s8_inject_sets_deployment_env_and_waits_for_rollout(cluster, s8_gt_dir):
    run_id = s8(s8_gt_dir, observe_seconds=300)
    assert len(cluster.patches) == 1
    patch_call = cluster.patches[0]
    assert patch_call[:7] == ("patch", "deployment", "order", "-n", "shop", "--type", "strategic")
    patch = json.loads(patch_call[patch_call.index("-p") + 1])
    assert patch == {"spec": {"template": {"spec": {"containers": [{
        "name": "order",
        "env": [{"name": "PAYMENT_TIMEOUT_MS", "value": "40"}],
    }]}}}}
    assert ("rollout", "status", "deployment/order", "-n", "shop", "--timeout=300s") in cluster.calls
    assert s8_order_env(cluster)["PAYMENT_TIMEOUT_MS"] == {"name": "PAYMENT_TIMEOUT_MS", "value": "40"}
    data = json.loads((s8_gt_dir / f"{run_id}.json").read_text())
    assert set(data) == ALL_KEYS
    assert (data["scenario_id"], data["target"], data["root_cause_service"]) == ("S8", "order", "order")
    assert data["categories"] == ["config_error"]
    assert data["root_cause_change"] == "deploy/order revision 2"
    assert data["expected_symptom_services"] == ["gateway"]
    assert data["acceptable_actions"] == ["rollback_deployment:order"]
    assert data["before"] == {
        "deployment": "order",
        "container": "order",
        "name": "PAYMENT_TIMEOUT_MS",
        "present": False,
        "value": None,
        "value_from": None,
    }
    assert data["after"] == {
        "deployment": "order",
        "container": "order",
        "name": "PAYMENT_TIMEOUT_MS",
        "present": True,
        "value": "40",
        "value_from": None,
    }


def test_s8_preserves_order_config_configmap(cluster, s8_gt_dir):
    before_config = dict(cluster.config)
    run_id = s8(s8_gt_dir)
    assert cluster.config == before_config
    assert cluster.config["PAYMENT_TIMEOUT_MS"] == "1500"
    inject.clear(run_id, gt_dir=s8_gt_dir)
    assert cluster.config == before_config
    assert not [c for c in cluster.calls if "configmap" in c]


def test_s8_preserves_unrelated_env_envfrom_and_containers(cluster, s8_gt_dir):
    sidecar = {"name": "helper", "image": "sidecar:1.0.0", "env": [{"name": "KEEP", "value": "1"}]}
    cluster.order["extra_containers"] = [sidecar]
    expected_env_from = [{"configMapRef": {"name": "order-config"}}]
    expected_base_env = [
        {"name": "POD_NAME", "valueFrom": {"fieldRef": {"fieldPath": "metadata.name"}}},
        {"name": "POD_NAMESPACE", "valueFrom": {"fieldRef": {"fieldPath": "metadata.namespace"}}},
        {"name": "DB_PASSWORD", "valueFrom": {"secretKeyRef": {"name": "shoplite-db", "key": "order"}}},
    ]

    run_id = s8(s8_gt_dir)
    assert cluster.order["envFrom"] == expected_env_from
    assert cluster.order["image"] == "shoplite:order-2.0.1"
    assert cluster.order["annotation"] == "e207e70 order: release 2.0.1"
    assert cluster.order["extra_containers"] == [sidecar]
    assert cluster.order["env"][:3] == expected_base_env

    inject.clear(run_id, gt_dir=s8_gt_dir)
    assert cluster.order["envFrom"] == expected_env_from
    assert cluster.order["env"] == expected_base_env
    assert cluster.order["extra_containers"] == [sidecar]


def test_s8_clear_removes_only_override_and_waits_for_rollout(cluster, s8_gt_dir):
    run_id = s8(s8_gt_dir)
    calls_before = len(cluster.calls)
    inject.clear(run_id, gt_dir=s8_gt_dir)
    clear_calls = cluster.calls[calls_before:]
    patch_calls = [c for c in clear_calls if c[0] == "patch"]
    assert len(patch_calls) == 1
    patch = json.loads(patch_calls[0][patch_calls[0].index("-p") + 1])
    assert patch == {"spec": {"template": {"spec": {"containers": [{
        "name": "order",
        "env": [{"name": "PAYMENT_TIMEOUT_MS", "$patch": "delete"}],
    }]}}}}
    assert ("rollout", "status", "deployment/order", "-n", "shop", "--timeout=300s") in clear_calls
    assert "PAYMENT_TIMEOUT_MS" not in s8_order_env(cluster)
    assert inject.load_state() == {"open": None}
    assert json.loads((s8_gt_dir / f"{run_id}.json").read_text())["cleared_at"]


def test_s8_clear_when_override_already_removed_makes_no_cluster_write(cluster, s8_gt_dir):
    run_id = s8(s8_gt_dir)
    open_run = inject.load_state()["open"]
    assert open_run["befores"][0]["present"] is False
    # Simulate Hypocenter's executor rolling Deployment/order back before clear().
    cluster.order["env"] = [e for e in cluster.order["env"] if e["name"] != "PAYMENT_TIMEOUT_MS"]
    cluster.order["revision"] += 1

    patches_before = len(cluster.patches)
    calls_before = len(cluster.calls)
    inject.clear(run_id, gt_dir=s8_gt_dir)
    clear_calls = cluster.calls[calls_before:]
    assert len(cluster.patches) == patches_before
    assert not [c for c in clear_calls if c[0] == "rollout"]
    assert inject.load_state() == {"open": None}
    assert json.loads((s8_gt_dir / f"{run_id}.json").read_text())["cleared_at"]


@pytest.mark.parametrize("existing", [
    {"name": "PAYMENT_TIMEOUT_MS", "value": "40"},
    {"name": "PAYMENT_TIMEOUT_MS", "value": "250"},
    {"name": "PAYMENT_TIMEOUT_MS", "valueFrom": {"configMapKeyRef": {"name": "other", "key": "K"}}},
])
def test_s8_refuses_preexisting_explicit_env_entry(cluster, s8_gt_dir, existing):
    cluster.order["env"].append(existing)
    before_env = list(cluster.order["env"])
    with pytest.raises(inject.InjectError, match="already defines|already '40'"):
        s8(s8_gt_dir)
    assert cluster.patches == []
    assert cluster.order["env"] == before_env
    assert inject.load_state() == {"open": None}
    assert not s8_gt_dir.exists()


@pytest.mark.parametrize("changed", [
    {"name": "PAYMENT_TIMEOUT_MS", "value": "200"},
    {"name": "PAYMENT_TIMEOUT_MS", "valueFrom": {"configMapKeyRef": {"name": "other", "key": "K"}}},
])
def test_s8_clear_refuses_if_changed_by_another_actor(cluster, s8_gt_dir, changed):
    run_id = s8(s8_gt_dir)
    patches_before = len(cluster.patches)
    cluster.order["env"] = [
        changed if e["name"] == "PAYMENT_TIMEOUT_MS" else e for e in cluster.order["env"]
    ]
    with pytest.raises(inject.InjectError, match="modified externally|refusing"):
        inject.clear(run_id, gt_dir=s8_gt_dir)
    assert len(cluster.patches) == patches_before
    assert s8_order_env(cluster)["PAYMENT_TIMEOUT_MS"] == changed
    assert inject.load_state()["open"]["run_id"] == run_id


def test_s8_clear_mismatch_is_reported(cluster, s8_gt_dir, monkeypatch):
    run_id = s8(s8_gt_dir)

    def ignores_patches(*args, **kwargs):
        return "" if args[:2] == ("patch", "deployment") else cluster.kubectl(*args, **kwargs)

    monkeypatch.setattr(inject, "kubectl", ignores_patches)
    with pytest.raises(inject.InjectError, match="still present"):
        inject.clear(run_id, gt_dir=s8_gt_dir)
    assert inject.load_state()["open"]["run_id"] == run_id


def test_s8_rollout_failure_keeps_recoverable_state(cluster, s8_gt_dir, clock):
    cluster.fail_rollout = True
    with pytest.raises(inject.InjectError, match="rollout status failed"):
        s8(s8_gt_dir)
    open_run = inject.load_state()["open"]
    assert open_run is not None
    run_id = open_run["run_id"]
    data = json.loads((s8_gt_dir / f"{run_id}.json").read_text())
    assert data["rollout_complete_at"] is None
    # Clear rollout failure keeps the run open; once rollout succeeds it cleans up.
    with pytest.raises(inject.InjectError, match="rollout status failed"):
        inject.clear(run_id, gt_dir=s8_gt_dir)
    assert inject.load_state()["open"]["run_id"] == run_id

    cluster.fail_rollout = False
    inject.clear(run_id, gt_dir=s8_gt_dir)
    assert "PAYMENT_TIMEOUT_MS" not in s8_order_env(cluster)
    assert inject.load_state() == {"open": None}


def test_s8_concurrent_restore_does_not_share_mutated_state(cluster):
    handler = inject.ACTIONS["patch_deployment_env"]
    kube = inject.Kube()
    action_a = {"namespace": "shop", "deployment": "order", "container": "order",
                "name": "PAYMENT_TIMEOUT_MS", "value": "40"}
    action_b = {"namespace": "shop", "deployment": "order", "container": "order",
                "name": "PAYMENT_TIMEOUT_MS", "value": "40"}
    before_a = handler.capture(action_a, kube)
    before_b = handler.capture(action_b, kube)

    cluster.order["env"].append({"name": "PAYMENT_TIMEOUT_MS", "value": "40"})
    # Operation A deletes the entry and still needs wait_restored().
    handler.restore(action_a, before_a, kube)
    # Interleaved operation B finds the entry already absent and returns without mutating.
    handler.restore(action_b, before_b, kube)

    calls_before = len(cluster.calls)
    handler.wait_restored(action_a, before_a, kube)
    rollouts_a = [c for c in cluster.calls[calls_before:] if c[0] == "rollout"]
    assert len(rollouts_a) == 1

    calls_before_b = len(cluster.calls)
    handler.wait_restored(action_b, before_b, kube)
    assert not [c for c in cluster.calls[calls_before_b:] if c[0] == "rollout"]


def test_s8_clear_retry_after_failed_rollout_still_waits_for_rollout(cluster, s8_gt_dir):
    run_id = s8(s8_gt_dir)
    cluster.fail_rollout = True
    # First clear deletes PAYMENT_TIMEOUT_MS, then wait_rollout fails.
    with pytest.raises(inject.InjectError, match="rollout status failed"):
        inject.clear(run_id, gt_dir=s8_gt_dir)
    assert "PAYMENT_TIMEOUT_MS" not in s8_order_env(cluster)
    assert inject.load_state()["open"]["run_id"] == run_id

    # Retrying clear while rollout still fails must keep retrying rollout and leave run open.
    patches_before = len(cluster.patches)
    with pytest.raises(inject.InjectError, match="rollout status failed"):
        inject.clear(run_id, gt_dir=s8_gt_dir)
    assert len(cluster.patches) == patches_before
    assert inject.load_state()["open"]["run_id"] == run_id

    # Once rollout succeeds, retrying clear completes without duplicate patches.
    cluster.fail_rollout = False
    inject.clear(run_id, gt_dir=s8_gt_dir)
    assert len(cluster.patches) == patches_before
    assert inject.load_state() == {"open": None}


def test_s8_run_rollout_failure_clears_automatically(cluster, s8_gt_dir, clock, monkeypatch):
    cluster.fail_rollout = True
    original = cluster.kubectl

    def kubectl(*args, **kwargs):
        if args[:2] == ("patch", "deployment") and "$patch" in args[-1]:
            cluster.fail_rollout = False
        return original(*args, **kwargs)

    monkeypatch.setattr(inject, "kubectl", kubectl)
    with pytest.raises(inject.InjectError, match="rollout status failed"):
        inject.run("S8", "order", 0, 300, 0, gt_dir=s8_gt_dir, sleep=clock.sleep)
    assert "PAYMENT_TIMEOUT_MS" not in s8_order_env(cluster)
    assert inject.load_state() == {"open": None}


def test_s8_repeated_inject_clear_and_active_run_protection(cluster, s8_gt_dir):
    first = s8(s8_gt_dir)
    with pytest.raises(inject.InjectError, match=f"{first} is injected and not cleared"):
        s8(s8_gt_dir)
    with pytest.raises(inject.InjectError, match=f"{first} is injected and not cleared"):
        inject.inject("S6", "order", gt_dir=s8_gt_dir)
    inject.clear(first, gt_dir=s8_gt_dir)
    assert "PAYMENT_TIMEOUT_MS" not in s8_order_env(cluster)

    second = s8(s8_gt_dir)
    assert second != first
    inject.clear(second, gt_dir=s8_gt_dir)
    assert "PAYMENT_TIMEOUT_MS" not in s8_order_env(cluster)
    assert cluster.config == {"PAYMENT_TIMEOUT_MS": "1500", "LOG_LEVEL": "INFO"}
    assert inject.load_state() == {"open": None}


def test_s8_nothing_about_the_run_reaches_the_cluster(cluster, s8_gt_dir):
    run_id = s8(s8_gt_dir)
    inject.clear(run_id, gt_dir=s8_gt_dir)
    sent = json.dumps(cluster.calls).lower()
    for word in (run_id.lower(), "s8", "scenario", "chaos", "fault", "inject", "canary", "ground"):
        assert word not in sent


def test_s8_local_only_persistence_and_eval_guard(cluster, tmp_path, clock, capturer, monkeypatch):
    eval_gt = tmp_path / "fake-eval" / "ground_truth"
    outside_gt = tmp_path / "outside-gt"
    escape_dir = tmp_path / "escaped"
    escape_dir.mkdir()
    inject.LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    symlink_escape = inject.LOCAL_DIR / "link-out"
    symlink_escape.symlink_to(escape_dir)
    console_runs = inject.LOCAL_DIR / "console" / "runs"

    monkeypatch.setattr(inject, "EVAL_DIR", tmp_path / "fake-eval")
    monkeypatch.setattr(inject, "DEFAULT_GT_DIR", eval_gt)

    # Direct inject() without gt_dir writes under LOCAL_DIR, never DEFAULT_GT_DIR.
    run_id = inject.inject("S8", "order")
    local_gt = inject.LOCAL_DIR / "ground_truth" / f"{run_id}.json"
    assert local_gt.is_file()
    assert not eval_gt.exists()
    inject.clear(run_id)
    assert json.loads(local_gt.read_text())["cleared_at"]

    # Console .local/console/runs/ path is accepted and preserved.
    console_id = inject.inject("S8", "order", gt_dir=console_runs)
    assert (console_runs / f"{console_id}.json").is_file()
    inject.clear(console_id, gt_dir=console_runs)
    assert json.loads((console_runs / f"{console_id}.json").read_text())["cleared_at"]

    # CLI inject without --gt-dir also writes under LOCAL_DIR.
    assert inject.main(["inject", "--scenario", "S8", "--target", "order"]) == 0
    cli_run_id = inject.load_state()["open"]["run_id"]
    assert (inject.LOCAL_DIR / "ground_truth" / f"{cli_run_id}.json").is_file()
    assert not eval_gt.exists()
    inject.clear(cli_run_id)

    # Explicit eval/, non-.local/, LOCAL_DIR root (bundles would escape), .., and symlink escapes are refused.
    patches_before_bad = len(cluster.patches)
    bad_paths = [
        eval_gt,
        outside_gt,
        inject.LOCAL_DIR,
        inject.LOCAL_DIR / "sub" / ".." / ".." / "outside",
        symlink_escape,
    ]
    for bad in bad_paths:
        with pytest.raises(inject.InjectError, match="local-only"):
            inject.inject("S8", "order", gt_dir=bad)
        with pytest.raises(inject.InjectError, match="local-only"):
            inject.run("S8", "order", 60, 120, 30, gt_dir=bad, sleep=clock.sleep, capture=True)
    assert clock.slept == 0
    assert not eval_gt.exists()
    assert not outside_gt.exists()
    assert len(cluster.patches) == patches_before_bad

    # Corrupted open_run pointing outside .local/ is also refused by clear().
    good_id = inject.inject("S8", "order")
    state = inject.load_state()
    outside_gt.mkdir()
    escaped_file = outside_gt / f"{good_id}.json"
    escaped_file.write_text("{}")
    state["open"]["gt_path"] = str(escaped_file)
    inject.save_state(state)
    with pytest.raises(inject.InjectError, match="local-only"):
        inject.clear(good_id)
    assert escaped_file.read_text() == "{}"
    state["open"]["gt_path"] = str(inject.LOCAL_DIR / "ground_truth" / f"{good_id}.json")
    inject.save_state(state)
    inject.clear(good_id)

    # run(..., capture=True) with gt_dir=None routes bundles under LOCAL_DIR/bundles/.
    cap_run_id = inject.run("S8", "order", 60, 120, 30, sleep=clock.sleep, capture=True)
    (call,) = capturer.seen
    out_arg = Path(call["command"][call["command"].index("--out") + 1])
    assert out_arg == (inject.LOCAL_DIR / "bundles" / f"{cap_run_id}.json.gz").resolve()
    assert out_arg.resolve().is_relative_to(inject.LOCAL_DIR.resolve())
    assert not (tmp_path / "fake-eval").exists()


# ------------------------------------------------------------------ S9: a release from the shop repo
S9_NOTE = "ec05ac0 inventory: product discounts"


@pytest.fixture
def shop_repo(tmp_path, monkeypatch):
    """A fake `git` behind subprocess.run: `tags` maps each tag it knows to "<sha> <subject>"."""
    tags = {"inventory-1.8.0": S9_NOTE}
    monkeypatch.setattr(inject, "SHOP_REPO", tmp_path)

    def git(command, **kwargs):
        assert command[:6] == ["git", "-C", str(tmp_path), "log", "-1", "--format=%h %s"]
        note = tags.get(command[6].removeprefix("refs/tags/"))
        return subprocess.CompletedProcess(command, 0 if note else 128, f"{note}\n" if note else "", "")

    monkeypatch.setattr(inject.subprocess, "run", git)
    return tags


@pytest.fixture
def inventory_cluster(cluster, monkeypatch):
    """The fake cluster plus the inventory deployment."""
    state = {"image": "shoplite:inventory-1.7.0",
             "annotation": "750bffb shoplite: first public version", "revision": 1, "patches": []}
    other = inject.kubectl

    def kubectl(*args, stdin=None):
        if args[:3] == ("get", "deployment", "inventory"):
            return json.dumps({
                "metadata": {"annotations": {inject.REVISION_KEY: str(state["revision"])}},
                "spec": {"template": {
                    "metadata": {"annotations": {inject.COMMIT_KEY: state["annotation"]}},
                    "spec": {"containers": [{"name": "inventory", "image": state["image"]}]}}}})
        if args[:3] == ("patch", "deployment", "inventory"):
            template = json.loads(args[args.index("-p") + 1])["spec"]["template"]
            state["patches"].append(template)
            state["image"] = template["spec"]["containers"][0]["image"]
            state["annotation"] = template["metadata"]["annotations"][inject.COMMIT_KEY]
            state["revision"] += 1
            return ""
        if args[:3] == ("rollout", "status", "deployment/inventory"):
            return ""
        return other(*args, stdin=stdin)

    monkeypatch.setattr(inject, "kubectl", kubectl)
    return state


def test_s9_releases_inventory_with_the_tags_commit_and_clear_needs_no_repo(
        inventory_cluster, shop_repo):
    gt_dir = inject.LOCAL_DIR / "gt"
    run_id = inject.inject("S9", "inventory", gt_dir=gt_dir)
    assert inventory_cluster["patches"] == [{
        "metadata": {"annotations": {inject.COMMIT_KEY: S9_NOTE}},
        "spec": {"containers": [{"name": "inventory", "image": "shoplite:inventory-1.8.0"}]}}]
    truth = json.loads((gt_dir / f"{run_id}.json").read_text())
    assert truth["root_cause_service"] == "inventory"
    assert truth["categories"] == ["deployment_regression"]
    assert truth["expected_symptom_services"] == ["order", "gateway"]
    assert truth["root_cause_change"] == "deploy/inventory revision 2"
    assert truth["acceptable_actions"] == ["rollback_deployment:inventory"]
    assert truth["after"] == {"image": "shoplite:inventory-1.8.0", "commit_annotation": S9_NOTE}

    shop_repo.clear()
    inject.clear(run_id, gt_dir=gt_dir)
    assert inventory_cluster["image"] == "shoplite:inventory-1.7.0"
    assert inventory_cluster["annotation"] == "750bffb shoplite: first public version"


def test_s9_without_the_tag_changes_nothing(inventory_cluster, shop_repo):
    shop_repo.clear()
    with pytest.raises(inject.InjectError, match="no tag inventory-1.8.0"):
        inject.inject("S9", "inventory", gt_dir=inject.LOCAL_DIR / "gt")
    assert inventory_cluster["patches"] == []
    assert inject.load_state() == {"open": None}


def test_s9_never_writes_into_eval(inventory_cluster, shop_repo, tmp_path):
    with pytest.raises(inject.InjectError, match="local-only"):
        inject.inject("S9", "inventory", gt_dir=tmp_path / "elsewhere")
    assert inventory_cluster["patches"] == []
