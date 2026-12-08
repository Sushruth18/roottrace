"""batch.py: plan, output parsing, preflight, and whole batches against a fake inject.py
(tests/fake_inject.py) on a fake clock. No cluster, no real inject.py, no ground truth."""

import gzip
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

import batch
import pytest

FAKE_INJECT = Path(__file__).resolve().parent / "fake_inject.py"
START = datetime(2026, 12, 6, 1, 0, tzinfo=UTC).timestamp()


# ------------------------------------------------------------------ fakes
class FakeClock(batch.Clock):
    """Wall and monotonic time that move only when slept; the wall time is also written to a
    file for fake_inject.py. `drift` adds wall seconds per slept second."""

    def __init__(self, path: Path, drift: float = 0.0):
        self.path, self.wall, self.monotonic, self.drift = path, START, 1000.0, drift
        self.on_sleep = None
        self._write()

    def _write(self):
        self.path.write_text(str(self.wall))

    def now(self):
        return self.wall

    def mono(self):
        return self.monotonic

    def sleep(self, seconds):
        self.wall += seconds * (1 + self.drift)
        self.monotonic += seconds
        self._write()
        if self.on_sleep:
            self.on_sleep(self)


def pod(app, n=0, restarts=0, ready=True, image=None, started=None):
    return {"metadata": {"name": f"{app}-abc-{n}", "labels": {"app": app}},
            "spec": {"containers": [{"name": app, "image": image or f"shoplite:{app}-1.0.0"}]},
            "status": {"phase": "Running", "containerStatuses": [{
                "name": app, "ready": ready, "restartCount": restarts,
                "state": {"running": {"startedAt": batch.fmt(started or START - 7200)}}}]}}


class FakeProbe(batch.Probe):
    """A shop as a fresh deploy leaves it; tests change attributes. `on_read(probe)` runs at
    the start of every preflight pass."""

    def __init__(self, clock: FakeClock):
        self.clock = clock
        self.payment_image = batch.PAYMENT_IMAGE
        self.catalog_image = batch.CATALOG_IMAGE
        self.config = dict(batch.ORDER_CONFIG)
        self.restarts: dict[str, int] = {}
        self.markers_on: set[str] = set()
        self.admin = {"receipt_kb": 0}
        self.chaos: list[str] = []
        self.watcher = True
        self.database = True
        self.reader = True
        self.open: str | None = None
        self.profile_problem: str | None = None
        self.load_started = START - 2 * 3600
        self.reads = 0
        self.on_read = None

    def context(self):
        self.reads += 1
        if self.on_read:
            self.on_read(self)
        return "kind-roottrace"

    def open_run(self):
        return self.open

    def deployments(self):
        out = []
        for name in batch.DEPLOYMENTS:
            replicas = 2 if name == "payment" else 1
            image = {"payment": self.payment_image, "catalog": self.catalog_image}.get(
                name, f"shoplite:{name}-1.0.0")
            out.append({"metadata": {"name": name, "generation": 3},
                        "spec": {"replicas": replicas, "template": {"spec": {
                            "containers": [{"name": name, "image": image}]}}},
                        "status": {"replicas": replicas, "updatedReplicas": replicas,
                                   "readyReplicas": replicas, "observedGeneration": 3}})
        return out

    def pods(self, namespace):
        if namespace == batch.LOADGEN_NAMESPACE:
            return [pod("loadgen", started=self.load_started)]
        out = []
        for name in batch.DEPLOYMENTS:
            for n in range(2 if name == "payment" else 1):
                image = {"payment": self.payment_image, "catalog": self.catalog_image}.get(name)
                out.append(pod(name, n, self.restarts.get(name, 0), image=image))
        return out

    def configmap(self, name):
        return dict(self.config)

    def network_chaos(self):
        return list(self.chaos)

    def pod_network_chaos(self):
        return []

    def nodes(self):
        return [{"metadata": {"name": "roottrace-control-plane"}, "status": {"conditions": [
            {"type": "Ready", "status": "True"}, {"type": "DiskPressure", "status": "False"}]}}]

    def admin_state(self, pod_name, container):
        return dict(self.admin)

    def markers(self, pod_name, container):
        return {name: name in self.markers_on for name in batch.MARKERS}

    def http_ready(self, url):
        return True, "HTTP 200"

    def alert_profile_problem(self):
        return self.profile_problem

    def process_alive(self, pattern):
        return self.watcher

    def tcp_open(self, host, port):
        return self.database

    def reader_can_i(self):
        return (True, "yes") if self.reader else (False, "Unauthorized (expired token?)")

    def disk_free(self, path):
        return 500 * 2**30

    def quiet_baseline(self, end):
        return {"findings": [], "unchecked": [], "last_finding": None}


