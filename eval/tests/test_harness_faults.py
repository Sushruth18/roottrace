"""run_eval --fault on a copy of the dev bundle (R3). Nothing can be sent."""

import pytest
import run_eval as harness
from answer import current_answers
from app.ai import gemini_client
from app.ai.faults import LABEL
from helpers import Clock, copies_of_the_dev_bundle, settings
from systems.b1_rawlog import B1
from systems.rt import RT

RUN = "r-20990101-001"


@pytest.fixture(autouse=True)
def no_real_transport(monkeypatch):
    def never(self, settings):
        raise AssertionError("the real transport must never be built")

    monkeypatch.setattr(gemini_client.RealTransport, "__init__", never)
    monkeypatch.setattr(harness, "RealTransport", gemini_client.RealTransport)


def forced(tmp_path, fault, **kwargs):
    clock = Clock()
    bundles = tmp_path / "bundles"
    if not bundles.exists():
        copies_of_the_dev_bundle(bundles, RUN)
    manifest = harness.run_eval(
        systems=[RT(), B1()],
        run_ids=[RUN],
        settings=settings(tmp_path),
        out=tmp_path / "out",
        fault=fault,
        bundle_dir=bundles,
        clock=clock,
        sleep=clock.sleep,
        git=("abc1234", False),
        log=lambda _line: None,
        **kwargs,
    )
    answers = {a.system: a for a in current_answers(tmp_path / "out")}
    return manifest, answers, clock.slept


def test_r3_a_forced_429_degrades_rt(tmp_path):
    manifest, answers, slept = forced(tmp_path, "429")
    rt, b1 = answers["RT"], answers["B1"]
    assert (rt.status, rt.degraded) == ("degraded", True)
    assert rt.degraded_reason == f"gemini 429 after 3 attempts {LABEL}"
    assert 0 < len(rt.rule_based_ranking) <= 5 and rt.hypotheses == []
    assert [(c.attempt, c.injected, c.input_tokens) for c in rt.calls] == [
        (1, True, 0),
        (2, True, 0),
        (3, True, 0),
    ]
    assert len(slept) == 4  # RT's two backoffs, then B1's two
    assert all(2 <= s < 3 for s in slept[::2]) and all(4 <= s < 5 for s in slept[1::2])
    # An injected 429 is not a quota: B1 still runs, and fails the same way.
    assert (b1.status, b1.failures) == (
        "failed",
        [f"gemini 429 after 3 attempts {LABEL}"],
    )
    assert manifest["stopped"] is None and manifest["fault"] == "429"
    assert manifest["eval_id"].endswith("-fault-429")
    assert not (tmp_path / "calls.jsonl").exists()


@pytest.mark.parametrize(
    ("fault", "reason", "calls"),
    [
        ("503", "gemini 503 after 3 attempts", 3),
        ("timeout", "gemini timeout after 3 attempts", 3),
        ("invalid_json", "invalid output", 2),
    ],
)
def test_the_other_modes(tmp_path, fault, reason, calls):
    _, answers, _ = forced(tmp_path, fault)
    assert answers["RT"].degraded_reason == f"{reason} {LABEL}"
    assert len(answers["RT"].calls) == calls


def test_faulted_answers_do_not_mix_with_real_ones(tmp_path):
    forced(tmp_path, "429")
    with pytest.raises(harness.EvalError, match="fault"):
        forced(tmp_path, "503", resume=True)
    with pytest.raises(harness.EvalError, match="exclude each other"):
        forced(tmp_path, "503", no_gemini=True)
