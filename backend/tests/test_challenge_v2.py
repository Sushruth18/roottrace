"""challenge_v2.py on made-up recordings and ground truth: no real one is opened."""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import challenge_v2 as v2

from app.telemetry.bundle import Bundle, BundleWindow, K8sSection, write_bundle
from app.telemetry.models import Alert

T0 = datetime(2099, 1, 1, 10, 0, tzinfo=UTC)
FAULT, NONE, TWO = "r-20990101-001", "r-20990101-002", "r-20990101-003"
TRUTHS = {
    FAULT: ("payment", ["network_latency"]),
    NONE: (None, ["no_clear_fault"]),
    TWO: ("order", ["config_error", "deployment_regression"]),
}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(v2.practice, "ROOT", tmp_path)  # where the bundles are read
    monkeypatch.setattr(v2.practice, "RIGHT_ANSWERS", v2.practice.RIGHT_ANSWERS)
    truth = tmp_path / "truth"
    truth.mkdir()
    alert = Alert(
        name="HighErrorRate",
        labels={"service_name": "payment", "source": "manual"},
        state="firing",
        active_at=T0,
        value=None,
    )
    for run_id, (service, categories) in TRUTHS.items():
        record = dict.fromkeys(v2.scorer.REQUIRED)
        record |= {
            "run_id": run_id,
            "scenario_id": "made-up",
            "root_cause_service": service,
            "categories": categories,
            "injected_at": T0.isoformat(),
        }
        (truth / f"{run_id}.json").write_text(json.dumps(record), encoding="utf-8")
        write_bundle(
            tmp_path / "eval" / "bundles" / f"{run_id}.json.gz",
            Bundle(
                run_id=run_id,
                window=BundleWindow(
                    start=T0 - timedelta(minutes=30), end=T0 + timedelta(minutes=10)
                ),
                alerts=[alert],
                k8s=K8sSection(namespace="shop"),
            ),
            health={},
            recorder_version="made-up",
        )
    runs = tmp_path / "runs.yaml"
    runs.write_text("v2: [" + ", ".join(TRUTHS) + "]\n", encoding="utf-8")
    return {"runs_file": runs, "truth_dir": truth, "out": tmp_path / "out.md"}


def test_right_answers_and_suspects(world):
    results = {r.run_id: r for r in v2.measure(list(TRUTHS), world["truth_dir"])}
    every = len(v2.practice.suspects())
    assert results[FAULT].right == ("payment", "network_latency")
    assert results[NONE].right == v2.practice.NO_FAULT
    assert results[TWO].right == ("order", "config_error")
    assert len(results[FAULT].rows) == len(results[NONE].rows) == every - 1
    assert len(results[TWO].rows) == every - 2  # the other accepted cause is not wrong
    assert ("order", "deployment_regression") not in [
        r.suspect for r in results[TWO].rows
    ]


def test_counts_and_table():
    outcomes = ["better"] * 4 + ["equal"] * 3 + ["worse"] * 2 + ["cannot compare"]
    rows = [v2.practice.Row(o, ("auth", "pod_failure"), 1) for o in outcomes]
    text = v2.render([v2.Result(FAULT, ("payment", "network_latency"), 2, rows)] * 2)
    assert "| 8 | 6 | 4 | 2 | 20 |" in text
    assert f"| {FAULT} | payment / network_latency | 2 | 4 | 3 | 2 | 1 |" in text
    assert "| Total | | | 8 | 6 | 4 | 2 |" in text
    assert text.count("- worse:") == 4 and text.count("- equal:") == 6


def test_written_once(world):
    assert v2.main(**world) == 0
    assert "| Total |" in world["out"].read_text(encoding="utf-8")
    with pytest.raises(SystemExit, match="made once"):
        v2.main(**world)


def test_a_bad_ground_truth_stops_before_any_recording(world):
    (world["truth_dir"] / f"{TWO}.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match=TWO):
        v2.main(**world)
    assert not world["out"].exists()
