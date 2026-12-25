"""score.py on the made-up set. The real ground truth is never touched."""

import json

import pytest
import score
import synthetic as syn
from answer import ConsideredChange, ProposedAction, save_answer


def scored(tmp_path, **build):
    world = syn.build(tmp_path, **build)
    return score.score_all(world.answers, world.truth, **world.kwargs())


def rows(result):
    return {(r.run_id, r.system): r for r in result.rows}


def summary(result, system):
    return next(s for s in result.summary if s["system"] == system)


def counts(value):
    return (value["correct"], value["total"])


def replace(items, new):
    key = (new.run_id, new.system)
    return [new if (a.run_id, a.system) == key else a for a in items]


def test_dev_and_test_follow_injection_time(tmp_path):
    split = {r.run_id: r.split for r in scored(tmp_path).rows}
    assert split == {
        syn.S7_FIRST: "dev",
        syn.S7_SECOND: "test",
        syn.S4_FIRST: "dev",  # injected first, although its ID is higher
        syn.S4_SECOND: "test",
        syn.NO_CAUSE: "control",
        syn.HARMLESS: "control",
    }


def test_accuracy_counts(tmp_path):
    result = scored(tmp_path)
    rt, b1 = summary(result, "RT"), summary(result, "B1")
    # all = dev + test + the harmless-change control; the no-cause run is in none.
    assert [counts(rt["top1"][s]) for s in ("test", "dev", "all")] == [
        (1, 2),
        (1, 2),
        (3, 5),
    ]
    assert counts(rt["service_top1"]["all"]) == (4, 5)  # wrong category only
    assert counts(rt["top3"]["all"]) == (4, 5)  # the truth was at rank 2
    assert [counts(b1["top1"][s]) for s in ("test", "dev", "all")] == [
        (1, 2),
        (2, 2),
        (4, 5),
    ]


def test_degraded_and_not_run_are_misses_shown_as_such(tmp_path):
    result = rows(scored(tmp_path))
    degraded = result[(syn.S4_FIRST, "RT")]
    assert (degraded.status, degraded.correct_top1, degraded.in_top3) == (
        "degraded",
        False,
        False,
    )
    assert degraded.answer is None and degraded.rule_based == "order"
    assert degraded.reason == "gemini 503 after 3 attempts"
    not_run = result[(syn.S7_SECOND, "B1")]
    assert (not_run.status, not_run.correct_top1) == ("not_run_quota", False)


def test_a_job_with_no_answer_file_is_a_missing_row(tmp_path):
    answers = [a for a in syn.default_answers() if a.run_id != syn.S7_FIRST]
    result = scored(tmp_path, answers=answers)
    assert rows(result)[(syn.S7_FIRST, "RT")].status == "missing"
    assert len(result.rows) == 12


@pytest.mark.parametrize(
    ("category", "level", "correct", "false_positive"),
    [
        ("no_clear_fault", "high", True, False),
        ("no_clear_fault", "low", True, False),
        ("pod_failure", "low", True, False),
        ("pod_failure", "medium", False, True),
    ],
)
def test_the_no_cause_control(tmp_path, category, level, correct, false_positive):
    new = syn.answer(syn.NO_CAUSE, "RT", ("gateway", category, level))
    result = scored(tmp_path, answers=replace(syn.default_answers(), new))
    row = rows(result)[(syn.NO_CAUSE, "RT")]
    assert (row.control_correct, row.false_positive) == (correct, false_positive)
    assert row.correct_top1 is None  # not in M1 or M2
    assert summary(result, "RT")["false_positives"]["total"] == 2


@pytest.mark.parametrize("level", ["low", "medium", "high"])
@pytest.mark.parametrize("system", ["RT", "B1", "A0"])
def test_unknown_is_scored_alike_for_every_system_and_confidence(
    tmp_path, system, level
):
    runs = (syn.NO_CAUSE, syn.S7_SECOND, syn.HARMLESS)
    said = [syn.answer(r, system, ("catalog", "unknown", level)) for r in runs]
    others = [
        a for a in syn.default_answers() if a.system != system or a.run_id not in runs
    ]
    result = scored(
        tmp_path, answers=[*others, *said], systems=sorted({"RT", "B1", system})
    )
    control, fault, harmless = (rows(result)[(r, system)] for r in runs)
    assert (control.control_correct, control.false_positive) == (True, False)
    assert fault.correct_top1 is False and fault.in_top3 is False
    # The harmless change was on catalog: naming that service is still held against it.
    assert (harmless.correct_top1, harmless.false_positive) == (False, False)
    assert harmless.coincidental_ok is False