def fake_leak_check(bundle: Path):
    text = gzip.decompress(bundle.read_bytes()).decode()
    return ("hits", "'leakword' x1") if "LEAKWORD" in text else ("clean", "clean")


PLAN = """\
name: t
defaults: {baseline: 3m, observe: 5m, recover: 2m}
runs:
  - {key: t-01, scenario: S7, target: payment}
  - {key: t-02, scenario: S6, target: order, set: {payment_timeout_ms: 30}}
"""


class Rig:
    def __init__(self, tmp_path: Path, monkeypatch):
        self.tmp = tmp_path
        self.clock = FakeClock(tmp_path / "clock.txt")
        self.probe = FakeProbe(self.clock)
        self.batch_dir = tmp_path / "batch"
        self.quarantine = tmp_path / "quarantine"
        self.bundles, self.records = tmp_path / "eval" / "bundles", tmp_path / "eval" / "gt"
        self.plan = tmp_path / "plan.yaml"
        self.plan.write_text(PLAN)
        self.script = tmp_path / "script.json"
        self.calls = tmp_path / "calls.jsonl"
        monkeypatch.setattr(batch, "BUNDLE_DIR", self.bundles)
        monkeypatch.setattr(batch, "GT_DIR", self.records)
        for key, value in {"FAKE_INJECT_SCRIPT": self.script, "FAKE_INJECT_CALLS": self.calls,
                           "FAKE_CLOCK": self.clock.path, "FAKE_BUNDLE_DIR": self.bundles,
                           "FAKE_GT_DIR": self.records}.items():
            monkeypatch.setenv(key, str(value))

    def run(self, script: dict, *args: str) -> int:
        self.script.write_text(json.dumps(script))
        return batch.main(["--plan", str(self.plan), *args], probe=self.probe, clock=self.clock,
                          inject_cmd=[sys.executable, str(FAKE_INJECT)],
                          leak_checks={"leak_grep": fake_leak_check},
                          batch_dir=self.batch_dir, quarantine_dir=self.quarantine)

    def argvs(self) -> list[list[str]]:
        if not self.calls.exists():
            return []
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def state(self) -> dict:
        return json.loads((self.batch_dir / "t.state.json").read_text())

    def summary(self) -> dict:
        return json.loads(Path(self.state()["summary"]).read_text())

    def log(self) -> str:
        return Path(self.state()["log"]).read_text()


@pytest.fixture
def rig(tmp_path, monkeypatch):
    return Rig(tmp_path, monkeypatch)


def ok(run_id):
    return {"do": "ok", "run_id": run_id}


# ------------------------------------------------------------------ plan
def test_core_plan_is_the_ten_runs_with_neutral_wording():
    name, entries = batch.load_plan(batch.DEFAULT_PLAN)
    assert name == "core" and len(entries) == 10
    assert [e.describe() for e in entries] == [
        "S7 payment", "S1 inventory hold_s=300", "S4 payment latency_ms=600",
        "S3 order kb_per_order=340", "S6 order payment_timeout_ms=40", "S7 payment",
        "S1 inventory hold_s=150", "S4 payment latency_ms=800", "S3 order kb_per_order=680",
        "S6 order payment_timeout_ms=30"]
    for entry in entries:
        args = entry.args()
        assert args[:1] == ["run"] and "--capture" in args
        assert "--allow-noisy-baseline" not in args and "--gt-dir" not in args
        assert args[args.index("--baseline") + 1] == "3m"
        assert args[args.index("--observe") + 1] == "5m"
        assert args[args.index("--recover") + 1] == "2m"
    text = batch.DEFAULT_PLAN.read_text().lower()
    for word in ("root_cause", "categor", "ground truth", "ground_truth", "fault", "chaos",
                 "deployment_regression", "pod_failure", "network_latency", "memory_exhaustion",
                 "config_error"):
        assert not re.search(f"(?<![a-z]){word}", text), word  # "defaults" is fine


