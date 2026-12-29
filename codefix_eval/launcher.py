"""Runs a saved draft's tests in the product's image, with the product's isolation.

A separate launcher: scripts/test_fix.sh accepts only a registered fix/INC-... worktree of
../shoplite and one fixed test file. This one accepts only our temporary copies of
apps/shoplite, puts the new test in the bug's own test file, and keeps the end of pytest's
output, so that a failure can be told from a broken run.
"""

from __future__ import annotations

import hashlib
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from app.codefix.schemas import CodeFixResponse, DiffLine, FixRuns, TestRun
from codefix_eval import score, shop
from codefix_eval.cell import Cell

SCRIPT = shop.REPO_ROOT / "scripts" / "test_fix.sh"
IMAGE = "roottrace-shop-tests:local"
ISOLATION = (
    "--rm", "--pull=never", "--network=none", "--read-only",
    "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user=10001:10001",
    "--memory=512m", "--memory-swap=512m", "--pids-limit=128", "--cpus=2",
    "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=64m", "--log-driver=none",
)  # fmt: skip
MOUNTED = ("shoplite", "tests", "scripts", "sql", "loadgen", "pyproject.toml")
TIME_LIMIT = ("timeout", "-k", "5s", "180s")
PYTEST = (
    "python", "-m", "pytest", "-q", "--color=no", "--tb=short",
    "-p", "no:cacheprovider", "-p", "no:warnings",
)  # fmt: skip
WAIT_S = 210  # for docker itself, as in app/codefix/runner.py
KEEP_BYTES = 20_000
MIN_FREE = 3 * 1024**3
LEFT_OUT = "tests/test_leak_audit.py"  # tests a script of RootTrace, not the shop
FOLDER_PREFIX = "codefix-eval-"
STEPS = ("new_test_before", "new_test_after", "all_tests_after")


class Broken(Exception):
    """Nothing was measured, and why."""


class Command(NamedTuple):
    isolation: tuple[str, ...]
    mounted: tuple[str, ...]
    image: str
    time_limit: tuple[str, ...]
    pytest: tuple[str, ...]


@dataclass(frozen=True)
class Proof:
    runs: FixRuns
    broken: dict[str, str]  # step: why there is no result
    outputs: dict[str, str]  # step: the end of pytest's output


# --- the command -----------------------------------------------------------------


def product_command() -> Command:
    """What scripts/test_fix.sh gives to `docker run`, read from the script."""
    text = SCRIPT.read_text().replace("\\\n", " ")
    call = re.search(r"docker run (.+?) 2>/dev/null", text)
    image = re.search(r"^image=(\S+)$", text, re.MULTILINE)
    mounted = re.search(r"^for entry in (.+); do$", text, re.MULTILINE)
    if not (call and image and mounted):
        raise Broken("scripts/test_fix.sh has changed: its docker command is not found")
    words = shlex.split(call[1])
    mounts, start = words.index("${mounts[@]}"), words.index("python")
    return Command(
        tuple(words[:mounts]),
        tuple(mounted[1].split()),
        image[1],
        tuple(words[mounts + 2 : start]),
        tuple(words[start:-1]),  # the last word is the target
    )


def our_command() -> Command:
    return Command(ISOLATION, MOUNTED, IMAGE, TIME_LIMIT, PYTEST)


def command(root: Path, target: list[str]) -> list[str]:
    mounts = []
    for entry in MOUNTED:
        mounts += [
            "--mount",
            f"type=bind,src={root / entry},dst=/work/{entry},readonly",
        ]
    return [
        "docker", "run", *ISOLATION, *mounts, IMAGE, *TIME_LIMIT, *PYTEST, *target,
    ]  # fmt: skip


def docker_env() -> dict[str, str]:
    """For the docker client. The container itself gets no variable at all."""
    names = ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG")
    return {name: os.environ[name] for name in names if name in os.environ}