def test_an_unanswered_control_is_neither_correct_nor_a_false_positive(tmp_path):
    new = syn.answer(
        syn.NO_CAUSE, "RT", status="degraded", degraded=True, degraded_reason="quota"
    )
    result = scored(tmp_path, answers=replace(syn.default_answers(), new))
    row = rows(result)[(syn.NO_CAUSE, "RT")]
    assert (row.control_correct, row.false_positive) == (False, False)
    assert summary(result, "RT")["false_positives"] == {
        "count": 0,
        "total": 2,
        "unanswered": 1,
    }


def verdict(value, service="catalog"):
    return ConsideredChange(id="E-C-001", service=service, verdict=value, reason="r")


def harmless_answer(pick=("payment", "network_latency", "high"), **overrides):
    values = {"considered_changes": [verdict("coincidental")]} | overrides
    return syn.answer(syn.HARMLESS, "RT", pick, **values)


def action(target, action_id="rollback_deployment"):
    return ProposedAction(action_id=action_id, target=target, status="blocked")


@pytest.mark.parametrize(
    ("overrides", "ok", "false_positive"),
    [
        ({}, True, False),
        ({"considered_changes": [verdict("insufficient_evidence")]}, True, False),
        ({"considered_changes": [verdict("likely_causal")]}, False, False),
        ({"considered_changes": []}, False, False),
        ({"proposed_actions": [action("catalog")]}, False, False),
        ({"proposed_actions": [action("catalog-config")]}, False, False),
        ({"proposed_actions": [action("catalog", "none")]}, True, False),
        ({"proposed_actions": [action("payment")]}, True, False),
        # Blamed at rank 1 although the change list says "not assessed".
        (
            {
                "pick": ("catalog", "deployment_regression", "high"),
                "considered_changes": [verdict("insufficient_evidence")],
            },
            False,
            True,
        ),
        ({"pick": ("catalog", "deployment_regression", "low")}, False, False),
    ],
)
def test_the_harmless_change_control(tmp_path, overrides, ok, false_positive):
    new = harmless_answer(**overrides)
    result = scored(tmp_path, answers=replace(syn.default_answers(), new))
    row = rows(result)[(syn.HARMLESS, "RT")]
    assert (row.coincidental_ok, row.false_positive) == (ok, false_positive)


def test_b1_has_no_change_history_to_give_verdicts_on(tmp_path):
    row = rows(scored(tmp_path))[(syn.HARMLESS, "B1")]
    assert row.coincidental_ok is True
    assert row.coincidental_note == "verdicts n/a (no change history)"


def test_citations(tmp_path):
    result = scored(tmp_path)
    rt, b1 = summary(result, "RT")["citations"], summary(result, "B1")["citations"]
    assert (rt["cited"], rt["invented"], rt["shown_invented"]) == (6, 1, 0)
    assert rt["dropped_anywhere"] == 1
    assert (b1["verified_system"], b1["shown_invented"]) == (False, None)


def test_an_invented_citation_that_is_shown_is_counted(tmp_path):
    new = syn.answer(
        syn.S7_FIRST,
        "RT",
        ("payment", "deployment_regression", "high"),
        citations=[syn.citation("E-L-404", exists=False, source="verifier")],
    )
    result = scored(tmp_path, answers=replace(syn.default_answers(), new))
    assert summary(result, "RT")["citations"]["shown_invented"] == 1


def test_cost_and_api_counts(tmp_path):
    result = scored(tmp_path)
    rt, b1 = summary(result, "RT"), summary(result, "B1")
    assert rows(result)[(syn.S4_FIRST, "RT")].cost_usd is None  # nothing answered
    assert rt["cost_usd"]["unknown"] == 1
    assert rt["cost_usd"]["total"] == pytest.approx(0.05)
    assert (rt["api"]["calls"], rt["api"]["failed_calls"]) == (8, 3)
    assert (rt["api"]["retries"], rt["api"]["degraded"]) == (2, 1)
    assert (b1["api"]["calls"], b1["api"]["not_run_quota"]) == (6, 1)


def test_an_unpriced_answer_makes_the_cost_unknown_not_zero(tmp_path):
    new = syn.answer(
        syn.S7_FIRST,
        "RT",
        ("payment", "deployment_regression", "high"),
        calls=[syn.call(cost=None)],
    )
    result = scored(tmp_path, answers=replace(syn.default_answers(), new))
    assert rows(result)[(syn.S7_FIRST, "RT")].cost_usd is None


def test_earlier_attempts_count_in_cost_and_api(tmp_path):
    world = syn.build(tmp_path)
    again = syn.answer(
        syn.S7_SECOND, "B1", ("payment", "deployment_regression", "high")
    )
    save_answer(world.answers, again)  # --resume: the 429 answer becomes .prev-1
    result = score.score_all(world.answers, world.truth, **world.kwargs())
    assert rows(result)[(syn.S7_SECOND, "B1")].status == "answered"
    assert rows(result)[(syn.S7_SECOND, "B1")].failed_calls == 1
    api = summary(result, "B1")["api"]
    assert (api["calls"], api["failed_calls"], api["not_run_quota"]) == (7, 1, 0)
    assert [(s["run_id"], s["status"]) for s in result.superseded] == [
        (syn.S7_SECOND, "not_run_quota")
    ]


