"""report.py on the made-up set."""

import json
import re

import jsonschema
import report
import score
import synthetic as syn
from answer import save_answer
from helpers import ROOT


def written(tmp_path, graded=None, **build):
    world = syn.build(tmp_path, **build)
    scores = score.score_all(
        world.answers, world.truth, graded=graded, **world.kwargs()
    )
    md, data = report.write_report(scores, tmp_path / "out")
    return md.read_text(), json.loads(data.read_text())


def section(text, title):
    return text.split(f"## {title}\n")[1].split("\n## ")[0]


def table_rows(text):
    return [x for x in text.splitlines() if x.startswith("| r-")]


def test_every_run_is_a_row(tmp_path):
    text, data = written(tmp_path)
    rows = table_rows(section(text, "Every run"))
    assert len(rows) == 12 == len(data["runs"])
    for run_id in syn.CORE:
        assert sum(r.startswith(f"| {run_id} |") for r in rows) == 2


def test_no_miss_or_failure_is_left_out(tmp_path):
    text, data = written(tmp_path)
    listed = {(f["run_id"], f["system"], f["kind"]) for f in data["failures"]}
    assert listed == {
        (syn.S4_SECOND, "RT", "miss"),
        (syn.S4_SECOND, "RT", "invented_citation"),
        (syn.S4_FIRST, "RT", "degraded"),
        (syn.S7_SECOND, "B1", "not_run"),
        (syn.NO_CAUSE, "B1", "miss"),
        (syn.NO_CAUSE, "B1", "false_positive"),
    }
    misses = table_rows(section(text, "Misses and failures"))
    assert len(misses) == len(data["failures"])
    # The answer stands next to the truth.
    miss = next(r for r in misses if "wrong category, in top 3" in r)
    assert "payment / cpu_saturation (medium)" in miss
    assert "payment / network_latency |" in miss
    assert "none; rule-based (not scored): order" in section(text, "Every run")


def test_every_failed_run_appears_even_if_all_fail(tmp_path):
    answers = [
        syn.answer(r, s, status="failed", failures=["ValueError: x | y"])
        for r in syn.CORE
        for s in ("RT", "B1")
    ]
    text, _ = written(tmp_path, answers=answers)
    assert len(table_rows(section(text, "Misses and failures"))) == 12
    assert "ValueError: x \\| y" in text  # a pipe cannot break the table


def test_every_percentage_carries_its_counts(tmp_path):
    text, _ = written(tmp_path)
    percentages = re.findall(r"\d+%", text)
    assert percentages
    assert len(percentages) == len(re.findall(r"\d+ of \d+ \(\d+%\)", text))


def test_controls_are_reported_apart(tmp_path):
    text, data = written(tmp_path)
    controls = table_rows(section(text, "Controls"))
    assert {r.split("|")[1].strip() for r in controls} == {syn.NO_CAUSE, syn.HARMLESS}
    assert "FALSE POSITIVE" in "".join(controls)
    assert "harmless change left alone" in "".join(controls)
    assert "M6 false positives on controls (target 0) | 0 of 2 (0%) | 1 of 2" in text
    assert {r["split"] for r in data["runs"] if r["run_id"] in syn.CORE[4:]} == {
        "control"
    }


def test_header_exclusions_limitation_threats_and_prompts(tmp_path):
    text, data = written(tmp_path)
    for expected in (
        "| Evaluation | 20990101-gemini-3.5-flash-lite-synthetic |",
        "| RT prompt | investigate_v1 (aaaaaaaaaaaa) |",
        "| B1 prompt | b1_rawlog_v1 (bbbbbbbbbbbb) |",
        "| B1 token cap | 210,000 |",
        "RT and B1 on Flash-Lite, not the configured Flash.",
        "k = 1: each system answered each run once.",
    ):
        assert expected in text
    assert syn.NO_BUNDLE in section(text, "Excluded at capture, not scored")
    assert data["b1_limitation"].startswith("B1 sees only the ERROR/CRITICAL")
    assert data["b1_limitation"] in text
    links = re.findall(r"\]\(([^)]+\.md)\)", section(text, "Prompts"))
    assert len(links) == 2
    for link in links:
        assert (tmp_path / "out" / link).resolve().is_file()
    assert "WARNING" not in text


def test_a_shown_invented_citation_is_flagged_loudly(tmp_path):
    answers = syn.default_answers()
    answers[0] = syn.answer(
        syn.S7_FIRST,
        "RT",
        ("payment", "deployment_regression", "high"),
        citations=[syn.citation("E-L-404", exists=False, source="verifier")],
    )
    text, _ = written(tmp_path, answers=answers)
    assert "**WARNING: RT showed 1 citation(s)" in text


def test_grades_are_folded_in(tmp_path):
    csv = tmp_path / "graded.csv"
    csv.write_text(
        "run_id,repetition,rank,evidence_id,role,claim,item_summary,grade\n"
        f"{syn.S7_FIRST},1,1,E-L-001,supports,c,i,supports\n"
        f"{syn.S7_SECOND},1,1,E-L-001,supports,c,i,does not support\n"
    )
    text, data = written(tmp_path, graded=csv)
    assert "supports 1 of 2 (50%), partly 0, no 1" in text
    assert data["citation_grades"]["does_not_support"] == 1
    assert any(f["kind"] == "unsupported_citation" for f in data["failures"])


def test_a_replaced_attempt_is_listed_and_its_calls_count(tmp_path):
    world = syn.build(tmp_path)
    # What --resume does to the answer that a 503 degraded.
    again = syn.answer(syn.S4_FIRST, "RT", ("payment", "network_latency", "high"))
    save_answer(world.answers, again)
    scores = score.score_all(world.answers, world.truth, **world.kwargs())
    text = report.render(scores, tmp_path / "out")
    replaced = section(text, "Earlier attempts replaced by --resume")
    assert table_rows(replaced) == [
        f"| {syn.S4_FIRST} | RT | degraded | gemini 503 after 3 attempts | 3 |"
    ]
    rt = next(s for s in scores.summary if s["system"] == "RT")["api"]
    # 6 current answers with one call each, and the 3 of the replaced one.
    assert (rt["calls"], rt["failed_calls"], rt["retries"]) == (9, 3, 2)
    assert rt["degraded"] == 0


def test_results_match_the_schema(tmp_path):
    _, data = written(tmp_path)
    schema = json.loads((ROOT / "eval" / "results.schema.json").read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.Draft202012Validator(schema).validate(data)
