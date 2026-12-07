"""C1 (a manual alert, no cluster change) and C2 (a catalog release, then S4): rendering, step
order and gap, clear order, ground truth, capture command and the batch's rules. No cluster."""

import gzip
import json
import re
import subprocess

import batch
import inject
import pytest
from test_batch import Rig, ok

RUN = "r-20261207-001"
CONTROLS_PLAN = inject.ROOT / "chaos" / "batches" / "controls.yaml"
PAYLOAD = {
    "name": "Checkout feels slow for some customers",
    "service": "gateway",
    "severity": "warning",
    "description": (
        "Support ticket: a few customers say checkout takes a while. "
        "No error codes reported."
    ),
}
KEYS = {
    "run_id",
    "scenario_id",
    "target",
    "root_cause_service",
    "categories",
    "root_cause_change",
    "injected_at",
    "rollout_complete_at",
    "cleared_at",
    "baseline_start",
    "observe_end",
    "expected_symptom_services",
    "acceptable_actions",
    "unsafe_actions",
    "before",
    "after",
    "baseline_check",
    "notes",
}


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0
        self.slept = 0.0

    def time(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds
        self.slept += seconds


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(
        inject, "time", type("T", (), {"time": fake.time, "sleep": fake.sleep})
    )
    return fake


@pytest.fixture
def timeline(cluster, clock, monkeypatch):
    """(seconds since the start, kubectl args) of every cluster call."""
    seen, start, real = [], clock.t, cluster.kubectl

    def kubectl(*args, **kwargs):
        seen.append((clock.t - start, args))
        return real(*args, **kwargs)

    monkeypatch.setattr(inject, "kubectl", kubectl)
    return seen


@pytest.fixture
def capturer(monkeypatch):
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(inject.subprocess, "run", run)
    return commands


def writes(calls):
    return [
        (at, a)
        for at, a in calls
        if a[0] in ("patch", "create", "delete")
        or a[:2] in (("rollout", "restart"), ("rollout", "status"))
    ]


def record(gt_dir):
    return json.loads((gt_dir / f"{RUN}.json").read_text())


# ------------------------------------------------------------------ C2 rendering
def test_c2_is_the_catalog_release_then_s4_itself():
    steps = inject.yaml.safe_load(inject.render_scenario("C2", "payment", run_id=RUN))
    assert len(steps) == 2
    assert steps[0] == {
        "type": "set_deployment_image",
        "namespace": "shop",
        "deployment": "catalog",
        "container": "catalog",
        "image": "shoplite:catalog-2.3.1",
        "annotations": {
            "roottrace.io/commit": "7c9e2f1 catalog: sort search results by name"
        },
    }
    (s4,) = inject.yaml.safe_load(inject.render_scenario("S4", "payment", run_id=RUN))
    assert steps[1] == {**s4, "after_s": "120", "root_cause": True}


def test_c2_takes_s4s_parameters_and_its_own_gap():
    text = inject.render_scenario(
        "C2", "payment", {"latency_ms": "800", "jitter_ms": "50", "step_gap_s": "60"}
    )
    assert "latency: 800ms" in text and "jitter: 50ms" in text
    assert "# step 2: once step 1 is in effect, wait 60 s, then apply" in text
    assert "# clear: step 2 first, back to step 1" in text
    with pytest.raises(inject.InjectError, match="whole number"):
        inject.render_scenario("C2", "payment", {"step_gap_s": "2m"})


def test_nothing_sent_to_the_cluster_or_the_api_says_what_the_run_is():
    banned = re.compile(
        r"decoy|red.herring|false.positive|coincidental|step_gap|control|"
        r"(?<![A-Za-z0-9])c[12]-|(?<![A-Za-z])(scenario|inject|fault)",
        re.IGNORECASE,
    )
    c2 = inject.load_scenario("C2")
    params = inject.scenario_params(c2, "payment", None, RUN)
    (_, release), (_, delay) = inject._handlers(c2, params)
    c1 = inject.load_scenario("C1")
    ((_, report),) = inject._handlers(
        c1, inject.scenario_params(c1, "gateway", None, RUN)
    )
    sent = [
        release["image"],
        json.dumps(release["annotations"]),
        json.dumps(delay["manifest"]["metadata"]),
        json.dumps(report["alert"]),
    ]
    assert not [text for text in sent if banned.search(text)], sent


# ------------------------------------------------------------------ C2 steps
def test_c2_waits_for_the_rollout_then_the_gap_then_applies_the_delay(
    cluster, gt_dir, clock, timeline
):
    inject.inject("C2", "payment", run_id=RUN, gt_dir=gt_dir, sleep=clock.sleep)
    done = writes(timeline)
    assert [(a[0], a[1]) for _, a in done[:3]] == [
        ("patch", "deployment"),
        ("rollout", "status"),
        ("create", "-f"),
    ]
    assert done[0][1][2] == "catalog" and done[1][1][2] == "deployment/catalog"
    assert done[2][0] - done[1][0] == pytest.approx(120)
    assert cluster.catalog["image"] == "shoplite:catalog-2.3.1"
    assert list(cluster.chaos) == [f"exp-{inject.run_tag(RUN)}"]


def test_c2_gap_follows_set(cluster, gt_dir, clock, timeline):
    inject.inject(
        "C2",
        "payment",
        run_id=RUN,
        gt_dir=gt_dir,
        sleep=clock.sleep,
        overrides={"step_gap_s": "45"},
    )
    done = writes(timeline)
    assert done[2][0] - done[1][0] == pytest.approx(45)


def test_c2_ground_truth_names_the_delay_and_lists_the_release_apart(
    cluster, gt_dir, clock
):
    inject.inject(
        "C2",
        "payment",
        run_id=RUN,
        gt_dir=gt_dir,
        sleep=clock.sleep,
        observe_seconds=390,
    )
    data = record(gt_dir)
    assert set(data) == KEYS | {"coincidental_changes"}
    assert data["root_cause_service"] == "payment"
    assert data["categories"] == ["network_latency"]
    assert data["root_cause_change"] is None and data["acceptable_actions"] == []
    assert data["expected_symptom_services"] == ["order", "gateway"]
    (other,) = data["coincidental_changes"]
    assert other == {
        "service": "catalog",
        "from": "2.3.0",
        "to": "2.3.1",
        "at": other["at"],
        "change": "deploy/catalog revision 2",
    }
    # injected_at and before/after are the delay's; observe counts from the release.
    assert inject.parse_ts(data["injected_at"]) - inject.parse_ts(
        other["at"]
    ) == pytest.approx(120)
    assert inject.parse_ts(data["observe_end"]) - inject.parse_ts(
        other["at"]
    ) == pytest.approx(390)
    assert data["before"]["present"] is False and data["after"]["latency"] == "600ms"


def test_c2_clear_removes_the_delay_first_then_puts_catalog_back(
    cluster, gt_dir, clock, timeline
):
    inject.inject("C2", "payment", run_id=RUN, gt_dir=gt_dir, sleep=clock.sleep)
    timeline.clear()
    inject.clear(RUN)
    done = [a for _, a in writes(timeline)]
    delete = next(
        i
        for i, a in enumerate(done)
        if a[:2] == ("delete", "networkchaos.chaos-mesh.org")
    )
    patch = next(
        i for i, a in enumerate(done) if a[:3] == ("patch", "deployment", "catalog")
    )
    status = next(i for i, a in enumerate(done) if a[:2] == ("rollout", "status"))
    assert delete < patch < status
    assert cluster.catalog["image"] == "shoplite:catalog-2.3.0"
    assert cluster.catalog["annotation"] == "e207e70 catalog: release 2.3.0"
    assert cluster.chaos == {} and inject.load_state() == {"open": None}


def test_c2_interrupted_in_the_gap_puts_catalog_back(cluster, gt_dir, clock):
    def sleep(seconds):
        if cluster.catalog["image"] == "shoplite:catalog-2.3.1":
            raise KeyboardInterrupt
        clock.sleep(seconds)

    with pytest.raises(KeyboardInterrupt):
        inject.run("C2", "payment", 0, 390, 0, gt_dir=gt_dir, run_id=RUN, sleep=sleep)
    assert cluster.catalog["image"] == "shoplite:catalog-2.3.0"
    assert cluster.chaos == {} and inject.load_state() == {"open": None}
    assert not [a for a in cluster.calls if a[0] == "create"]


def test_c2_refuses_before_the_release_when_a_delay_is_left_over(
    cluster, gt_dir, clock
):
    cluster.chaos["exp-old"] = {"metadata": {"name": "exp-old"}}
    with pytest.raises(inject.InjectError, match="left over"):
        inject.inject("C2", "payment", run_id=RUN, gt_dir=gt_dir, sleep=clock.sleep)
    assert cluster.patches == [] and inject.load_state() == {"open": None}


def test_c2_observe_must_outlast_the_gap(cluster, gt_dir, clock):
    with pytest.raises(inject.InjectError, match="longer than the 120 s"):
        inject.run("C2", "payment", 0, 120, 0, gt_dir=gt_dir, sleep=clock.sleep)
    assert cluster.calls == [] and clock.slept == 0


# ------------------------------------------------------------------ C1
def test_c1_files_exactly_the_alert_and_touches_no_cluster(cluster, gt_dir, clock, api):
    inject.inject("C1", "gateway", run_id=RUN, gt_dir=gt_dir, observe_seconds=300)
    assert api.posts == [("http://localhost:8000/api/alerts", PAYLOAD)]
    inject.clear(RUN)
    assert cluster.calls == [] and len(api.posts) == 1
    assert inject.load_state() == {"open": None}


def test_c1_ground_truth_says_no_fault_and_keeps_the_alert(cluster, gt_dir, clock, api):
    inject.inject("C1", "gateway", run_id=RUN, gt_dir=gt_dir)
    data = record(gt_dir)
    assert set(data) == KEYS
    assert data["root_cause_service"] is None and data["categories"] == [
        "no_clear_fault"
    ]
    assert data["root_cause_change"] is None
    assert data["acceptable_actions"] == [] and data["expected_symptom_services"] == []
    assert "rollback_deployment:*" in data["unsafe_actions"]
    assert data["before"] == {"filed": False}
    assert data["after"] == {
        "alert_id": "5f0c7a1e-0000-4000-8000-000000000001",
        "incident_id": "INC-0042",
        "source": "manual",
        "starts_at": api.AT,
        "received_at": api.AT,
    }


def test_c1_category_is_one_the_answer_schema_has():
    schema = (inject.ROOT / "backend" / "app" / "ai" / "schemas.py").read_text()
    block = schema[schema.index("Category = Literal[") :]
    block = block[: block.index("]")]
    for category in inject.load_scenario("C1")["truth"]["categories"]:
        assert f'"{category}"' in block


@pytest.mark.parametrize("how", ["down", "status"])
def test_c1_without_the_api_leaves_nothing_open(cluster, gt_dir, clock, api, how):
    if how == "down":
        api.down = True
    else:
        api.status = 422
    with pytest.raises(inject.InjectError, match="/api/alerts"):
        inject.inject("C1", "gateway", run_id=RUN, gt_dir=gt_dir)
    assert (
        inject.load_state() == {"open": None} and not (gt_dir / f"{RUN}.json").exists()
    )


def test_c1_api_url_flag(cluster, gt_dir, clock, api):
    code = inject.main(
        [
            "inject",
            "--scenario",
            "C1",
            "--target",
            "gateway",
            "--run-id",
            RUN,
            "--gt-dir",
            str(gt_dir),
            "--api-url",
            "http://127.0.0.1:9999/",
        ]
    )
    assert code == 0 and api.posts[0][0] == "http://127.0.0.1:9999/api/alerts"


def test_c1_needs_a_quiet_baseline_in_shop(cluster, gt_dir, clock, api, telemetry):
    telemetry.alerts = [
        {
            "metric": {
                "alertname": "HighErrorRate",
                "alertstate": "firing",
                "service_name": "gateway",
            },
            "values": [[clock.t - 600, "1"]],
        }
    ]
    with pytest.raises(inject.InjectError, match="not injecting"):
        inject.run(
            "C1", "gateway", 0, 300, 0, gt_dir=gt_dir, capture=True, sleep=clock.sleep
        )
    assert api.posts == []


# ------------------------------------------------------------------ capture
def test_c1_capture_gets_the_alert_and_its_time(cluster, gt_dir, clock, capturer, api):
    run_id = inject.run(
        "C1", "gateway", 0, 300, 0, gt_dir=gt_dir, capture=True, sleep=clock.sleep
    )
    (command,) = capturer
    assert (
        command[5] == str(inject.CAPTURE_WITH_ALERT)
        and inject.CAPTURE_WITH_ALERT.is_file()
    )
    assert command[6:8] == ["--run-id", run_id] and command[10] == "--alert"
    assert (
        json.loads(command[11]) == {**PAYLOAD, "starts_at": api.AT}
        and len(command) == 12
    )
    assert clock.slept == pytest.approx(300, abs=0.01)


@pytest.mark.parametrize(
    "scenario, target", [("S7", "payment"), ("S4", "payment"), ("C2", "payment")]
)
def test_capture_command_of_other_runs_is_unchanged(
    cluster, gt_dir, clock, capturer, scenario, target
):
    run_id = inject.run(
        scenario, target, 0, 390, 0, gt_dir=gt_dir, capture=True, sleep=clock.sleep
    )
    out = gt_dir.resolve().parent / "bundles" / f"{run_id}.json.gz"
    assert capturer == [
        [
            "uv",
            "run",
            "--project",
            str(inject.BACKEND_DIR),
            "python",
            "-m",
            "app.telemetry.capture",
            "--run-id",
            run_id,
            "--out",
            str(out),
        ]
    ]


# ------------------------------------------------------------------ the batch
def entries():
    name, found = batch.load_plan(CONTROLS_PLAN)
    assert name == "controls"
    return found


def test_controls_plan_is_c1_then_c2_with_capture():
    c1, c2 = entries()
    assert [c1.describe(), c2.describe()] == ["C1 gateway", "C2 payment"]
    assert (c1.observe, c2.observe) == ("5m", "6m30s")
    for entry in (c1, c2):
        args = entry.args()
        assert "--capture" in args
        assert "--gt-dir" not in args and "--allow-noisy-baseline" not in args
    text = CONTROLS_PLAN.read_text().lower()
    for word in (
        "root_cause",
        "categor",
        "fault",
        "chaos",
        "network_latency",
        "no_clear_fault",
        "herring",
        "decoy",
        "coincidental",
        "false positive",
    ):
        assert not re.search(f"(?<![a-z]){word}", text), word


def test_c2_observe_covers_the_alert_and_ends_before_the_delay_expires():
    _, c2 = entries()
    c2_scenario = inject.load_scenario("C2")
    gap = int(c2_scenario["params"]["step_gap_s"])
    manifest = c2_scenario["actions"][1]["manifest"]
    expires = inject.parse_duration(manifest["spec"]["duration"])
    slowest_alert, rollout = 165, 30  # S4's alert after the delay; catalog's rollout
    assert gap + rollout + slowest_alert + 30 < c2.seconds("observe") < gap + expires


def test_optional_checks_only_when_an_entry_needs_them(tmp_path, monkeypatch):
    rig = Rig(tmp_path, monkeypatch)
    rig.probe.api_health = lambda url: (True, "HTTP 200")
    c1, c2 = entries()
    _, core = batch.load_plan(batch.DEFAULT_PLAN)

    def names(selected):
        return {
            c.name
            for c in batch.preflight(rig.probe, None, rig.clock.now(), selected)[0]
        }

    base = names(None)
    assert names(core) == base
    assert names([c1]) == base | {"RootTrace API answers"}
    assert names([c2]) == base | {"catalog on 2.3.0"}
    assert names([c1, c2]) == base | {"RootTrace API answers", "catalog on 2.3.0"}


def test_preflight_fails_without_the_api_and_with_catalog_left_on_231(
    tmp_path, monkeypatch
):
    rig = Rig(tmp_path, monkeypatch)
    rig.probe.api_health = lambda url: (False, "URLError (make rt-api)")
    rig.probe.catalog_image = "shoplite:catalog-2.3.1"
    checks, _ = batch.preflight(rig.probe, None, rig.clock.now(), entries())
    assert [c.name for c in checks if not c.ok] == [
        "catalog on 2.3.0",
        "RootTrace API answers",
    ]


def test_controls_run_and_neither_is_noted_as_without_an_alert(tmp_path, monkeypatch):
    rig = Rig(tmp_path, monkeypatch)
    rig.probe.api_health = lambda url: (True, "HTTP 200")
    rig.plan.write_text(CONTROLS_PLAN.read_text().replace("name: controls", "name: t"))
    assert rig.run({"C1": [ok("r-20261207-001")], "C2": [ok("r-20261207-002")]}) == 0
    assert [a[a.index("--scenario") + 1] for a in rig.argvs()] == ["C1", "C2"]
    first, second = rig.summary()["runs"]
    assert (first["outcome"], second["outcome"]) == ("ok", "ok")
    assert first["capture"]["first_alert"] == "yes"
    assert "watcher_saw_change" not in first["capture"]  # C1 changes nothing
    assert second["capture"]["watcher_saw_change"] is True
    assert "no alert had fired" not in rig.log()


def test_c1_costs_the_next_run_no_quiet_wait():
    c1, c2 = entries()
    start = 1_800_000_000.0
    rows = batch.estimate([c1, c2], start)
    assert rows[1][1] - rows[0][2] < 10 * 60  # preflight and baseline, not 45 minutes
    assert rows[-1][2] - start < 35 * 60
    reversed_ = batch.estimate([c2, c1], start)
    assert reversed_[1][1] - reversed_[0][2] > 40 * 60  # after C2 the guard does wait


def test_dry_run_of_controls_shows_both_extra_checks(tmp_path, monkeypatch, capsys):
    rig = Rig(tmp_path, monkeypatch)
    rig.probe.api_health = lambda url: (True, "HTTP 200")
    rig.plan = CONTROLS_PLAN
    assert rig.run({}, "--dry-run") == 0
    out = capsys.readouterr().out
    assert "ok   RootTrace API answers" in out and "ok   catalog on 2.3.0" in out
    assert not rig.batch_dir.exists() and rig.argvs() == []


def test_leak_grep_knows_the_new_words_and_ignores_uuids(tmp_path):
    script = str(inject.ROOT / "scripts" / "leak_grep_bundles.sh")

    def grep(content):
        bundle = tmp_path / "b.json.gz"
        bundle.write_bytes(gzip.compress(content.encode()))
        proc = subprocess.Popen(
            ["bash", script, str(bundle)], stdout=subprocess.PIPE, text=True
        )
        out, _ = proc.communicate(timeout=60)
        return proc.returncode, out

    innocent = (
        '{"pod_uid": "e6e49af1-8017-40c1-82be-731d24f00c2-1",'
        ' "h": "cache-control", "c": "7c9e2f1 catalog: sort search results by name"}'
    )
    assert grep(innocent)[0] == 0
    code, out = grep(
        '{"a": "decoy red-herring false_positive c1-x C2-y coincidental step_gap_s"}'
    )
    assert code == 1
    for word in (
        "decoy",
        "red.herring",
        "false.positive",
        "c1-",
        "c2-",
        "coincidental",
        "step_gap",
    ):
        assert f"'{word}'" in out