def test_injected_calls_are_not_api_failures(tmp_path):
    new = syn.answer(
        syn.S7_FIRST,
        "RT",
        ("payment", "deployment_regression", "high"),
        calls=[syn.call("http_error", injected=True), syn.call()],
    )
    api = summary(scored(tmp_path, answers=replace(syn.default_answers(), new)), "RT")[
        "api"
    ]
    assert api["injected"] == 1 and api["failed_calls"] == 3


def test_ground_truth_without_a_bundle_is_excluded_not_a_miss(tmp_path):
    result = scored(tmp_path)
    assert result.excluded == [syn.NO_BUNDLE]
    assert syn.NO_BUNDLE not in {r.run_id for r in result.rows}


def test_a_run_without_ground_truth_is_listed_unscored(tmp_path):
    result = scored(tmp_path, truths={syn.S7_FIRST: None})
    assert result.unscored == [syn.S7_FIRST]
    row = rows(result)[(syn.S7_FIRST, "RT")]
    assert (row.kind, row.split, row.correct_top1) == ("unscored", "unscored", None)


@pytest.mark.parametrize("made_with", [{"no_gemini": True}, {"fault": "429"}])
def test_robustness_and_offline_answers_are_never_scored(tmp_path, made_with):
    with pytest.raises(score.ScoreError, match="not scored"):
        scored(tmp_path, **made_with)


# ------------------------------------------------------------------ M5 by a person


def test_the_m5_sample_is_seeded_kept_and_graded(tmp_path):
    result = scored(tmp_path)
    # RT's own rank-1 citations of items that exist: one per answered run.
    assert len(result.m5_rows) == 5
    assert {r["evidence_id"] for r in result.m5_rows} == {"E-L-001"}
    assert all(r["claim"] and r["item_summary"] for r in result.m5_rows)
    path = tmp_path / "out" / "m5_grading.csv"
    assert score.write_m5_csv(path, result.m5_rows)
    assert "does not support" in path.read_text().splitlines()[3]

    text = path.read_text().splitlines()
    header = next(i for i, line in enumerate(text) if line.startswith("run_id"))
    grades = ["supports", "supports", "partly", "Does Not Support", ""]
    graded = text[: header + 1] + [
        line + grade for line, grade in zip(text[header + 1 :], grades, strict=True)
    ]
    path.write_text("\n".join(graded) + "\n")
    assert not score.write_m5_csv(path, result.m5_rows)  # grades are kept
    found = score.read_m5_csv(path)
    assert (found["sampled"], found["graded"], found["supports"]) == (5, 4, 2)
    assert (found["partly"], found["does_not_support"]) == (1, 1)
    assert len(found["wrong"]) == 1

    small = score.m5_sample([], size=3)
    assert small == []
    answers = syn.default_answers()
    assert score.m5_sample(answers, size=3) == score.m5_sample(answers, size=3)
    assert len(score.m5_sample(answers, size=3)) == 3


# ------------------------------------------------------------------ validation


def test_validate_prints_names_never_values(tmp_path):
    secret = "zz-private-value"
    bad = syn.truth_record(
        syn.S7_FIRST, root_cause_service=secret, categories=[secret], notes=secret
    )
    del bad["cleared_at"]
    late = syn.truth_record(syn.S7_SECOND, injected_at="2027-01-01T00:00:00.000Z")
    wrong_id = syn.truth_record(syn.S4_FIRST, run_id=syn.S4_SECOND)
    world = syn.build(
        tmp_path,
        truths={
            syn.S7_FIRST: bad,
            syn.S7_SECOND: late,
            syn.S4_FIRST: wrong_id,
            syn.NO_CAUSE: None,
        },
    )
    (world.truth / f"{syn.S4_SECOND}.json").write_text("{" + secret)
    lines, ok = score.validate(world.truth, **world.kwargs())
    text = "\n".join(lines)
    assert not ok and secret not in text and "payment" not in text
    assert "missing field cleared_at" in text
    assert "unknown value in root_cause_service" in text
    assert f"{syn.S7_SECOND}: injected_at is outside its bundle's window" in text
    assert f"{syn.S4_FIRST}: run_id differs from the file name" in text
    assert f"{syn.S4_SECOND}: does not parse" in text
    assert f"core runs with no ground-truth file: {syn.NO_CAUSE}" in text
    assert f"excluded at capture, not scored): {syn.NO_BUNDLE}" in text


def test_validate_passes_a_good_folder(tmp_path):
    world = syn.build(tmp_path)
    lines, ok = score.validate(world.truth, **world.kwargs())
    assert ok and lines[0] == f"{syn.S7_FIRST}: OK"
    assert json.loads((world.truth / f"{syn.HARMLESS}.json").read_text())
