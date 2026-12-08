"""The capture guard: `inject.py run --capture` and batch.py's preflight accept only the
standard alert profile (scripts/alert_profile.py). Fake cluster and Prometheus."""

import batch
import inject
import pytest
from test_batch import FakeClock, FakeProbe

PROFILE_CHECK = "alert profile = standard"


@pytest.fixture
def clock(monkeypatch):
    now = [1_000_000_000.0]
    monkeypatch.setattr(inject.time, "time", lambda: now[0])

    class Clock:
        slept = 0.0

        def sleep(self, seconds):
            self.slept += seconds
            now[0] += seconds

    return Clock()


def run_s7(gt_dir, clock, **kwargs):
    return inject.run("S7", "payment", 60, 120, 30, gt_dir=gt_dir, sleep=clock.sleep, **kwargs)


def use_demo(cluster, telemetry):
    cluster.profile_annotation = telemetry.profile = "demo"


@pytest.mark.parametrize("allow_noisy", [False, True])
def test_capture_refuses_to_start_under_the_demo_profile(cluster, gt_dir, clock, telemetry,
                                                         allow_noisy):
    use_demo(cluster, telemetry)
    with pytest.raises(inject.InjectError, match="refusing --capture: alert profile is demo"):
        run_s7(gt_dir, clock, capture=True, allow_noisy_baseline=allow_noisy)
    assert cluster.patches == [] and clock.slept == 0  # not even the baseline wait
    assert not gt_dir.exists() and not inject.load_state().get("open")


@pytest.mark.parametrize("annotation, loaded", [
    ("standard", "demo"),  # marked standard, but Prometheus still runs the demo timings
    ("demo", "standard"),  # marked demo, not loaded yet
    (None, "demo"),
])
def test_capture_refuses_when_mark_and_loaded_rules_disagree(cluster, gt_dir, clock, telemetry,
                                                             annotation, loaded):
    cluster.profile_annotation, telemetry.profile = annotation, loaded
    with pytest.raises(inject.InjectError, match="refusing --capture"):
        run_s7(gt_dir, clock, capture=True)
    assert cluster.patches == []


def test_capture_refuses_when_the_profile_cannot_be_read(cluster, gt_dir, clock, telemetry):
    telemetry.down = {"rules"}
    with pytest.raises(inject.InjectError, match="cannot read the alert profile"):
        run_s7(gt_dir, clock, capture=True)
    assert cluster.patches == []


def test_the_standard_rules_without_a_mark_are_standard(cluster, telemetry):
    cluster.profile_annotation = None  # a stack deployed before the annotation existed
    inject.require_standard_alert_profile()


@pytest.mark.parametrize("profile", ["standard", "demo"])
def test_without_capture_either_profile_may_inject(cluster, gt_dir, clock, telemetry, profile):
    cluster.profile_annotation = telemetry.profile = profile
    run_s7(gt_dir, clock)
    assert cluster.patches
    assert not any(url.endswith("/api/v1/rules") for url, _ in telemetry.requests)


def test_preflight_checks_the_profile(tmp_path):
    clock = FakeClock(tmp_path / "clock.txt")
    probe = FakeProbe(clock)
    checks, _ = batch.preflight(probe, None, clock.now())
    assert [c.ok for c in checks if c.name == PROFILE_CHECK] == [True]
    probe.profile_problem = "alert profile is demo: run make standard-profile"
    checks, _ = batch.preflight(probe, None, clock.now())
    [failed] = [c for c in checks if not c.ok]
    assert failed.name == PROFILE_CHECK and "make standard-profile" in failed.detail


def test_the_real_probe_reads_the_profile(cluster, telemetry):
    assert batch.Probe().alert_profile_problem() is None
    use_demo(cluster, telemetry)
    assert "make standard-profile" in batch.Probe().alert_profile_problem()
