"""The launcher of codefix_eval, on a made-up release of the shop. The six real bugs are
run only by codefix_eval/run.py, so that every result anyone saw is in its history."""

from __future__ import annotations

import json
import subprocess
from itertools import pairwise
from pathlib import Path

import pytest
from codefix_eval_support import REPO_ROOT, short_lived_folder

# isort: split
from codefix_eval import drafts, launcher, report, score, shop
from codefix_eval.bugs import BUGS, Bug

from app.codefix import apply
from app.codefix.schemas import CodeFixResponse, DiffLine, FixRuns, TestRun

NEEDS_SHOP = pytest.mark.skipif(shop.missing() is not None, reason=str(shop.missing()))
NEEDS_IMAGE = pytest.mark.skipif(
    shop.missing() is not None or launcher.missing() is not None,
    reason=str(shop.missing() or launcher.missing()),
)
ANCHOR = "    return _product(row)\n"
BUG = Bug(
    id="made-up",
    service="catalog",
    old_version="1",
    new_version="2",
    message="catalog: shares",
    edits=((ANCHOR, ANCHOR + "\n\ndef share(total, parts):\n    return total // parts\n"),),
    tests="\n\ndef test_share():\n    from shoplite.services.catalog import share\n"
    "    assert share(6, 2) == 3\n",
    failing=(),
    working=(),
    rows={},
)  # fmt: skip
GOOD_TEST = (
    "def test_no_parts():\n    from shoplite.services.catalog import share\n"
    "    assert share(6, 0) == 0\n"
)
ERROR = "ZeroDivisionError: integer division or modulo by zero"


@pytest.fixture
def release():
    with short_lived_folder() as folder:
        yield shop.build(BUG, folder / "clone")


def line_of(release) -> int:
    text = (release.clone / BUG.path).read_text().splitlines()
    return text.index("    return total // parts") + 1


def fix(release, after="    return total // parts if parts else 0", **changes):
    n = line_of(release)
    values = {
        "status": "drafted",
        "path": BUG.path,
        "before": [{"n": n, "text": "    return total // parts"}],
        "after": [{"n": n, "text": after}],
        "test_name": "test_no_parts",
        "test_code": GOOD_TEST,
        "reason": None, "explanation": "", "checks": [], "draft_hash": "x",
        "approved_by": None, "branch": None, "pull_request": None,
        "runs": {k: None for k in FixRuns.model_fields},
    }  # fmt: skip
    return CodeFixResponse.model_validate(values | changes)


def prove(release, drafted, steps=launcher.STEPS):
    return launcher.prove(release, drafted, BUG.test_path, steps)


# --- the same isolation as the product -----------------------------------------


def test_the_docker_flags_and_limits_are_those_of_test_fix_sh():
    product = launcher.product_command()
    assert launcher.ISOLATION == product.isolation
    assert launcher.TIME_LIMIT == product.time_limit
    assert launcher.MOUNTED == product.mounted
    assert launcher.IMAGE == product.image
    assert "--network=none" in product.isolation  # so the parser did read the flags
    assert "--memory=512m" in product.isolation
    assert "180s" in product.time_limit
    # Only what is shown of a failure differs.
    assert [a for a in launcher.PYTEST if a != "--tb=short"] == [
        a for a in product.pytest if a != "--tb=no"
    ]


def test_every_mount_is_read_only_and_nothing_else_goes_in(tmp_path):
    command = launcher.command(tmp_path, ["tests"])
    mounts = [b for a, b in pairwise(command) if a == "--mount"]
    assert len(mounts) == len(launcher.MOUNTED)
    assert all(m.endswith(",readonly") for m in mounts)
    text = " ".join(command)
    for flag in (" -e ", "--env", " -v ", "--volume", "--privileged", "docker.sock"):
        assert flag not in text


