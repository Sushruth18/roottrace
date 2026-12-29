"""Fixed rules a drafted code change must pass before a person sees it as a draft.

Pure: text in, results out. Nothing here runs the code; it is only parsed. The rule on
file, process and network calls reads names, so it is a guard and not a sandbox: a
person still reads the draft.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from app.ai.redaction import TAG_RE, redact
from app.codefix.schemas import DiffLine, FixCheck

MAX_CHANGED_LINES = 20
MAX_TEST_CHARS = 8192  # apply.py refuses a longer test
APPROVAL_CHANGE = "The change has a form that approval accepts"
APPROVAL_TEST = "The new test runs alone and makes one plain check"
_TEST_NAME = re.compile(r"test_[A-Za-z0-9_]{1,120}")
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_DEFS = (*_FUNCTIONS, ast.ClassDef)

# Modules and names that reach files, processes or the network, or that hide a call.
_REACH = frozenset(
    {
        "os", "sys", "io", "subprocess", "socket", "ssl", "shutil", "pathlib", "Path",
        "tempfile", "glob", "requests", "httpx", "httpx2", "aiohttp", "urllib",
        "urllib3", "ftplib", "smtplib", "telnetlib", "paramiko", "ctypes",
        "multiprocessing", "importlib", "builtins", "runpy", "pickle", "pty",
        "open", "exec", "eval", "compile", "__import__", "__builtins__", "breakpoint",
        "input", "globals",
        "system", "popen", "Popen", "urlopen", "urlretrieve", "create_connection",
        "open_connection", "create_subprocess_exec", "create_subprocess_shell",
        "run_in_executor", "read_text", "read_bytes", "write_text", "write_bytes",
        "unlink", "rmtree",
    }
)  # fmt: skip


@dataclass(frozen=True)
class Edit:
    """What the model proposed."""

    old_text: str
    new_text: str
    test_name: str
    test_code: str


@dataclass
class CheckedEdit:
    checks: list[FixCheck] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    before: list[DiffLine] = field(default_factory=list)
    after: list[DiffLine] = field(default_factory=list)
    test_code: str = ""

    @property
    def ok(self) -> bool:
        return not self.problems

    def add(self, name: str, problem: str | None) -> bool:
        self.checks.append(FixCheck(name=name, ok=problem is None))
        if problem is not None:
            self.problems.append(problem)
        return problem is None


def apply_edit(original: str, before: list[DiffLine], after: list[DiffLine]) -> str:
    """The file with `before` replaced by `after`. Raises ValueError when the file does
    not hold `before` at those line numbers. Lines are split at "\\n" and nowhere else."""
    lines = original.split("\n")
    start = before[0].n - 1 if before else -1
    if start < 0 or [d.text for d in before] != lines[start : start + len(before)]:
        raise ValueError("the file does not hold the lines this change replaces")
    lines[start : start + len(before)] = [d.text for d in after]
    return "\n".join(lines)


def with_test(test_text: str, test_code: str) -> str:
    """The test file with the new test at its end; everything before stays as it was."""
    return test_text.rstrip("\n") + "\n\n\n" + test_code.strip("\n") + "\n"


def module_name(runtime_path: str) -> str:
    """How Python imports a file: pkg/part.py -> pkg.part."""
    return runtime_path.removesuffix(".py").removesuffix("/__init__").replace("/", ".")


def check_edit(
    original: str,
    test_text: str,
    module: str,
    edit: Edit,
    trigger_field: str | None,
    *,
    approval: bool = True,
) -> CheckedEdit:
    """Run every rule that can be run. `original` and `test_text` must be Python.
    `approval`: also refuse a change or a test that approval (apply.py) would refuse.
    False only for drafts asked for with prompt v1, before these rules."""
    out = CheckedEdit(test_code=edit.test_code.strip("\n") + "\n")
    old_tree, tests_tree = ast.parse(original), ast.parse(test_text)

    where = _once(original, edit.old_text)
    new_tree = None
    if out.add("Only the failing file changes", _edit_problem(where, edit)):
        end = where[0] + len(edit.old_text)
        patched = original[: where[0]] + edit.new_text + original[end:]
        out.before, out.after = _line_diff(original, patched)
        changed = _changed_lines(original, patched)
        out.add(
            f"At most {MAX_CHANGED_LINES} lines change",
            f"the change touches {changed} lines; the limit is {MAX_CHANGED_LINES}"
            if changed > MAX_CHANGED_LINES
            else None,
        )
        new_tree = _parse(patched)
        out.add(
            "The changed file is valid Python",
            None if new_tree else "the changed file is not valid Python",
        )
    if new_tree is not None:
        added = _imports(new_tree) - _imports(old_tree)
        out.add(
            "No new imports in the failing file",
            "the change adds an import" if added else None,
        )
        out.add(
            "No function, input or returned field is removed",
            _removed(old_tree, new_tree, trigger_field),
        )
        if approval:
            problem = _approval_change_problem(original, out.before, out.after)
            out.add(APPROVAL_CHANGE, problem)

    test_tree = _parse(out.test_code)
    test_problem = _test_problem(test_tree, tests_tree, test_text, edit, out.test_code)
    if out.add("The test file only gains one new test", test_problem):
        imports_ok = out.add(
            "The new test imports only from the failing file",
            _test_import_problem(test_tree, module),
        )
        if approval and imports_ok:
            problem = _approval_test_problem(
                test_tree, out.test_code, module, old_tree, out.before
            )
            out.add(APPROVAL_TEST, problem)

    reach = _reach(new_tree) - _reach(old_tree) if new_tree else Counter()
    if test_tree is not None:
        # What the file already imports under another name counts too.
        aliases = _reaching_aliases(old_tree) | _reaching_aliases(tests_tree)
        reach += _reach(test_tree, aliases)
    out.add(
        "No file, process or network calls are added",
        f"the draft adds {', '.join(sorted(reach))}" if reach else None,
    )

    texts = ["\n".join(d.text for d in lines) for lines in (out.before, out.after)]
    hidden = any(
        TAG_RE.search(text) or redact(text).text != text
        for text in (*texts, edit.new_text, out.test_code)
    )
    out.add(
        "No hidden values in the draft",
        "the draft touches or holds a value that must stay hidden" if hidden else None,
    )
    return out


# -- the edit -----------------------------------------------------------------


def _once(text: str, part: str) -> list[int]:
    """Where `part` starts in `text`: at most two places, overlapping ones included."""
    if not part.strip():
        return []
    first = text.find(part)
    if first < 0:
        return []
    second = text.find(part, first + 1)
    return [first] if second < 0 else [first, second]


def _edit_problem(where: list[int], edit: Edit) -> str | None:
    if not where:
        return "the text to replace is not in the failing file"
    if len(where) > 1:
        return "the text to replace appears more than once in the failing file"
    if edit.old_text == edit.new_text:
        return "the draft changes nothing"
    return None


def _line_diff(old: str, new: str) -> tuple[list[DiffLine], list[DiffLine]]:
    """The one block of whole lines that differs. `before` is never empty, so that the
    place is always known: a pure insertion keeps one line next to it."""
    a, b = old.split("\n"), new.split("\n")
    head = 0
    while head < min(len(a), len(b)) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < min(len(a), len(b)) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    if head + tail == len(a):
        head, tail = (head - 1, tail) if head else (head, tail - 1)
    return (
        [DiffLine(n=i + 1, text=a[i]) for i in range(head, len(a) - tail)],
        [DiffLine(n=i + 1, text=b[i]) for i in range(head, len(b) - tail)],
    )


def _changed_lines(old: str, new: str) -> int:
    """Removed plus added lines."""
    matcher = SequenceMatcher(None, old.split("\n"), new.split("\n"), autojunk=False)
    return sum(
        (i2 - i1) + (j2 - j1)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    )


# -- reading Python -----------------------------------------------------------


def parses(text: str) -> bool:
    return _parse(text) is not None


def _parse(text: str) -> ast.Module | None:
    """The tree, or None. Compiling (never running) also finds what parsing misses,
    such as a return outside a function."""
    try:
        compile(text, "<draft>", "exec", dont_inherit=True)
        return ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _imports(tree: ast.AST) -> Counter[tuple[object, ...]]:
    found: Counter[tuple[object, ...]] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update((None, 0, a.name, a.asname) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.update(
                (node.module, node.level, a.name, a.asname) for a in node.names
            )
    return found


def _definitions(tree: ast.AST, prefix: str = "") -> Iterator[tuple[str, ast.AST]]:
    """Every function and class with its full name, at any depth."""
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, _DEFS):
            name = f"{prefix}{node.name}"
            yield name, node
            yield from _definitions(node, f"{name}.")
        else:
            yield from _definitions(node, prefix)


def _parameters(node: ast.AST) -> set[str]:
    a = node.args
    every = [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]
    return {arg.arg for arg in every if arg is not None}


def _read_names(node: ast.AST) -> set[str]:
    return {
        n.id
        for n in ast.walk(node)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    }


def _fields(node: ast.AST) -> set[str]:
    """Names of fields a function or class gives out: dictionary keys, `x["key"] = ...`,
    keywords inside a return, and the annotated fields of a class."""
    names: set[str] = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Dict):
            keys = n.keys
        elif isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store):
            keys = [n.slice]
        elif isinstance(n, ast.Return):
            keys = []
            names |= {
                k.arg for k in ast.walk(n) if isinstance(k, ast.keyword) and k.arg
            }
        else:
            continue
        names |= {k.value for k in keys if isinstance(k, ast.Constant)}
    if isinstance(node, ast.ClassDef):
        names |= {
            n.target.id
            for n in node.body
            if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)
        }
    return names


def _words(tree: ast.AST) -> set[str]:
    """Names, attributes and strings the code reads."""
    words = _read_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            words.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            words.add(node.value)
    return words


def _removed(old: ast.Module, new: ast.Module, trigger_field: str | None) -> str | None:
    before, after = list(_definitions(old)), list(_definitions(new))
    counts_before = Counter(name for name, _ in before)
    counts_after = Counter(name for name, _ in after)
    if gone := sorted((counts_before - counts_after).keys()):
        return f"the change removes {', '.join(gone)}"
    if twice := sorted(n for n in counts_before if counts_after[n] > counts_before[n]):
        return f"the change defines {', '.join(twice)} a second time"
    # The counts agree, so the nth definition of a name is the same one on both sides.
    left: dict[str, list[ast.AST]] = {}
    for name, node in after:
        left.setdefault(name, []).append(node)
    for name, node in before:
        now = left[name].pop(0)
        if fields := sorted(map(str, _fields(node) - _fields(now))):
            return f"{name} no longer gives {', '.join(fields)}"
        if not (isinstance(node, _FUNCTIONS) and isinstance(now, _FUNCTIONS)):
            continue
        if inputs := sorted(_parameters(node) - _parameters(now)):
            return f"{name} no longer takes {', '.join(inputs)}"
        if unused := sorted((_parameters(node) & _read_names(node)) - _read_names(now)):
            return f"{name} no longer uses {', '.join(unused)}"
    if trigger_field and trigger_field in _words(old) - _words(new):
        return f"the changed file no longer uses {trigger_field}"
    return None


# -- what approval accepts as a change -----------------------------------------
#
# The same rules as `_check_edit` in apply.py, with a reason a person can act on; a test
# puts many changes through both and compares.

_TWO_KINDS = (
    "approval accepts only two kinds of change: a new value for one return that stands "
    "directly in the function, or one new first statement that gives an input a number "
    "when it is None"
)
_IN_A_RETURN = (
    ast.Load, ast.Constant, ast.BinOp, ast.BoolOp, ast.Add, ast.Sub, ast.Mult, ast.Div,
    ast.FloorDiv, ast.Mod, ast.And, ast.Or,
)  # fmt: skip
_SAID_AS = {
    ast.IfExp: "a conditional expression",
    ast.Compare: "a comparison",
    ast.Call: "a call",
    ast.UnaryOp: "a sign or a not",
    ast.Attribute: "an attribute",
}


def _changed_function(tree: ast.Module, before: list[DiffLine]) -> int | None:
    """The place in the file's body of the plain function the change starts in."""
    for i, node in enumerate(tree.body):
        if not before or not isinstance(node, ast.FunctionDef):
            continue
        if node.lineno <= before[0].n <= node.end_lineno:
            return i
    return None


