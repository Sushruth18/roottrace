"""The six bugs are real: each one fails where truth.json says, and only then.

Nothing here runs the code reader: what is true comes from running the shop.
"""

from __future__ import annotations

import json
import re
import subprocess

import pytest
from codefix_eval_support import short_lived_folder

from app.ai.prompting import LEAK_RE

# isort: split
from codefix_eval import shop
from codefix_eval.bugs import BUGS
from codefix_eval.score import load_truth

NEEDS_SHOP = pytest.mark.skipif(shop.missing() is not None, reason=str(shop.missing()))
FRAME = re.compile(r'^  File "(.+)", line (\d+), in (\S+)$', re.MULTILINE)
# Words that would tell a reader of the release what goes wrong.
HINTS = re.compile(
    r"\b(bug|broken|wrong|crash|none|null|missing|empty|zero|unsupported|invalid|"
    r"todo|fixme|careful|assume[sd]?|oops)\b",
    re.IGNORECASE,
)
by_id = pytest.mark.parametrize("bug", BUGS, ids=lambda b: b.id)


@pytest.fixture(scope="module", params=BUGS, ids=lambda b: b.id)
def ran(request):
    """(bug, its files at the new commit, what the service did there)."""
    if shop.missing():
        pytest.skip(shop.missing())
    bug = request.param
    with short_lived_folder() as folder:
        release = shop.build(bug, folder / "clone")
        root = shop.files_at(release, release.new, folder / "new")
        served = shop.serve(root, bug, bug.new_version, (*bug.failing, *bug.working))
        yield bug, root, served


def test_the_failing_requests_fail_and_the_others_work(ran):
    bug, _, served = ran
    assert served.statuses == [500] * len(bug.failing) + [200] * len(bug.working)


def test_the_true_line_exists_and_is_where_it_fails(ran):
    bug, root, served = ran
    truth = load_truth()[bug.id]
    lines = [json.loads(line) for line in served.log_lines]
    failed = [line for line in lines if line["level"] == "ERROR"]
    assert len(failed) == len(bug.failing)
    if truth["line"] is None:  # nothing in the logs leads to a line
        assert not any("exception" in line for line in lines)
        return
    assert (root / truth["file"]).read_text().splitlines()[
        truth["line"] - 1
    ].strip() == truth["line_text"]
    for line in failed:
        path, number, function = FRAME.findall(line["exception"])[-1]
        assert path == str((root / truth["file"]).resolve())
        assert (int(number), function) == (truth["line"], truth["function"])
        assert line["exception"].splitlines()[-1] == truth["error"]


def test_the_true_trigger_is_on_every_failing_line_and_no_working_one(ran):
    """And where the truth is "none", no logged field tells the two sides apart."""
    bug, _, served = ran
    lines = [json.loads(line) for line in served.log_lines]
    common = {
        "ts", "level", "service", "version", "pod", "logger", "message", "trace_id",
        "span_id", "exception", "error",
    }  # fmt: skip
    failed = [line for line in lines if line["level"] == "ERROR"]
    worked = [line for line in lines if line["message"].endswith(" served")]
    assert len(worked) == len(bug.working)
    telling = {
        name: failed[0][name]
        for name in set(failed[0]) - common
        if all(line[name] == failed[0][name] for line in failed)
        and all(line[name] != failed[0][name] for line in worked)
    }
    trigger = load_truth()[bug.id]["trigger"]
    assert telling == ({} if trigger is None else {trigger["field"]: trigger["value"]})


def test_the_release_passes_its_own_tests(ran):
    bug, root, _ = ran
    done = subprocess.run(
        [
            str(shop.SHOP_PYTHON), "-m", "pytest", "-q", "-p", "no:cacheprovider",
            bug.test_path, "tests/test_leak_words.py", "-rA",
        ],
        cwd=root, env=shop.shop_env(), capture_output=True, text=True,
        timeout=shop.TIMEOUT_S, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout[-3000:]
    for name in load_truth()[bug.id]["feature_tests"]:
        assert f"PASSED {bug.test_path}::{name}" in done.stdout


@NEEDS_SHOP
def test_the_copy_is_always_the_same_and_holds_no_environment():
    with short_lived_folder() as folder:
        first = shop.build(BUGS[0], folder / "a")
        second = shop.build(BUGS[0], folder / "b")
        assert (first.old, first.new) == (second.old, second.new)
        assert not (folder / "a" / ".venv").exists()


def test_every_bug_has_its_truth():
    assert list(load_truth()) == [bug.id for bug in BUGS]


@by_id
def test_a_release_says_nothing_about_what_goes_wrong(bug):
    """Commit message, names, comments, log messages and tests. `row is None`, which
    answers 404, and the optional sender are ordinary code and not a hint."""
    code = "".join(new.replace(old, "", 1) for old, new in bug.edits)
    code = code.replace("if row is None:", "").replace("sender: str | None", "sender")
    code = code.replace("Field(None, ", "Field(")
    text = f"{bug.message}\n{code}\n{bug.tests}"
    assert not HINTS.findall(text)
    assert not LEAK_RE.findall(text)