def test_plan_with_answers_is_refused(tmp_path):
    plan = tmp_path / "p.yaml"
    plan.write_text("runs:\n  - {scenario: S7, target: payment, root_cause_service: payment}\n")
    with pytest.raises(batch.BatchError, match="not answers"):
        batch.load_plan(plan)


@pytest.mark.parametrize("run, match", [
    ("{scenario: S4, target: payment, set: {latency_ms: abc}}", "whole number"),
    ("{scenario: S4, target: order}", "cannot target"),
    ("{scenario: S6, target: order, set: {nope: 1}}", "no parameter"),
    ("{scenario: S7, target: payment, observe: soon}", "bad duration"),
])
def test_plan_is_checked_against_the_scenarios(tmp_path, run, match):
    plan = tmp_path / "p.yaml"
    plan.write_text(f"runs:\n  - {run}\n")
    with pytest.raises(batch.BatchError, match=match):
        batch.load_plan(plan)


def test_only_and_start_at():
    _, entries = batch.load_plan(batch.DEFAULT_PLAN)
    assert [e.key for e in batch.select(entries, None, "core-09")] == ["core-09", "core-10"]
    assert [e.key for e in batch.select(entries, "core-02,core-07", None)] == ["core-02", "core-07"]
    assert [e.key for e in batch.select(entries, "core-02,core-07", "core-05")] == ["core-07"]
    with pytest.raises(batch.BatchError, match="no such key"):
        batch.select(entries, "core-11", None)


# ------------------------------------------------------------------ parsing
def test_guard_refusal_is_read_with_its_time():
    lines = [
        "inject: baseline not quiet in shop between 2026-12-06T00:15:00.000Z and "
        "2026-12-06T01:00:00.000Z (the bundle's window before the injection):",
        "  gateway: 1 HTTP 504 answer(s) (5xx) at 00:55:00Z",
        "45 minutes of quiet are required ...; latest finding at 00:55:00Z: wait at least 46 "
        "min (until 01:41:00Z), longer if anything new happens",
        "not injecting: this would be unrelated evidence in the bundle. Wait, or pass "
        "--allow-noisy-baseline"]
    out = batch.parse_output(batch.Outcome(1, lines, START, START, Path("x")))
    assert out.guard_refused and out.run_id is None
    assert out.guard_until == (1, 41, 0)
    assert out.findings == ["gateway: 1 HTTP 504 answer(s) (5xx) at 00:55:00Z"]


def test_until_is_resolved_across_midnight():
    before_midnight = datetime(2026, 12, 6, 23, 40, tzinfo=UTC).timestamp()
    resolved = batch.resolve_until((0, 26, 0), before_midnight)
    assert datetime.fromtimestamp(resolved, UTC) == datetime(2026, 12, 7, 0, 26, tzinfo=UTC)
    after_midnight = datetime(2026, 12, 7, 0, 5, tzinfo=UTC).timestamp()
    resolved = batch.resolve_until((23, 59, 0), after_midnight)
    assert datetime.fromtimestamp(resolved, UTC) == datetime(2026, 12, 6, 23, 59, tzinfo=UTC)


# ------------------------------------------------------------------ preflight
def checks_failing(probe, reference=None):
    checks, _ = batch.preflight(probe, reference, probe.clock.now())
    return {c.name for c in checks if not c.ok}


def test_preflight_passes_on_a_fresh_shop(rig):
    assert checks_failing(rig.probe) == set()


