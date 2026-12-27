"""Scoring and reporting four systems with different repetition counts, on made-up data."""

import json

import jsonschema
import report
import score
import synthetic as syn
from answer import Tokens
from helpers import ROOT

DEPLOY = ("payment", "deployment_regression", "high")
SLOW = ("payment", "network_latency", "high")
OLD = "r-20990101-900"  # a v1 run of the same scenario, not part of this evaluation


def by_rules(run_id, system, *picks):
    return syn.answer(
        run_id,
        system,
        *picks,
        model=None,
        prompt_version=None,
        citations=[],
        proposed_actions=[],
        hallucinated_dropped=None,
        calls=[],
        truncation=None,
        tokens=Tokens(input=0, output=0, thinking=0),
        rule="r",
    )


def answers():
    out = []
    for run_id in syn.CORE:
        right = SLOW if syn.TRUTHS[run_id][0] in ("S4", "C2") else DEPLOY
        if run_id == syn.NO_CAUSE:
            right = ("gateway", "no_clear_fault", "low")
        for n in (1, 2):
            # RT is wrong in its second answer to one run.
            wrong = run_id == syn.S7_FIRST and n == 2
            pick = ("order", "unknown", "high") if wrong else right
            out.append(syn.answer(run_id, "RT", pick, repetition=n))
            out.append(syn.answer(run_id, "B1", SLOW, repetition=n))
        out.append(by_rules(run_id, "A0", ("payment", "unknown", "low")))
        loud = "gateway" if run_id == syn.S7_FIRST else "payment"
        out.append(by_rules(run_id, "B2", (loud, "unknown", "low")))
    return out


def scored(tmp_path, items=None):
    world = syn.build(
        tmp_path,
        answers=answers() if items is None else items,
        systems=["A0", "B1", "B2", "RT"],
        k=2,
        repetitions={"RT": 2, "B1": 2, "A0": 1, "B2": 1},
        rules={"A0": "a0_rules_v3", "B2": "b2_loudest_v1"},
    )
    # The made-up set is "v2" here, and "core" is another set.
    world.runs_file.write_text(
        f"core:\n  - {OLD}\ndev_tuning: []\nv2:\n"
        + "".join(f"  - {r}\n" for r in syn.CORE),
        encoding="utf-8",
    )
    return score.score_all(world.answers, world.truth, **world.kwargs())


def one(scores, system):
    return next(s for s in scores.summary if s["system"] == system)


def section(text, title):
    return text.split(f"## {title}\n")[1].split("\n## ")[0]


def test_every_run_with_a_cause_is_a_test_run_and_v1_stays_out(tmp_path):
    scores = scored(tmp_path)
    assert {r.run_id for r in scores.rows} == set(syn.CORE)
    splits = {r.run_id: r.split for r in scores.rows}
    controls = {syn.NO_CAUSE, syn.HARMLESS}
    assert {splits[r] for r in syn.CORE if r not in controls} == {"test"}
    assert {splits[r] for r in controls} == {"control"}


def test_a_rate_counts_every_answer(tmp_path):
    scores = scored(tmp_path)
    assert len(scores.rows) == 6 * (2 + 2 + 1 + 1)
    assert one(scores, "RT")["top1"]["test"] == {"correct": 7, "total": 8}
    assert one(scores, "A0")["service_top1"]["test"] == {"correct": 4, "total": 4}
    assert all(s["api"]["missing"] == 0 for s in scores.summary)


def test_a_missing_repetition_is_a_miss(tmp_path):
    items = [
        a
        for a in answers()
        if (a.run_id, a.system, a.repetition) != (syn.S4_FIRST, "RT", 2)
    ]
    scores = scored(tmp_path, items)
    rt = one(scores, "RT")
    assert rt["api"]["missing"] == 1
    assert rt["top1"]["test"] == {"correct": 6, "total": 8}


def test_b2_is_judged_on_the_service_only(tmp_path):
    scores = scored(tmp_path)
    b2 = one(scores, "B2")
    assert b2["service_top1"]["test"] == {"correct": 3, "total": 4}
    for name in ("top1", "top3"):
        assert b2[name]["all"] == {"correct": 0, "total": 0}
    assert b2["false_positives"]["total"] == b2["no_cause_correct"]["total"] == 0
    assert b2["coincidental_ok"] == {"correct": 1, "total": 1}
    listed = [f for f in report.failures_of(scores) if f["system"] == "B2"]
    assert [(f["run_id"], f["detail"]) for f in listed] == [
        (syn.S7_FIRST, "wrong service")
    ]


def test_the_report_says_it(tmp_path):
    scores = scored(tmp_path)
    md, data = report.write_report(scores, tmp_path / "out")
    text, data = md.read_text(), json.loads(data.read_text())
    summary = section(text, "Summary")
    assert "| Metric | RT | A0 | B1 | B2 |" in summary
    assert "| Answers per run | 2 | 1 | 2 | 1 |" in summary
    assert 'B2 is judged fairly only on "right service"' in summary
    row = next(x for x in summary.splitlines() if x.startswith("| M1 top-1, test"))
    assert row.endswith("| n/a: names no cause |")
    assert "| A0 | Hypocenter without Gemini: no model, rules a0_rules_v3 |" in text
    assert "| B2 | Loudest service: no model, rules b2_loudest_v1 |" in text
    assert "Answers per run: RT 2, A0 1, B1 2, B2 1." in text
    assert "More than one model" not in text
    assert "a0-b2-baselines.md" in section(text, "Prompts")
    schema = json.loads((ROOT / "eval" / "results.schema.json").read_text())
    jsonschema.Draft202012Validator(schema).validate(data)
    assert data["answers_per_run"] == {"RT": 2, "A0": 1, "B1": 2, "B2": 1}
    # No model means no cost, which is not an unknown cost.
    a0 = one(scores, "A0")["cost_usd"]
    assert (a0["total"], a0["unknown"]) == (0, 0)


def test_validation_covers_every_scored_set(tmp_path):
    world = syn.build(tmp_path)
    kwargs = world.kwargs()
    assert score.validate(world.truth, **kwargs)[1] is True
    with world.runs_file.open("a", encoding="utf-8") as fh:
        fh.write("v2:\n  - r-20990201-001\n")
    lines, ok = score.validate(world.truth, **kwargs)
    assert ok is False
    assert "v2 runs with no ground-truth file: r-20990201-001" in lines
