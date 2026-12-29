"""Compares answers with the truth. The only module that opens truth.json."""

from __future__ import annotations

import json
import re
from pathlib import Path

from app.codefix.schemas import CodeResponse, FixRuns, TestRun
from codefix_eval.cell import Cell

TRUTH_FILE = Path(__file__).with_name("truth.json")

COLUMNS = {
    "line": "Line right",
    "trigger": "Trigger right",
    "draft": "Draft accepted",
    "before": "New test failed before",
    "after": "New test passed after",
    "old_tests": "All old tests pass",
    "kept": "Feature kept",
}


def load_truth() -> dict[str, dict]:
    return json.loads(TRUTH_FILE.read_text())


def _same(a: object, b: object) -> bool:
    return type(a) is type(b) and a == b  # 0 is not False


def reader(truth: dict, code: CodeResponse) -> dict[str, Cell]:
    """Where the truth is "none", only no answer is right."""
    said = code.reason or "the reader gave no reason"
    location, trigger = code.location, code.trigger

    if location is None:
        line = Cell("yes") if truth["line"] is None else Cell("no", f"no line: {said}")
    elif truth["line"] is None:
        line = Cell("no", f"gave {location.path}:{location.line}; the answer is none")
    elif (location.path, location.line) != (truth["file"], truth["line"]):
        line = Cell(
            "no",
            f"gave {location.path}:{location.line}, not {truth['file']}:{truth['line']}",
        )
    elif not location.line_confirmed:
        line = Cell("no", f"the right line, but not confirmed: {said}")
    else:
        line = Cell("yes")

    want = truth["trigger"]
    if trigger is None:
        found = Cell("yes") if want is None else Cell("no", f"no trigger: {said}")
    elif want is None:
        found = Cell(
            "no", f"gave {trigger.field} = {trigger.value!r}; the answer is none"
        )
    elif trigger.field != want["field"] or not _same(trigger.value, want["value"]):
        found = Cell(
            "no",
            f"gave {trigger.field} = {trigger.value!r}, "
            f"not {want['field']} = {want['value']!r}",
        )
    else:
        found = Cell("yes")
    return {"line": line, "trigger": found}


def runs(result: FixRuns, feature_tests: list[str]) -> dict[str, Cell]:
    def ran(run: TestRun | None, wanted: bool, miss: str) -> Cell:
        if run is None:
            return Cell("not run", "the runner did not run it")
        return Cell("yes") if run.ok == wanted else Cell("no", f"{miss}: {run.summary}")

    every = result.all_tests_after
    if every is None:
        kept = Cell("not run", "the runner did not run all tests")
    elif every.ok:
        kept = Cell("yes")
    else:
        broken = [t for t in feature_tests if re.search(rf"\b{t}\b", every.output)]
        kept = (
            Cell("no", f"{', '.join(broken)} fails with the fix")
            if broken
            else Cell("not known", "tests fail, but the output names no feature test")
        )
    return {
        "before": ran(result.new_test_before, False, "it passes without the fix"),
        "after": ran(result.new_test_after, True, "it fails with the fix"),
        "old_tests": ran(every, True, "tests fail with the fix"),
        "kept": kept,
    }