def _approval_change_problem(
    original: str, before: list[DiffLine], after: list[DiffLine]
) -> str | None:
    if any(c in line.text for line in (*before, *after) for c in "\r\0"):
        return "the change holds a line break or character that approval refuses"
    # Approval splits the file in its own way and then writes whole lines.
    text = original.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.splitlines(keepends=True)
    start = before[0].n - 1
    stop = start + len(before)
    if [x.rstrip("\n") for x in lines[start:stop]] != [d.text for d in before]:
        return "the change touches the end of the file or an unusual line break"
    lines[start:stop] = [d.text + "\n" for d in after]
    old, new = ast.parse(text), _parse("".join(lines))
    index = _changed_function(old, before)
    if index is None:
        return "the change is not inside one function that a test can call"
    if new is None:
        return "the changed file is not valid Python"
    if _is_none_guard(old, new, index):
        return None
    return _return_problem(old, new, index, before[0].n)


def _return_problem(
    old: ast.Module, new: ast.Module, index: int, line: int
) -> str | None:
    """None when the whole difference is the value of the return that starts at `line`,
    made of the function's inputs, plain values and simple arithmetic."""
    function = old.body[index]
    was = next(
        (s for s in function.body if isinstance(s, ast.Return) and s.lineno == line),
        None,
    )
    now = next(
        (s for s in ast.walk(new) if isinstance(s, ast.Return) and s.lineno == line),
        None,
    )
    if was is None or now is None or now.value is None:
        return _TWO_KINDS
    inputs = {a.arg for a in function.args.args}
    for node in ast.walk(now.value):
        if isinstance(node, ast.Name):
            if node.id not in inputs:
                return (
                    f"the new return value uses {node.id}, which approval does not "
                    f"accept: only the inputs of {function.name}, plain values, "
                    "+ - * / // %, and, or"
                )
        elif not isinstance(node, _IN_A_RETURN):
            what = _SAID_AS.get(type(node), "another operation")
            return (
                f"the new return value holds {what}, which approval does not accept: "
                "only the function's inputs, plain values, + - * / // %, and, or"
            )
    if ast.dump(was) == ast.dump(now):
        return _TWO_KINDS
    was.value = now.value
    return None if ast.dump(old) == ast.dump(new) else _TWO_KINDS