def missing() -> str | None:
    """Why drafted code cannot be tested here, or None."""
    ours, product = our_command(), product_command()
    for name in ("isolation", "mounted", "image", "time_limit"):
        if getattr(ours, name) != getattr(product, name):
            return f"scripts/test_fix.sh now has another {name}: compare launcher.py"
    try:
        found = subprocess.run(
            ["docker", "image", "inspect", IMAGE],
            capture_output=True, timeout=30, env=docker_env(), check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return "docker does not answer"
    if found.returncode != 0:
        return f"no image {IMAGE}: run `bash scripts/test_fix.sh --build`"
    return None


def check_disk() -> None:
    free = shutil.disk_usage(tempfile.gettempdir()).free
    if free < MIN_FREE:
        sys.exit(f"stopped: {free / 1024**3:.1f} GB is free, less than 3 GB")


# --- the copy --------------------------------------------------------------------


def copy_of(release: shop.Release, folder: Path) -> Path:
    root = shop.files_at(release, release.new, folder)
    (root / LEFT_OUT).unlink()
    return root


def _shop_files() -> dict[str, str]:
    """path: git's hash of its content, for apps/shoplite at BASE_COMMIT."""
    listed = shop._git(
        shop.REPO_ROOT, "ls-tree", "-r", f"{shop.BASE_COMMIT}:{shop.BASE}"
    )
    rows = (line.split("\t") for line in listed.decode().splitlines())
    files = {path: info.split()[2] for info, path in rows}
    del files[LEFT_OUT]
    return files


def _blob(file: Path) -> str:
    data = file.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def check_copy(root: Path, may_differ: set[str]) -> None:
    """`root` is in one of our temporary folders and holds exactly the files of
    apps/shoplite; only those in `may_differ` may have other content."""

    def refuse(why: str) -> Broken:
        return Broken(f"refused {root}: {why}")

    temp = Path(tempfile.gettempdir()).resolve()
    if root.is_symlink() or not root.is_dir():
        raise refuse("not a folder")
    real = root.resolve()
    inside = real.relative_to(temp).parts if real.is_relative_to(temp) else ()
    if len(inside) < 2 or not inside[0].startswith(FOLDER_PREFIX):
        raise refuse("not one of our temporary copies")
    if re.search(r"[,\n]", str(real)):
        raise refuse("its name cannot be mounted")
    want = _shop_files()
    found = set()
    for entry in real.rglob("*"):
        name = entry.relative_to(real).as_posix()
        if entry.is_symlink() or not (entry.is_dir() or entry.is_file()):
            raise refuse(f"{name} is a link or a special file")
        if entry.is_file():
            if name not in want:
                raise refuse(f"{name} is not a file of the shop")
            if name not in may_differ and _blob(entry) != want[name]:
                raise refuse(f"{name} was changed")
            found.add(name)
    if found != set(want):
        raise refuse(f"{min(set(want) - found)} is missing")


def _add_test(root: Path, fix: CodeFixResponse, test_file: str) -> None:
    file = root / test_file
    text = file.read_text()
    if re.search(rf"^\s*(async )?def {re.escape(fix.test_name)}\b", text, re.MULTILINE):
        raise Broken(f"{test_file} already has a test named {fix.test_name}")
    file.write_text(text.rstrip("\n") + "\n\n\n" + fix.test_code.strip("\n") + "\n")


def _apply(root: Path, path: str, before: list[DiffLine], after: list[DiffLine]):
    file = root / path
    lines = file.read_text().split("\n")
    start = before[0].n - 1
    stop = start + len(before)
    if lines[start:stop] != [line.text for line in before]:
        raise Broken(f"the draft does not fit {path} of this release")
    lines[start:stop] = [line.text for line in after]
    file.write_text("\n".join(lines))


# --- a run -----------------------------------------------------------------------


def _docker(args: list[str]) -> tuple[int, str]:
    """Its exit status and the last KEEP_BYTES of all it printed."""
    script = f'set -o pipefail; "$@" 2>&1 | tail -c {KEEP_BYTES}'
    child = subprocess.Popen(
        ["bash", "-c", script, "launcher", *args],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, env=docker_env(),
        start_new_session=True,
    )  # fmt: skip
    try:
        out, _ = child.communicate(timeout=WAIT_S)
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        child.communicate()
        return 124, "docker did not end"
    return child.returncode, out.decode(errors="replace")


def verdict(code: int, output: str) -> TestRun:
    """Passed or failed; anything else, such as an error in a fixture, is `Broken`."""
    last = output.strip().rsplit("\n", 1)[-1]
    if code == 124:
        raise Broken(f"timed out; last line: {last}")
    summary = re.fullmatch(r"(\d+ \w+(?:, \d+ \w+)*) in [\d.]+s(?: \([\d:]+\))?", last)
    if summary is None:
        raise Broken(f"no result, exit status {code}: {last[:200]}")
    count = {word: int(n) for n, word in re.findall(r"(\d+) (\w+)", summary[1])}
    if code == 0 and "passed" in count and set(count) <= {"passed", "deselected"}:
        ok = True
    elif code == 1 and "failed" in count and not {"error", "errors"} & set(count):
        ok = False
    else:
        raise Broken(f"no clean result, exit status {code}: {last}")
    failed = [line for line in output.splitlines() if line.startswith("FAILED ")]
    return TestRun(ok=ok, summary=summary[1], output="\n".join(failed))


def run_tests(root: Path, target: list[str], may_differ: set[str]) -> tuple[int, str]:
    """The only place that starts a container."""
    check_copy(root, may_differ)
    check_disk()
    return _docker(command(root.resolve(), target))


def prove(
    release: shop.Release,
    fix: CodeFixResponse,
    test_file: str,
    steps: tuple[str, ...] = STEPS,
) -> Proof:
    """The new test before and after the fix, and all old tests with the fix. Each step
    has its own container and only reads its copy, so they run at the same time."""
    if not {fix.path, test_file} <= set(_shop_files()):
        raise Broken(f"{fix.path} is not a file of the shop")
    changed = {fix.path, test_file}
    before = copy_of(release, release.clone.parent / "test-before")
    after = copy_of(release, release.clone.parent / "test-after")
    for root in (before, after):
        _add_test(root, fix, test_file)
    _apply(after, fix.path, fix.before, fix.after)

    new = f"{test_file}::{fix.test_name}"
    # The new test has its own column: failing there does not make an old test fail.
    old = ["tests", f"--deselect={new}"]
    work = {
        "new_test_before": (before, [new]),
        "new_test_after": (after, [new]),
        "all_tests_after": (after, old),
    }
    runs: dict[str, TestRun | None] = dict.fromkeys(STEPS)
    broken: dict[str, str] = {}
    outputs: dict[str, str] = {}

    def keep(name: str, code: int, output: str) -> TestRun | None:
        outputs[name] = output
        try:
            return verdict(code, output)
        except Broken as exc:
            broken[name] = str(exc)
            return None

    with ThreadPoolExecutor(len(STEPS)) as pool:
        waiting = {s: pool.submit(run_tests, *work[s], changed) for s in steps}
    for name, done in waiting.items():
        runs[name] = keep(name, *done.result())

    every = runs["all_tests_after"]
    if every is not None and not every.ok:
        # Is it the fix? Not if they fail without it too.
        without = keep("all_tests_before", *run_tests(before, old, changed))
        if without is None or not without.ok:
            broken["all_tests_after"] = "old tests do not pass without the fix either"
            runs["all_tests_after"] = None
    return Proof(FixRuns(**runs), broken, outputs)


# --- what it means ---------------------------------------------------------------


def bug_in(
    output: str, *, file: str, line: int, function: str, error: str
) -> str | None:
    """The part of the output that shows the bug's own error at the bug's own line: in a
    logged traceback, or in the one pytest prints."""
    name, func, err = re.escape(file), re.escape(function), re.escape(error)
    logged = (
        rf'^  File "/work/{name}", line {line}, in {func}\n(?:    .*\n){{0,2}}{err}$'
    )
    raised = rf"^{name}:{line}: in {func}\n(?:    .*\n){{0,2}}E   {err}$"
    found = re.search(f"{logged}|{raised}", output, re.MULTILINE)
    return found[0] if found else None


def bug_shown(proof: Proof, truth: dict) -> str | None:
    where = {name: truth[name] for name in ("file", "line", "function", "error")}
    return bug_in(proof.outputs.get("new_test_before", ""), **where)


STEP_OF = {
    "before": "new_test_before",
    "after": "new_test_after",
    "old_tests": "all_tests_after",
    "kept": "all_tests_after",
}


def cells(proof: Proof, truth: dict) -> dict[str, Cell]:
    """The scoring of score.py, with the reason of a broken run, and one condition: a new
    test that fails before the fix counts only if the bug made it fail."""
    out = score.runs(proof.runs, truth["feature_tests"])
    for name, step in STEP_OF.items():
        if step in proof.broken:
            out[name] = Cell("not run", proof.broken[step])
    if out["before"].value == "yes" and bug_shown(proof, truth) is None:
        out["before"] = Cell(
            "no", "it fails without the fix, but not because of the bug"
        )
    return out


def saved(proof: Proof, truth: dict) -> dict:
    """For test_runs.json and the report."""
    return {
        "runs": proof.runs.model_dump(mode="json"),
        "broken": proof.broken,
        "bug_shown_before": bug_shown(proof, truth),
        "outputs": proof.outputs,
    }