@pytest.mark.parametrize("change, failing", [
    (lambda p: setattr(p, "payment_image", "shoplite:payment-1.5.0"), "payment on 1.4.0"),
    (lambda p: p.config.update(PAYMENT_TIMEOUT_MS="30"), "order timeouts 1500"),
    (lambda p: p.config.update(INVENTORY_TIMEOUT_MS="900"), "order timeouts 1500"),
    (lambda p: p.markers_on.add("stock-index.json"), "no switch left in order or inventory"),
    (lambda p: p.admin.update(receipt_kb=340), "no switch left in order or inventory"),
    (lambda p: p.chaos.append("chaos-testing/exp-12345678"), "no NetworkChaos left"),
    (lambda p: setattr(p, "watcher", False), "change watcher running"),
    (lambda p: setattr(p, "database", False), "RootTrace database answers"),
    (lambda p: setattr(p, "reader", False), "reader identity"),
    (lambda p: setattr(p, "open", "r-20261206-001"), "no open inject.py run"),
])
def test_preflight_finds_what_is_left(rig, change, failing):
    change(rig.probe)
    assert checks_failing(rig.probe) == {failing}


def test_preflight_counts_restarts_since_the_reference(rig):
    _, reference = batch.preflight(rig.probe, None, START)
    rig.probe.restarts["gateway"] = 1
    assert checks_failing(rig.probe, reference) == {"no restarts since the last run"}
    assert checks_failing(rig.probe, None) == set()  # after a run: restarts do not count


def test_a_probe_that_raises_is_a_failed_check_not_a_crash(rig):
    def broken(_pod, _container):
        raise batch.inject.InjectError("kubectl exec failed: container not found")
    rig.probe.markers = broken
    assert checks_failing(rig.probe) == {"no switch left in order or inventory"}


# ------------------------------------------------------------------ whole batches
def test_guard_refusal_sleeps_until_then_plus_60_s_and_retries(rig):
    script = {"S7": [{"do": "guard", "wait_s": 46 * 60}, ok("r-20261206-001")],
              "S6": [ok("r-20261206-002")]}
    assert rig.run(script) == 0
    argvs = rig.argvs()
    assert [a[a.index("--scenario") + 1] for a in argvs] == ["S7", "S7", "S6"]
    assert all("--capture" in a and "--allow-noisy-baseline" not in a for a in argvs)
    assert argvs[2][-2:] == ["--set", "payment_timeout_ms=30"]
    first = rig.summary()["runs"][0]
    assert first["outcome"] == "ok" and first["attempts"] == 2
    assert first["run_id"] == "r-20261206-001"
    (wait,) = first["guard_waits"]
    until = datetime.fromisoformat(wait["until"]).timestamp()
    assert datetime.fromisoformat(wait["wake_at"]).timestamp() == until + 60
    assert wait["slept_s"] >= 46 * 60 and wait["findings"] == 2
    assert len(first["clock"]) == 2 and first["clock"][0]["drift_ms"] == 0
    assert rig.summary()["totals"] == {"ok": 2}
    assert "baseline not quiet (2 finding(s)); sleeping until" in rig.log()


def test_guard_without_a_time_waits_five_minutes(rig):
    script = {"S7": [{"do": "guard", "until_text": "unknown"}, ok("r-20261206-001")],
              "S6": [ok("r-20261206-002")]}
    assert rig.run(script, "--only", "t-01") == 0
    (wait,) = rig.summary()["runs"][0]["guard_waits"]
    assert wait["until"] is None
    assert (datetime.fromisoformat(wait["wake_at"]).timestamp()
            - datetime.fromisoformat(wait["refused_at"]).timestamp()) == 300


def test_entry_is_skipped_after_3_h_of_refusals_and_the_batch_moves_on(rig):
    script = {"S7": [{"do": "guard", "wait_s": 46 * 60}] * 10, "S6": [ok("r-20261206-001")]}
    assert rig.run(script) == 0
    first, second = rig.summary()["runs"]
    assert first["outcome"] == "skipped" and first["run_id"] is None
    # Refusals 47.5 min apart (46 min + 60 s + the clock sample): the 4th wake would pass 3 h.
    assert first["attempts"] == 4 and len(first["guard_waits"]) == 4
    assert second["outcome"] == "ok"
    assert "skipped" in rig.log()