def test_no_setting_of_the_developer_reaches_docker(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert "GEMINI_API_KEY" not in launcher.docker_env()


# --- which folders may run -------------------------------------------------------


@NEEDS_SHOP
def test_only_a_temporary_copy_of_the_shop_is_accepted(release):
    allowed = {BUG.path, BUG.test_path}
    good = launcher.copy_of(release, release.clone.parent / "ok")
    launcher.check_copy(good, allowed)
    assert not (good / "tests/test_leak_audit.py").exists()
    for other in (
        REPO_ROOT / "apps/shoplite",
        REPO_ROOT.parent / "shoplite",
        REPO_ROOT,
        release.clone,  # it has a .git
        release.clone.parent,
        Path("/"),
        release.clone.parent / "not-there",
    ):
        with pytest.raises(launcher.Broken, match="refused"):
            launcher.check_copy(other, allowed)


@NEEDS_SHOP
def test_a_copy_with_another_file_changed_added_or_linked_is_refused(release):
    allowed = {BUG.path, BUG.test_path}
    folder = release.clone.parent
    changed = launcher.copy_of(release, folder / "changed")
    (changed / "tests/conftest.py").write_text("")
    added = launcher.copy_of(release, folder / "added")
    (added / "tests/extra.py").write_text("")
    linked = launcher.copy_of(release, folder / "linked")
    (linked / "sql/seed.sql").unlink()
    (linked / "sql/seed.sql").symlink_to(REPO_ROOT / "README.md")
    whole = folder / "whole"
    whole.symlink_to(launcher.copy_of(release, folder / "target"))
    for bad in (changed, added, linked, whole):
        with pytest.raises(launcher.Broken, match="refused"):
            launcher.check_copy(bad, allowed)


@NEEDS_SHOP
def test_docker_is_never_called_for_a_refused_folder(monkeypatch):
    def never(*a, **k):
        raise AssertionError("docker was called")

    monkeypatch.setattr(launcher, "_docker", never)
    with pytest.raises(launcher.Broken, match="refused"):
        launcher.run_tests(REPO_ROOT.parent / "shoplite", ["tests"], set())


@NEEDS_SHOP
@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"before": [{"n": 1, "text": "something else"}]}, "does not fit"),
        ({"path": "../../outside.py"}, "not a file of the shop"),
        (
            {"test_name": "test_share", "test_code": "def test_share(): 0"},
            "already has",
        ),
    ],
)
def test_a_draft_that_does_not_fit_the_release_is_a_broken_run(release, changes, why):
    with pytest.raises(launcher.Broken, match=why):
        prove(release, fix(release, **changes))


def test_it_stops_when_less_than_3_gb_is_free(monkeypatch):
    usage = launcher.shutil.disk_usage("/")
    free = usage._replace(free=3 * 1024**3 - 1)
    monkeypatch.setattr(launcher.shutil, "disk_usage", lambda path: free)
    with pytest.raises(SystemExit, match="3 GB"):  # not hidden as one bug's error
        launcher.check_disk()
    enough = usage._replace(free=3 * 1024**3)
    monkeypatch.setattr(launcher.shutil, "disk_usage", lambda path: enough)
    launcher.check_disk()


# --- what a pytest run says --------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "last", "want"),
    [
        (0, "1 passed in 0.52s", True),
        (0, "210 passed, 1 deselected in 61.52s (0:01:01)", True),
        (1, "1 failed in 0.52s", False),
        (1, "1 failed, 209 passed, 1 deselected in 9.52s", False),
        (1, "1 error in 0.52s", None),  # a fixture or a file that does not load
        (1, "1 failed, 1 error in 0.52s", None),
        (2, "1 error in 0.52s", None),
        (4, "no tests ran in 0.01s", None),
        (0, "1 skipped in 0.01s", None),
        (124, "tests/test_x.py .", None),
        (125, "docker: no such image", None),
        (137, "", None),
        (1, "Traceback", None),
    ],
)
def test_a_failure_is_told_from_a_broken_run(code, last, want):
    output = f"...\n{last}\n"
    if want is None:
        with pytest.raises(launcher.Broken) as got:
            launcher.verdict(code, output)
        assert (last or "137") in str(got.value) or code == 124
    else:
        assert launcher.verdict(code, output).ok is want


