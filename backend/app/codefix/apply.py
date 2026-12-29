"""Prove an approved draft on its own branch, never on the developer's checkout."""

from __future__ import annotations

import ast
import os
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from app.codefix import runner, store
from app.codefix.schemas import CodeFixResponse

TEST_FILE = "tests/test_code_fix.py"


class Superseded(Exception):
    """Another request has replaced or already claimed this run."""


def _check_test(fix: CodeFixResponse, function: str) -> None:
    """Accept a direct call with literal arguments and one expected literal.

    A drafted file must not register plugins, replace the reporter or execute
    unrelated statements. Import the edited function either locally or at module level.
    """
    if len(fix.test_code) > 8192 or re.search(r"coding[:=]", fix.test_code):
        raise ValueError("Unsupported test source")
    module = ast.parse(fix.test_code)
    test = module.body[-1] if module.body else None
    if not isinstance(test, ast.FunctionDef) or test.name != fix.test_name:
        raise ValueError("Expected one named test")
    statements = module.body[:-1] + test.body
    if len(statements) != 2 or not isinstance(statements[1], ast.Assert):
        raise ValueError("Expected one import and one assertion")
    imp, assertion = statements
    if (
        not isinstance(imp, ast.ImportFrom)
        or imp.level
        or imp.module != fix.path[:-3].replace("/", ".")
        or len(imp.names) != 1
        or imp.names[0].name != function
        or imp.names[0].asname
        or test.decorator_list
        or test.type_params
        or test.returns
        or test.args.args
        or test.args.posonlyargs
        or test.args.kwonlyargs
        or test.args.vararg
        or test.args.kwarg
        or assertion.msg
    ):
        raise ValueError("Only the edited function may be tested")
    expr = assertion.test
    if (
        not isinstance(expr, ast.Compare)
        or len(expr.ops) != 1
        or not isinstance(expr.ops[0], ast.Eq)
        or not isinstance(expr.left, ast.Call)
        or not isinstance(expr.left.func, ast.Name)
        or expr.left.func.id != function
        or expr.left.keywords
        or not all(
            isinstance(arg, ast.Constant) for arg in expr.left.args + expr.comparators
        )
    ):
        raise ValueError("Expected a literal regression check")


def _only_adds_none_guard(original: str, edited: str, index: int) -> bool:
    """Whether the whole difference is, in the module's `index`th statement (a function):
    `if <param> is None: <param> = <number>` put first after the docstring, and at most
    that parameter's hint going from `T` to `T | None`."""
    before, after = ast.parse(original), ast.parse(edited)
    if len(after.body) != len(before.body):
        return False
    old, new = before.body[index], after.body[index]
    if not isinstance(new, ast.FunctionDef) or len(new.body) != len(old.body) + 1:
        return False
    at = 0 if ast.get_docstring(old) is None else 1
    match new.body[at]:
        case ast.If(
            test=ast.Compare(
                left=ast.Name(id=name),
                ops=[ast.Is()],
                comparators=[ast.Constant(value=None)],
            ),
            body=[
                ast.Assign(targets=[ast.Name(id=target)], value=ast.Constant(value=v))
            ],
            orelse=[],
        ) if target == name and type(v) in (int, float):
            del new.body[at]
        case _:
            return False
    params = [
        [*f.args.posonlyargs, *f.args.args, *f.args.kwonlyargs] for f in (old, new)
    ]
    pair = next((p for p in zip(*params) if p[1].arg == name), None)
    if pair is None:
        return False
    old_hint, new_arg = pair[0].annotation, pair[1]
    match new_arg.annotation:
        case ast.BinOp(left=left, op=ast.BitOr(), right=ast.Constant(value=None)) if (
            old_hint and ast.dump(left) == ast.dump(old_hint)
        ):
            new_arg.annotation = old_hint
    return ast.dump(before) == ast.dump(after)


def _check_edit(original: str, edited: str, fix: CodeFixResponse) -> None:
    """Limit executable changes to the function under test: its return expression, or
    one `None` guard (see _only_adds_none_guard)."""
    before, after = ast.parse(original), ast.parse(edited)
    line = fix.before[0].n
    for index, fn in enumerate(before.body):
        if not isinstance(fn, ast.FunctionDef) or not (
            fn.lineno <= line <= fn.end_lineno
        ):
            continue
        if _only_adds_none_guard(original, edited, index):
            _check_test(fix, fn.name)
            return
        params = {arg.arg for arg in fn.args.args}
        old = next(
            (s for s in fn.body if isinstance(s, ast.Return) and s.lineno == line), None
        )
        new = next(
            (
                s
                for s in ast.walk(after)
                if isinstance(s, ast.Return) and s.lineno == line
            ),
            None,
        )
        if not old or not new or not new.value:
            break
        for node in ast.walk(new.value):
            if isinstance(node, ast.Name) and node.id in params:
                continue
            if not isinstance(
                node,
                (
                    ast.Load,
                    ast.Constant,
                    ast.BinOp,
                    ast.BoolOp,
                    ast.Add,
                    ast.Sub,
                    ast.Mult,
                    ast.Div,
                    ast.FloorDiv,
                    ast.Mod,
                    ast.And,
                    ast.Or,
                ),
            ):
                raise TypeError("Unsupported operation in return expression")
        if ast.dump(old) == ast.dump(new):
            break
        old.value = new.value
        if ast.dump(before) != ast.dump(after):
            break
        _check_test(fix, fn.name)
        return
    raise ValueError("Expected a return expression edit or a None guard")