def _is_none_guard(old: ast.Module, new: ast.Module, index: int) -> bool:
    """Whether the whole difference is `if x is None: x = <number>` as the first
    statement after the docstring, for an input x whose hint may also go from T to
    T | None."""
    if len(new.body) != len(old.body):
        return False
    was, now = old.body[index], new.body[index]
    if not isinstance(now, ast.FunctionDef) or len(now.body) != len(was.body) + 1:
        return False
    guard = now.body[0 if ast.get_docstring(was) is None else 1]
    match guard:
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
            pass
        case _:
            return False
    inputs = [
        {a.arg: a for a in (*f.args.posonlyargs, *f.args.args, *f.args.kwonlyargs)}
        for f in (was, now)
    ]
    if name not in inputs[0] or name not in inputs[1]:
        return False
    # Compare the rest of the file without the guard, on a copy: `new` is used again.
    rest = deepcopy(new)
    changed = rest.body[index]
    del changed.body[now.body.index(guard)]
    hint, wide = inputs[0][name].annotation, inputs[1][name].annotation
    match wide:
        case ast.BinOp(left=left, op=ast.BitOr(), right=ast.Constant(value=None)) if (
            hint is not None and ast.dump(left) == ast.dump(hint)
        ):
            for a in ast.walk(changed.args):
                if isinstance(a, ast.arg) and a.arg == name:
                    a.annotation = hint
    return ast.dump(rest) == ast.dump(old)