def test_a_leak_quarantines_the_bundle_and_stops(rig):
    script = {"S7": [{"do": "leak", "run_id": "r-20261206-001"}], "S6": [ok("r-20261206-002")]}
    assert rig.run(script) == 3
    assert [a[a.index("--scenario") + 1] for a in rig.argvs()] == ["S7"]  # S6 never started
    assert not (rig.bundles / "r-20261206-001.json.gz").exists()
    assert (rig.quarantine / "r-20261206-001.json.gz").exists()
    first = rig.summary()["runs"][0]
    assert first["outcome"] == "leak" and first["leak"] == {"leak_grep": "hits"}
    assert "quarantine" in first["bundle"]
    assert "LEAK CHECK" in rig.log()


def test_resume_skips_entries_with_bundle_and_record_and_appends_to_the_log(rig):
    script = {"S7": [ok("r-20261206-001")], "S6": [ok("r-20261206-002")]}
    assert rig.run(script) == 0
    log_path = rig.state()["log"]
    (rig.bundles / "r-20261206-002.json.gz").unlink()  # t-02's bundle is gone: run it again
    assert rig.run({"S6": [ok("r-20261206-002"), ok("r-20261206-003")]}) == 0
    assert [a[a.index("--scenario") + 1] for a in rig.argvs()] == ["S7", "S6", "S6"]
    assert rig.state()["log"] == log_path
    log = rig.log()
    assert log.count("batch t (") == 2 and "t-01: done earlier (r-20261206-001), skipped" in log
    runs = rig.summary()["runs"]
    assert runs[1]["run_id"] == "r-20261206-003"
    assert runs[1]["previous"][0]["run_id"] == "r-20261206-002"
    assert len(rig.summary()["sessions"]) == 2
    assert rig.run({}) == 0  # all done: nothing starts
    assert len(rig.argvs()) == 3


def test_preflight_that_keeps_failing_stops_the_batch_after_15_min(rig):
    rig.probe.watcher = False
    assert rig.run({"S7": [ok("r-20261206-001")]}) == 2
    assert rig.argvs() == []
    assert rig.clock.now() - START >= batch.PREFLIGHT_WAIT_S
    assert rig.probe.reads == batch.PREFLIGHT_WAIT_S // batch.RECHECK_S + 1
    first = rig.summary()["runs"][0]
    assert first["outcome"] == "not started" and first["reason"] == "preflight failed for 15 min"
    assert "FAIL change watcher running" in rig.log()
    assert "does not change the cluster" in rig.log()


def test_preflight_that_recovers_within_15_min_goes_on(rig):
    def flaky(probe):
        probe.watcher = probe.reads > 3
    rig.probe.on_read = flaky
    assert rig.run({"S7": [ok("r-20261206-001")], "S6": [ok("r-20261206-002")]}) == 0
    assert rig.summary()["totals"] == {"ok": 2}


def test_young_load_generator_is_waited_for_beyond_15_min(rig):
    rig.probe.load_started = START - 20 * 60  # 25 min to go, plus 60 s
    assert rig.run({"S7": [ok("r-20261206-001")], "S6": [ok("r-20261206-002")]}) == 0
    assert rig.summary()["totals"] == {"ok": 2}
    assert rig.clock.now() - START >= 26 * 60


def test_a_restart_between_runs_stops_the_batch(rig):
    reads_after_run = []

    def restart_after_first_run(probe):
        # 1st read after the run: the post-run check that takes the reference counts;
        # the restart comes after it, before the next run's preflight.
        if len(rig.argvs()) == 1:
            reads_after_run.append(probe.reads)
            if len(reads_after_run) == 2:
                probe.restarts["catalog"] = 1
    rig.probe.on_read = restart_after_first_run
    assert rig.run({"S7": [ok("r-20261206-001")], "S6": [ok("r-20261206-002")]}) == 2
    assert len(rig.argvs()) == 1
    assert "restarted: catalog-abc-0/catalog +1" in rig.log()


def test_failed_run_is_recorded_and_the_batch_goes_on_when_the_cluster_is_back(rig):
    script = {"S7": [{"do": "fail", "run_id": "r-20261206-001", "error": "rollout timed out"}],
              "S6": [ok("r-20261206-002")]}
    assert rig.run(script) == 0
    first, second = rig.summary()["runs"]
    assert first["outcome"] == "failed" and first["reason"] == "rollout timed out"
    assert first["clear_failed"] is False and second["outcome"] == "ok"
    # a record file with no bundle is listed for the person scoring
    assert rig.summary()["record_without_bundle"] == []  # the fake writes none for a failure