def validate_draft(fix: CodeFixResponse, service: str) -> None:
    if (
        not re.fullmatch(r"[a-z][a-z0-9_]*", service)
        or fix.path != f"shoplite/services/{service}.py"
        or not re.fullmatch(r"test_[a-zA-Z0-9_]+", fix.test_name or "")
        or not (fix.test_code or "").strip()
        or not fix.before
        or not fix.after
        or fix.before == fix.after
        or not (fix.draft_hash or "").strip()
        or any(not check.ok for check in fix.checks)
    ):
        raise ValueError("Incomplete or invalid draft")
    start = fix.before[0].n
    for block in (fix.before, fix.after):
        for n, line in enumerate(block, start):
            if n < 1 or line.n != n or any(c in line.text for c in "\r\n\0"):
                raise ValueError("Invalid edit range")


def _git(repo: Path, *args: str) -> str:
    # Do not inherit a caller's GIT_DIR/index, execute hooks, or sign interactively.
    return subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "commit.gpgSign=false",
            "-c",
            "core.autocrlf=false",
            *args,
        ],
        cwd=repo,
        env={
            "PATH": os.environ["PATH"],
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        text=True,
        timeout=30,
    ).stdout.strip()


def _commit(tree: Path, file: str, message: str) -> None:
    _git(tree, "add", "--", file)
    _git(
        tree,
        "-c",
        "user.name=RootTrace",
        "-c",
        "user.email=roottrace@localhost",
        "commit",
        "-m",
        message,
        "--",
        file,
    )


@contextmanager
def _worktree(repo: Path, branch: str, release: str):
    if not re.fullmatch(r"[0-9a-fA-F]{7,40}", release):
        raise ValueError("Missing release commit")
    if Path(_git(repo, "rev-parse", "--show-toplevel")).resolve() != repo.resolve():
        raise ValueError("Invalid repository")
    sha = _git(repo, "rev-parse", "--verify", f"{release}^{{commit}}")
    if not sha.startswith(release.lower()):
        raise ValueError("Invalid release commit")
    # Neither the source nor a parent of the test file may be a link or submodule.
    modes = _git(repo, "ls-tree", "-r", "--format=%(objectmode)", sha)
    if not set(modes.splitlines()) <= {"100644", "100755"}:
        raise ValueError("Unsupported checkout entry")
    with TemporaryDirectory(prefix="rt-proof-") as folder:
        tree = Path(folder) / "shop"
        # -b refuses an existing branch. Never reset, push or delete one.
        _git(repo, "worktree", "add", "-b", branch, str(tree), sha)
        try:
            yield tree
        finally:
            _git(repo, "worktree", "remove", str(tree))


def _edited_source(tree: Path, fix: CodeFixResponse) -> str:
    source = tree / fix.path
    if source.resolve() != source or not source.is_file():
        raise ValueError("Unexpected source path")
    original = source.read_text(encoding="utf-8")
    lines = original.splitlines(keepends=True)
    start = fix.before[0].n - 1
    stop = start + len(fix.before)
    if [line.rstrip("\n") for line in lines[start:stop]] != [
        line.text for line in fix.before
    ]:
        raise ValueError("Release source differs from approved draft")
    lines[start:stop] = [line.text + "\n" for line in fix.after]
    edited = "".join(lines)
    _check_edit(original, edited, fix)
    return edited


def prove(
    key: str, incident: str, repo: Path, release: str, approved: CodeFixResponse
) -> None:
    """Each write compares the complete previous snapshot under the storage lock."""
    if approved.status != "testing" or not approved.approved_by or approved.branch:
        return
    current = approved

    def save(**changes):
        nonlocal current

        def change(stored):
            if stored != current:
                raise Superseded
            return stored.model_copy(update=changes)

        current = store.update_fix(key, change)

    step = "worktree"
    try:
        if not re.fullmatch(r"INC-[0-9]+", incident):
            raise ValueError("Invalid incident")
        validate_draft(approved, Path(approved.path).stem)
        branch = f"fix/{incident}"
        save(branch=branch)
        with _worktree(repo, branch, release) as tree:
            step = "check_release"
            edited = _edited_source(tree, approved)
            node = f"{TEST_FILE}::{approved.test_name}"
            step = "add_test"
            with (tree / TEST_FILE).open("x", encoding="utf-8") as test:
                test.write(approved.test_code)
            _commit(tree, TEST_FILE, "test: reproduce reported error")

            for step in ("new_test_before", "new_test_after", "all_tests_after"):
                if step == "new_test_after":
                    (tree / approved.path).write_text(edited, encoding="utf-8")
                    _commit(tree, approved.path, "fix: apply approved change")
                result = runner.run(tree, None if step == "all_tests_after" else node)
                runs = current.runs.model_copy(update={step: result})
                if step == "new_test_before":
                    success = not result.ok and result.summary == "1 failed"
                else:
                    success = result.ok
                if not success:
                    save(
                        runs=runs,
                        status="not_proven",
                        reason=f"{step}: {result.summary}",
                    )
                    return
                save(runs=runs)
            step = "cleanup"
        save(status="proven", reason=None)
    except Superseded:
        return
    except (
        OSError,
        subprocess.SubprocessError,
        TypeError,
        ValueError,
        SyntaxError,
        RecursionError,
    ):
        # Git and Docker errors can contain host paths or arbitrary checkout text.
        try:
            save(status="not_proven", reason=f"{step}: could not complete")
        except Superseded:
            return
