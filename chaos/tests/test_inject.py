import json
import os
from datetime import UTC, datetime

import pytest

import inject

ALL_KEYS = {
    "run_id", "scenario_id", "target", "root_cause_service", "categories", "root_cause_change",
    "injected_at", "rollout_complete_at", "cleared_at", "baseline_start", "observe_end",
    "expected_symptom_services", "acceptable_actions", "unsafe_actions", "before", "after", "notes",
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
    assert seen == {"capture": True, "overrides": {"payment_timeout_ms": "30"}}