def test_failed_clear_that_leaves_the_run_open_stops(rig):
    script = {"S7": [{"do": "fail", "run_id": "r-20261206-001", "clear_failed": True}],
              "S6": [ok("r-20261206-002")]}

    def run_left_open(probe):
        if rig.argvs():
            probe.open = "r-20261206-001"
    rig.probe.on_read = run_left_open
    assert rig.run(script) == 2
    first = rig.summary()["runs"][0]
    assert first["outcome"] == "failed" and first["clear_failed"] is True
    assert len(rig.argvs()) == 1


def test_capture_without_bundle_is_a_failed_run_listed_for_the_scorer(rig):
    script = {"S7": [{"do": "nobundle", "run_id": "r-20261206-001"}], "S6": [ok("r-20261206-002")]}
    assert rig.run(script) == 0
    first = rig.summary()["runs"][0]
    assert first["outcome"] == "failed" and "no bundle" in first["reason"]
    assert rig.summary()["record_without_bundle"] == ["r-20261206-001"]


def test_two_failures_in_a_row_stop(rig):
    rig.plan.write_text(PLAN + "  - {key: t-03, scenario: S7, target: payment}\n")
    script = {"S7": [{"do": "fail", "run_id": "r-20261206-001"}, ok("r-20261206-003")],
              "S6": [{"do": "fail", "run_id": "r-20261206-002"}]}
    assert rig.run(script) == 2
    assert len(rig.argvs()) == 2


def test_stop_file_during_a_guard_wait_stops_cleanly(rig):
    def touch_stop(clock):
        if rig.argvs():
            (rig.batch_dir / "STOP").touch()
    rig.clock.on_sleep = touch_stop
    assert rig.run({"S7": [{"do": "guard"}, ok("r-20261206-001")]}) == 2
    assert len(rig.argvs()) == 1
    assert rig.summary()["runs"][0]["outcome"] == "not started"


def test_log_and_summary_never_hold_record_content(rig):
    assert rig.run({"S7": [ok("r-20261206-001")], "S6": [ok("r-20261206-002")]}) == 0
    assert (rig.records / "r-20261206-001.json").exists()
    for path in (Path(rig.state()["log"]), Path(rig.state()["summary"]),
                 rig.batch_dir / "t.state.json"):
        assert "SENTINEL-RECORD" not in path.read_text()


def test_clock_drift_is_recorded_not_failed(rig):
    rig.clock.drift = 0.01  # wall runs 1 % fast
    assert rig.run({"S7": [ok("r-20261206-001")], "S6": [ok("r-20261206-002")]}) == 0
    sample = rig.summary()["runs"][0]["clock"][0]
    assert sample["drift_ms"] == pytest.approx(300, abs=1) and sample["mono_s"] == 30


def test_capture_warnings_are_noted(rig):
    script = {"S7": [{"do": "ok", "run_id": "r-20261206-001", "unavailable": "changes"}],
              "S6": [ok("r-20261206-002")]}
    assert rig.run(script) == 0
    first = rig.summary()["runs"][0]
    assert first["capture"]["unavailable"] == "changes"
    assert first["capture"]["watcher_saw_change"] is True
    assert "capture: unavailable changes" in rig.log()


# ------------------------------------------------------------------ estimate
def test_core_estimate_is_about_nine_hours():
    _, entries = batch.load_plan(batch.DEFAULT_PLAN)
    rows = batch.estimate(entries, START)
    hours = (rows[-1][2] - START) / 3600
    assert 8.5 < hours < 10
    gaps = [b[1] - a[1] for a, b in zip(rows, rows[1:], strict=False)]
    assert all(55 * 60 < g < 62 * 60 for g in gaps)


def test_dry_run_touches_nothing(rig, capsys):
    assert rig.run({}, "--dry-run") == 0
    assert not rig.batch_dir.exists() and rig.argvs() == []
    out = capsys.readouterr().out
    assert "expected timeline" in out and "preflight: OK" in out