LOGGED = """\
E   KeyError: 'badge'
------------------------------ Captured log call -------------------------------
ERROR    shoplite.catalog:catalog.py:88 failed
Traceback (most recent call last):
  File "/work/shoplite/services/catalog.py", line 85, in get
    share(1, 0)
  File "/work/shoplite/services/catalog.py", line 67, in share
    return total // parts
           ~~~~~~^^~~~~~~
ZeroDivisionError: integer division or modulo by zero
1 failed in 0.1s
"""
RAISED = """\
tests/test_catalog.py:90: in test_no_parts
    assert share(6, 0) == 0
shoplite/services/catalog.py:67: in share
    return total // parts
E   ZeroDivisionError: integer division or modulo by zero
"""
WHERE = {"file": BUG.path, "line": 67, "function": "share", "error": ERROR}


@pytest.mark.parametrize("output", [LOGGED, RAISED])
def test_the_line_of_the_bug_is_found_in_a_log_and_in_a_test_error(output):
    got = launcher.bug_in(output, **WHERE)
    assert got and "67" in got and "ZeroDivisionError" in got
    for other in ({"line": 68}, {"function": "x"}, {"error": "KeyError: 'badge'"}):
        assert launcher.bug_in(output, **(WHERE | other)) is None


# --- the cells ---------------------------------------------------------------------

TRUTH = WHERE | {"feature_tests": ["test_share"]}


def proof(output=LOGGED, broken=None, **runs):
    all_runs = {
        "new_test_before": TestRun(ok=False, summary="1 failed", output=""),
        "new_test_after": TestRun(ok=True, summary="1 passed", output=""),
        "all_tests_after": TestRun(ok=True, summary="9 passed", output=""),
    } | runs
    return launcher.Proof(
        FixRuns(**all_runs), broken or {}, {"new_test_before": output}
    )


def test_failing_before_counts_only_when_the_bug_caused_it():
    assert launcher.cells(proof(), TRUTH)["before"].value == "yes"
    got = launcher.cells(proof(output="E   NameError: name 'x'\n1 failed"), TRUTH)[
        "before"
    ]
    assert got.value == "no" and "not because of the bug" in got.reason


def test_a_broken_step_is_not_run_and_keeps_its_reason():
    got = launcher.cells(
        proof(broken={"all_tests_after": "timed out"}, all_tests_after=None), TRUTH
    )
    assert (got["old_tests"].value, got["old_tests"].reason) == ("not run", "timed out")
    assert (got["kept"].value, got["kept"].reason) == ("not run", "timed out")
    assert got["after"].value == "yes"


def test_a_failed_fix_is_no():
    failed = TestRun(ok=False, summary="1 failed", output="")
    assert launcher.cells(proof(new_test_after=failed), TRUTH)["after"].value == "no"


# --- in the real container -----------------------------------------------------------


@NEEDS_IMAGE
def test_a_good_fix_is_proven(release):
    got = prove(release, fix(release))
    assert got.broken == {}
    assert not got.runs.new_test_before.ok
    assert got.runs.new_test_after.ok and got.runs.all_tests_after.ok
    where = WHERE | {"line": line_of(release)}
    assert launcher.bug_in(got.outputs["new_test_before"], **where)


@NEEDS_IMAGE
def test_a_fix_that_breaks_the_feature_names_the_old_test(release):
    got = prove(release, fix(release, after="    return 0"))
    assert got.runs.new_test_after.ok
    assert not got.runs.all_tests_after.ok
    assert "test_share" in got.runs.all_tests_after.output


@NEEDS_IMAGE
def test_a_missing_fixture_is_a_broken_run_with_its_output(release):
    code = "def test_no_parts(no_such_fixture):\n    pass\n"
    got = prove(release, fix(release, test_code=code), launcher.STEPS[:2])
    assert got.runs.new_test_before is None and got.runs.new_test_after is None
    assert "1 error" in got.broken["new_test_before"]
    assert "no_such_fixture" in got.outputs["new_test_before"]