# -- the new test -------------------------------------------------------------


def _test_problem(
    tree: ast.Module | None,
    tests: ast.Module,
    test_text: str,
    edit: Edit,
    test_code: str,
) -> str | None:
    if tree is None:
        return "the new test is not valid Python"
    if len(tree.body) != 1 or not isinstance(tree.body[0], _FUNCTIONS):
        return "the draft must add exactly one test function and nothing else"
    if tree.body[0].name != edit.test_name or not _TEST_NAME.fullmatch(edit.test_name):
        return "the name of the new test does not match its code"
    taken = {name.rpartition(".")[2] for name, _ in _definitions(tests)}
    if edit.test_name in taken:
        return f"the test {edit.test_name} already exists; old tests may not change"
    joined = _parse(with_test(test_text, test_code))
    same = joined is not None and [ast.dump(n) for n in joined.body[:-1]] == [
        ast.dump(n) for n in tests.body
    ]
    return None if same else "the test file would not be valid with the new test"


def _test_import_problem(tree: ast.Module, module: str) -> str | None:
    problem = f"the new test may import only from {module}, inside the test"
    parent, _, leaf = module.rpartition(".")
    function = tree.body[0]
    outside = [*function.decorator_list, function.args]
    if any(_imports(node) for node in outside):  # cannot hold one today; stay strict
        return problem
    for source, level, name, _ in _imports(tree):
        allowed = level == 0 and (
            (source is None and name == module)
            or (source == module and name != "*")
            or (bool(parent) and source == parent and name == leaf)
        )
        if not allowed:
            return problem
    return None


