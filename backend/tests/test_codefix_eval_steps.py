"""The parts of codefix_eval, on a made-up release. The six real bugs are read only by
codefix_eval/run.py, so that every result anyone saw is in its history."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from codefix_eval_support import REPO_ROOT, short_lived_folder
from codefix_support import (
    FILE,
    SERVICE,
    TEST_FILE,
    Repo,
    traceback_text,
    write_sources,
)

from app.ai.gemini_client import GeminiClient, TransportResult
from app.ai.llm_config import GeminiSettings, ModelLimits
from app.ai.llm_policy import CircuitBreaker, GeminiUnavailable, RateLimiter

# isort: split
from codefix_eval import drafts, history, report, runner, score
from codefix_eval.logs import RealLines, UnknownQuery
from codefix_eval.reader import read_code

from app.ai.prompting import load_prompt
from app.codefix.draft import PROMPTS, draft_fix
from app.codefix.schemas import CodeFixResponse, FixRuns, TestRun
from app.codefix.sources import load_sources

OLD = "def quote(base, rate=None):\n    scale = 100\n    return base\n"
NEW = "def quote(base, rate=None):\n    scale = 100\n    return base - base * rate // scale\n"
TESTS = "from pkg.quote import quote\n\n\ndef test_quote():\n    assert quote(200, 10) == 180\n"
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
GOOD = {
    "explanation": "An empty rate counts as 0.",
    "old_text": "base * rate // scale",
    "new_text": "base * (rate or 0) // scale",
    "test_name": "test_no_rate",
    "test_code": "def test_no_rate():\n    assert quote(200, None) == 200\n",
}


def line(i: int, level="INFO", version="2.0.0", exception=None, **fields) -> str:
    body = {
        "ts": (T0 + timedelta(seconds=i)).isoformat().replace("+00:00", "Z"),
        "level": level,
        "service": SERVICE,
        "version": version,
        "pod": "p",
        "logger": "app",
        "message": "m",
        **fields,
    }
    return json.dumps(body | ({"exception": exception} if exception else {}))


def log_lines(value=None, n=8) -> list[str]:
    bad = [
        line(i, "ERROR", exception=traceback_text(line=3), rate=value, item=f"A-{i}")
        for i in range(n)
    ]
    return bad + [line(20 + i, rate=10 + i % 3, item=f"B-{i}") for i in range(10)]


@pytest.fixture
def release():
    with short_lived_folder() as folder:
        repo = Repo(folder / "clone")
        old = repo.commit({FILE: OLD, TEST_FILE: TESTS}, "quote: base")
        new = repo.commit({FILE: NEW}, "quote: rates")
        yield repo.path, old, new, load_sources(write_sources(folder, repo.path))


@pytest.fixture
def code(sessions, release):
    _, old, new, sources = release
    with sessions() as session:
        answer = read_code(
            session,
            service=SERVICE,
            versions=("1.0.0", "2.0.0"),
            commits=(old, new),
            message="quote: rates",
            log_lines=log_lines(),
            sources=sources,
        )
        session.rollback()
    return answer


# --- the log lines -----------------------------------------------------------

FAILING = '{service_name="catalog"} | json | version="2.0.0" | exception != ""'
WORKING = (
    '{service_name="catalog"} | json | version="2.0.0" | exception = "" '
    '| level=~"DEBUG|INFO|NOTSET|TRACE"'
)


def test_real_lines_answer_the_two_queries_newest_first():
    lines = [*log_lines(), line(40, "WARNING"), line(41, version="1.0.0")]
    source = RealLines(lines)
    end = T0 + timedelta(minutes=5)
    failing = source.loki_query_range(FAILING, T0, end, 500, "backward")
    working = source.loki_query_range(WORKING, T0, end, 2000, "backward")
    assert (len(failing), len(working)) == (8, 10)
    assert failing[0].ts > failing[-1].ts
    assert failing[0].line in lines  # exactly as logged
    assert len(source.loki_query_range(WORKING, T0, end, 3, "backward")) == 3
    late = T0 + timedelta(minutes=1)
    assert source.loki_query_range(FAILING, late, end, 500, "backward") == []


@pytest.mark.parametrize(
    "query", ["{}", FAILING + ' | x = "1"', '{app="catalog"} | json']
)
def test_a_query_it_does_not_know_is_an_error_and_not_an_empty_answer(query):
    with pytest.raises(UnknownQuery):
        RealLines([]).loki_query_range(query, T0, T0, 10, "backward")


def test_lines_that_are_not_json_are_an_error():
    with pytest.raises(ValueError):
        RealLines(["Traceback"])


# --- the reader --------------------------------------------------------------


def test_the_reader_runs_on_the_release_and_the_real_lines(code, release):
    _, old, new, _ = release
    assert code.status == "found", code.reason
    assert (code.change.old_commit, code.change.new_commit) == (old, new)
    assert (code.location.path, code.location.line) == (FILE, 3)
    assert (code.trigger.field, code.trigger.value) == ("rate", None)


def test_what_answers_never_sees_the_truth():
    for name in ("bugs", "logs", "reader", "drafts", "shop", "serve"):
        text = (REPO_ROOT / "codefix_eval" / f"{name}.py").read_text()
        assert "import score" not in text and "codefix_eval.score" not in text
        for word in ("load_truth", "TRUTH_FILE", '"truth.json"'):
            assert word not in text
    truth = json.dumps(score.load_truth())
    prompt = (REPO_ROOT / "backend/app/ai/prompts/code_fix_v1.md").read_text()
    assert not any(t["title"] in prompt for t in json.loads(truth).values())


# --- scoring -----------------------------------------------------------------

TRUTH = {"file": FILE, "line": 3, "trigger": {"field": "rate", "value": None}}


def cells(got):
    return {name: cell.value for name, cell in got.items()}


def test_the_right_line_and_trigger_score_yes(code):
    assert cells(score.reader(TRUTH, code)) == {"line": "yes", "trigger": "yes"}


@pytest.mark.parametrize(
    ("truth", "want"),
    [
        (TRUTH | {"line": 4}, ("no", "yes")),
        (TRUTH | {"trigger": {"field": "item", "value": None}}, ("yes", "no")),
        (TRUTH | {"trigger": {"field": "rate", "value": 0}}, ("yes", "no")),
        (TRUTH | {"trigger": {"field": "rate", "value": False}}, ("yes", "no")),
        (TRUTH | {"trigger": None}, ("yes", "no")),
        (TRUTH | {"file": None, "line": None}, ("no", "yes")),
    ],
)
def test_a_wrong_answer_is_a_miss_with_a_reason(code, truth, want):
    got = score.reader(truth, code)
    assert (got["line"].value, got["trigger"].value) == want
    for cell in got.values():
        assert bool(cell.reason) == (cell.value == "no")


def test_zero_and_false_are_different_values(code):
    code.trigger.value = 0
    truth = TRUTH | {"trigger": {"field": "rate", "value": False}}
    assert score.reader(truth, code)["trigger"].value == "no"


def test_no_answer_is_right_only_when_the_truth_is_none(code):
    code.location = code.trigger = None
    code.status, code.reason = "partial", "nothing to see"
    none = TRUTH | {"file": None, "line": None, "trigger": None}
    assert cells(score.reader(none, code)) == {"line": "yes", "trigger": "yes"}
    got = score.reader(TRUTH, code)
    assert cells(got) == {"line": "no", "trigger": "no"}
    assert "nothing to see" in got["line"].reason


def test_an_unconfirmed_line_is_not_right(code):
    code.location.line_confirmed = False
    assert score.reader(TRUTH, code)["line"].value == "no"


# --- the draft ---------------------------------------------------------------


class FakeGemini:
    def __init__(self, answer=GOOD, error=None):
        self.answer, self.error, self.calls = answer, error, []

    def generate(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return kw["response_model"].model_validate(self.answer)


def test_the_role_of_a_draft_can_be_chosen_and_is_investigate_by_default(
    code, release, tmp_path
):
    gemini = FakeGemini()
    draft_fix("a", code, release[3], lambda: gemini, tmp_path)
    draft_fix("b", code, release[3], lambda: gemini, tmp_path, role="light")
    assert [c["role"] for c in gemini.calls] == ["investigate", "light"]


def test_without_a_saved_draft_nothing_is_sent_and_it_was_not_run(
    code, release, tmp_path
):
    got = drafts.draft("b1", code, release[3], tmp_path)
    assert (got.cell.value, got.fix) == ("not run", None)
    assert "no saved draft" in got.cell.reason
    assert not list(tmp_path.iterdir())


def test_a_draft_is_asked_for_once_then_replayed_through_the_same_checks(
    code, release, tmp_path
):
    gemini = FakeGemini()
    first = drafts.draft("b1", code, release[3], tmp_path, lambda: gemini, "some-model")
    assert (first.cell.value, first.fix.status) == ("yes", "drafted")
    saved = json.loads((tmp_path / "b1.json").read_text())
    assert (saved["role"], saved["model"]) == ("light", "some-model")
    assert saved["answer"] == GOOD
    # A second real run must not send a second request.
    again = drafts.draft("b1", code, release[3], tmp_path, lambda: gemini, "some-model")
    offline = drafts.draft("b1", code, release[3], tmp_path)
    assert len(gemini.calls) == 1
    assert first.fix == again.fix == offline.fix


def test_the_evaluation_stays_on_v1_and_the_checks_its_drafts_were_scored_with(
    code, release, tmp_path
):
    gemini = FakeGemini()
    got = drafts.draft("b1", code, release[3], tmp_path / "s", lambda: gemini, "m")
    assert got.cell.value == "yes" and len(got.fix.checks) == 9
    assert gemini.calls[0]["system_instruction"] == load_prompt(PROMPTS["v1"])
    # The product refuses the same answer: its test needs the test file's import.
    now = draft_fix("a", code, release[3], lambda: gemini, tmp_path / "p")
    assert now.status == "refused" and "import" in now.reason


def test_a_refused_draft_is_saved_too_and_gives_the_reason(code, release, tmp_path):
    gemini = FakeGemini(GOOD | {"new_text": "0"})
    got = drafts.draft("b1", code, release[3], tmp_path, lambda: gemini, "m")
    assert (got.cell.value, got.fix.status) == ("no", "refused")
    assert got.cell.reason == got.fix.reason
    assert json.loads((tmp_path / "b1.json").read_text())["answer"]["new_text"] == "0"


@pytest.mark.parametrize(
    ("reason", "want"), [("invalid_output", "no"), ("timeout", "not run")]
)
def test_a_failed_call_is_saved_and_never_repeated(
    code, release, tmp_path, reason, want
):
    gemini = FakeGemini(error=GeminiUnavailable(reason, None, 2))
    for _ in range(2):
        got = drafts.draft("b1", code, release[3], tmp_path, lambda: gemini, "m")
        assert (got.cell.value, got.fix) == (want, None)
        assert reason in got.cell.reason
        assert ("no answer" in got.cell.reason) == (reason == "timeout")
    assert len(gemini.calls) == 1


class FakeTransport:
    def __init__(self, *texts):
        self.texts = list(texts)

    def send(self, request):
        return TransportResult(self.texts.pop(0), "STOP")


def real_client(transport, tmp_path) -> GeminiClient:
    settings = GeminiSettings(
        api_key="",
        model_investigate="big",
        model_light="small",
        call_log_path=tmp_path / "calls.jsonl",
    )
    return GeminiClient(
        settings,
        transport=transport,
        limits={m: ModelLimits(100, 100, 0) for m in ("big", "small")},
        breaker=CircuitBreaker(),
        rate_limiter=RateLimiter(),
        sleep=lambda s: None,
    )


def test_every_raw_reply_and_the_number_of_requests_are_saved(code, release, tmp_path):
    """Also a reply that is not valid, which the client itself throws away."""
    wire = drafts.Counted(FakeTransport("not json", json.dumps(GOOD), "bad", "bad"))
    client = real_client(wire, tmp_path)
    folder = tmp_path / "saved"
    got = drafts.draft("b1", code, release[3], folder, lambda: client, "small", wire)
    assert got.cell.value == "yes"
    assert got.saved["requests"] == 2
    assert got.saved["raw_replies"] == ["not json", json.dumps(GOOD)]
    got = drafts.draft("b2", code, release[3], folder, lambda: client, "small", wire)
    assert (got.cell.value, got.saved["requests"]) == ("no", 2)
    assert got.saved["raw_replies"] == ["bad", "bad"]
    assert wire.sent == 4


def test_no_request_goes_over_the_limit(code, release, tmp_path):
    wire = drafts.Counted(FakeTransport("bad", json.dumps(GOOD)), limit=1)
    client = real_client(wire, tmp_path)
    got = drafts.draft("b1", code, release[3], tmp_path, lambda: client, "small", wire)
    assert (got.cell.value, wire.sent, got.saved["requests"]) == ("not run", 1, 1)


def test_a_saved_draft_for_another_request_is_not_used(code, release, tmp_path):
    drafts.draft("b1", code, release[3], tmp_path, FakeGemini, "m")
    code.location.error = "TypeError: something else"
    gemini = FakeGemini()
    got = drafts.draft("b1", code, release[3], tmp_path, lambda: gemini, "m")
    assert got.cell.value == "not run" and "request has changed" in got.cell.reason
    assert gemini.calls == []


def test_a_line_that_cannot_be_drafted_from_is_a_miss(code, release, tmp_path):
    code.location = None
    code.status, code.reason = "partial", "no traceback was found"
    got = drafts.draft("b1", code, release[3], tmp_path)
    assert (got.cell.value, got.cell.reason) == ("no", "no traceback was found")


# --- the runner --------------------------------------------------------------


def run(ok: bool, output: str = "") -> TestRun:
    return TestRun(ok=ok, summary="s", output=output)


def runs(before=False, after=True, everything=True, output="") -> FixRuns:
    return FixRuns(
        new_test_before=run(before),
        new_test_after=run(after),
        all_tests_after=run(everything, output),
    )


@pytest.mark.parametrize(
    ("result", "want"),
    [
        (runs(), ("yes", "yes", "yes", "yes")),
        (runs(before=True), ("no", "yes", "yes", "yes")),
        (runs(after=False), ("yes", "no", "yes", "yes")),
        (
            runs(everything=False, output="FAILED tests/test_x.py::test_card - x"),
            ("yes", "yes", "no", "no"),
        ),
        (
            runs(everything=False, output="FAILED tests/test_x.py::test_cards - x"),
            ("yes", "yes", "no", "not known"),
        ),
        (
            FixRuns(
                new_test_before=run(False), new_test_after=None, all_tests_after=None
            ),
            ("yes", "not run", "not run", "not run"),
        ),
    ],
)
def test_the_runs_fill_the_last_four_columns(result, want):
    got = score.runs(result, ["test_card"])
    assert tuple(cells(got).values()) == want
    assert list(got) == ["before", "after", "old_tests", "kept"]


def test_the_runner_is_used_or_it_says_why_not(monkeypatch):
    class Fake:
        def run(self, clone, commit, fix, test_file):
            return runs()

    fix = CodeFixResponse.model_construct(status="drafted")
    got, why = runner.try_run(Fake(), Path("c"), "abc", fix, "tests/t.py")
    assert got == runs() and why is None
    monkeypatch.setattr(runner, "find_spec", lambda name: None)
    found, why = runner.load()
    assert found is None and "runner.py" in why
    monkeypatch.setattr(runner, "find_spec", lambda name: object())
    found, why = runner.load()
    assert found is None and "adapter" in why  # present is not the same as connected


# --- the history and the report ----------------------------------------------


def event(at: str, seen: bool = True, **hashes) -> dict:
    return {
        "event": "run", "at": at, "mode": "--no-gemini", "bugs": ["b1"],
        "saw_results": seen, "hashes": {"reader": "1", "bugs": "1"} | hashes,
    }  # fmt: skip


def test_the_history_only_grows(tmp_path):
    file = tmp_path / "history.jsonl"
    history.append({"event": "a"}, file)
    history.append({"event": "b"}, file)
    assert [e["event"] for e in history.load(file)] == ["a", "b"]


def test_a_change_after_a_result_was_seen_is_found():
    first, same = event("t1"), event("t2")
    assert history.changes([first, same]) == []
    assert history.changes([event("t1", seen=False), event("t2", reader="2")]) == []
    got = history.changes([first, event("t2", reader="2"), event("t3", reader="2")])
    assert [(c["at"], c["parts"]) for c in got] == [("t2", ["reader"])]


def test_a_part_that_changed_back_is_still_reported():
    got = history.changes([event("t1"), event("t2", bugs="2"), event("t3")])
    assert [c["at"] for c in got] == ["t2", "t3"]


def results() -> dict:
    yes = score.Cell("yes")
    row = {
        "line": yes, "trigger": score.Cell("no", "wrong field | item"),
        "draft": yes, "before": yes, "after": yes, "old_tests": yes, "kept": yes,
    }  # fmt: skip
    none = {name: score.Cell("n/a", "no line") for name in list(row)[2:]}
    waiting = {name: score.Cell("not run", "not finished") for name in row}
    bugs = [
        {"id": "b1", "service": "x", "title": "One", "cells": row},
        {"id": "b6", "service": "x", "title": "Six", "cells": row | none},
        {"id": "b2", "service": "x", "title": "Two", "cells": waiting},
    ]
    for bug in bugs:
        bug["cells"] = {
            k: {"value": c.value, "reason": c.reason} for k, c in bug["cells"].items()
        }
        bug["rollback"] = {"failures_stop": "yes", "feature_lost": "yes"}
    line = {"n": 3, "text": "    return a"}
    bugs[0]["saved"] = {
        "model": "small", "requests": 1, "error": None, "answer": GOOD,
        "raw_replies": [],
    }  # fmt: skip
    bugs[0]["draft"] = {
        "status": "drafted", "before": [line], "after": [line | {"text": "    return b"}],
    }  # fmt: skip
    bugs[2]["rollback"] = {"failures_stop": "not run", "feature_lost": "not run"}
    return {
        "at": "t2", "mode": "--no-gemini", "base": "apps/shoplite",
        "base_commit": "abc", "bugs": bugs, "runner": "no runner",
    }  # fmt: skip


def test_the_report_counts_and_never_uses_percentages():
    text = report.render(results(), [event("t1")])
    assert "%" not in text
    rows = {r.split("|")[1].strip(): r for r in text.splitlines() if r.startswith("| ")}
    cols = [c.strip() for c in rows["Line right"].split("|")[2:6]]
    assert cols == ["2 of 3", "0", "1", "3"]  # yes, no, not run, applies to
    cols = [c.strip() for c in rows["Draft accepted"].split("|")[2:6]]
    assert cols == ["1 of 2", "0", "1", "2"]
    assert "Runner for drafted code: no runner." in text
    assert "wrong field \\| item" in text  # every miss, and it cannot break the table


def test_the_report_shows_each_draft_also_a_refused_one():
    body = results()
    text = report.render(body, [])
    assert "Requests to Gemini for these drafts: 1 (limit 10)" in text
    assert "- 3 |     return a\n+ 3 |     return b" in text
    body["bugs"][0]["draft"] = {"status": "refused", "before": None, "after": None}
    body["bugs"][0]["cells"]["draft"] = {"value": "no", "reason": "too long"}
    text = report.render(body, [])
    assert "Refused: too long" in text
    assert "- base * rate // scale\n+ base * (rate or 0) // scale" in text
    body["bugs"][0]["saved"] |= {"answer": None, "error": "timeout"}
    body["bugs"][0]["draft"] = None
    assert "No answer: timeout" in report.render(body, [])


def test_the_review_by_reading_stands_apart_and_changes_no_score():
    review = {"written": "By a reviewer, before any test.", "notes": {"b1": "Guesses."}}
    body = results()
    plain, text = report.render(body, []), report.render(body, [], review)
    title = "## Review of the drafts by reading"
    assert title not in plain
    before, rest = text.split(title)
    section, after = rest.split("\n## ", 1)
    assert before + "## " + after == plain  # nothing else moved
    assert "By a reviewer, before any test." in section
    assert "- b1: Guesses." in section
    assert "not that it is correct, so a person approves every fix." in section


def test_the_stored_review_covers_every_saved_draft():
    review = report.load_review()
    assert "AI reviewer" in review["written"]
    assert "before any test ran" in review["written"]
    assert sorted(review["notes"]) == sorted(
        f.stem for f in drafts.SAVED.glob("*.json")
    )


def test_the_report_states_its_limits_and_changes():
    clean = report.render(results(), [event("t1")])
    assert "No code changed after a result was seen" in clean
    changed = report.render(results(), [event("t1"), event("t2", reader="2")])
    assert "No code changed after a result was seen" not in changed
    assert "reader" in changed.split("## Changes after a result was seen")[1]
    for words in (
        "six bugs we wrote ourselves", "after reading the reader's code",
        "not a general success rate", "service was given", "error logging was added",
        "Gemini sees the feature tests", "test_leak_audit.py", "apps/shoplite", "abc", "injected_dependency",
    ):  # fmt: skip
        assert words in clean
    for words in ("resolved", "autonomous", "production-ready"):
        assert words not in clean.lower()