@NEEDS_IMAGE
def test_inside_there_is_no_network_no_writing_and_another_user(release):
    code = """def test_no_parts():
    import os, pathlib, socket, pytest
    assert os.getuid() == 10001
    with pytest.raises(OSError):
        socket.create_connection(("1.1.1.1", 53), timeout=2)
    for name in ("/work/shoplite/x", "/work/x", "/opt/x"):
        with pytest.raises(OSError):
            pathlib.Path(name).write_text("x")
    assert not [k for k in os.environ if "KEY" in k and k != "GPG_KEY"]
    assert pathlib.Path("/sys/fs/cgroup/memory.max").read_text().strip() == str(512 * 2**20)
    assert pathlib.Path("/sys/fs/cgroup/pids.max").read_text().strip() == "128"
"""
    got = prove(release, fix(release, test_code=code), ("new_test_after",))
    assert got.runs.new_test_after.ok, got.outputs["new_test_after"]


@NEEDS_IMAGE
def test_no_container_is_left(release):
    prove(release, fix(release), ("new_test_after",))
    left = subprocess.run(
        ["docker", "ps", "-aq", "--filter", f"ancestor={launcher.IMAGE}"],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    assert left.stdout == ""


# --- the report -----------------------------------------------------------------------


def test_the_outcome_of_every_review_note_is_stated():
    outcome = report.load_outcome()
    assert sorted(outcome["notes"]) == sorted(report.load_review()["notes"])
    assert all(note.strip() for note in outcome["notes"].values())


def test_the_report_shows_the_flags_and_what_pytest_said():
    broken = proof(broken={"all_tests_after": "timed out"}, all_tests_after=None)
    text = "\n".join(report._tests({"b1": launcher.saved(broken, TRUTH)}))
    for words in (
        "same image and isolation as the product, but a separate launcher",
        "test_leak_audit.py` was left out",
        "added after the drafts were seen",
        "measures the fixes, not the approval step",
        "timed out",
        "line 67, in share",
    ):
        assert words in " ".join(text.split())
    differs = [row for row in text.splitlines() if row.endswith("| differs |")]
    assert [r.split("|")[2:4] for r in differs] == [
        [" `--tb=no` ", " - "],
        [" - ", " `--tb=short` "],
    ]


@NEEDS_SHOP
@pytest.mark.parametrize("bug", BUGS[:5], ids=lambda b: b.id)
def test_approval_would_refuse_the_test_and_the_change_of_a_saved_draft(
    bug, monkeypatch
):
    """What the report says about the approval step, asked of the product itself."""
    answer = json.loads((drafts.SAVED / f"{bug.id}.json").read_text())["answer"]
    assert "(start)" in answer["test_code"]
    with short_lived_folder() as folder:
        tree = shop.build(bug, folder.resolve() / "clone").clone
        old, new = answer["old_text"], answer["new_text"]
        # Whole lines, without the first ones that stay the same, as in the product.
        start = (tree / bug.path).read_text().split(old)[0].count("\n") + 1
        before, after = old.split("\n"), new.split("\n")
        while before[1:] and before[0] == after[0]:
            before, after, start = before[1:], after[1:], start + 1
        saved = CodeFixResponse.model_construct(
            path=bug.path,
            before=[DiffLine(n=start + i, text=t) for i, t in enumerate(before)],
            after=[DiffLine(n=start + i, text=t) for i, t in enumerate(after)],
            test_name=answer["test_name"],
            test_code=answer["test_code"],
        )
        with pytest.raises(ValueError, match="Expected one|Only the edited"):
            apply._check_test(saved, score.load_truth()[bug.id]["function"])
        monkeypatch.setattr(apply, "_check_test", lambda *a: None)
        with pytest.raises((ValueError, TypeError), match="return expression"):
            apply._edited_source(tree, saved)