def _approval_test_problem(
    tree: ast.Module,
    test_code: str,
    module: str,
    original: ast.Module,
    before: list[DiffLine],
) -> str | None:
    """Why approval would refuse this test. The same rules as `_check_test` in apply.py,
    with a reason a person can act on; a test compares the two."""
    if len(test_code) > MAX_TEST_CHARS:
        return f"the new test is longer than {MAX_TEST_CHARS} characters"
    if re.search(r"coding[:=]", test_code):
        return 'the new test may not hold "coding:" or "coding="'
    test = tree.body[0]
    a = test.args
    if a.posonlyargs or a.args or a.kwonlyargs or a.vararg or a.kwarg:
        return "the new test must be one that takes no arguments, so no fixture either"
    if (
        not isinstance(test, ast.FunctionDef)
        or test.decorator_list
        or test.returns
        or test.type_params
    ):
        return (
            "the new test must be a plain function: not async, and with no decorator, "
            "return annotation or type parameter"
        )
    if len(test.body) != 2 or not isinstance(test.body[1], ast.Assert):
        return (
            "the new test must hold one import of what it uses and then one assert, "
            "and nothing else"
        )
    imported, check = test.body
    changed = _changed_function(original, before)
    if changed is None:
        return None  # the change itself is refused
    function = original.body[changed].name
    if (
        not isinstance(imported, ast.ImportFrom)
        or imported.level
        or imported.module != module
        or [(n.name, n.asname) for n in imported.names] != [(function, None)]
    ):
        return (
            f"the new test must import only {function}, the changed function, "
            f"as `from {module} import {function}`"
        )
    if check.msg:
        return "the assert of the new test must have no message"
    match check.test:
        case ast.Compare(
            left=ast.Call(func=ast.Name(id=name), args=args, keywords=[]),
            ops=[ast.Eq()],
            comparators=[ast.Constant()],
        ) if name == function and all(isinstance(x, ast.Constant) for x in args):
            return None
    return (
        f"the new test must call {function} directly with plain values, by position, "
        "and compare the result with == to one plain value"
    )


# -- reach --------------------------------------------------------------------


def _reaching_aliases(tree: ast.AST) -> frozenset[str]:
    """Names a file gave to something it imported from a reaching module."""
    names = set()
    for source, _, name, alias in _imports(tree):
        root = str(source or name).split(".")[0]
        if root in _REACH:
            names.add(str(alias or name).split(".")[0])
    return frozenset(names)


def _reach(tree: ast.AST, aliases: frozenset[str] = frozenset()) -> Counter[str]:
    """Uses of names that reach files, processes or the network, and of dunder
    attributes, which can reach them without naming them."""
    wanted = _REACH | aliases | _reaching_aliases(tree)
    found: Counter[str] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in wanted:
            found[node.id] += 1
        elif isinstance(node, ast.Attribute):
            dunder = node.attr.startswith("__") and node.attr.endswith("__")
            if dunder or node.attr in wanted:
                found[node.attr] += 1
        elif isinstance(node, ast.Import | ast.ImportFrom):
            for alias in node.names:
                if alias.name.split(".")[0] in wanted:
                    found[alias.name] += 1
    return found
