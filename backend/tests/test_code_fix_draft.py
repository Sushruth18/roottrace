"""The code-fix draft: fixed checks (pure), then POST and GET with a fake Gemini."""

from __future__ import annotations

import json
import random
from types import SimpleNamespace

import pytest
from codefix_support import (
    FILE,
    TEST_FILE,
    FakeLoki,
    Repo,
    log_entry,
    traceback_text,
    write_sources,
)
from codefix_support import working_entries as working
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_code_api import rollout_row, store

from app.ai.gemini_client import APIError, GeminiClient, TransportResult
from app.ai.llm_config import GeminiSettings, ModelLimits
from app.ai.llm_db_sink import DbSink
from app.ai.llm_policy import CircuitBreaker, RateLimiter
from app.ai.prompting import load_prompt
from app.api import code as code_api
from app.codefix import apply
from app.codefix.checks import (
    APPROVAL_CHANGE,
    CheckedEdit,
    Edit,
    apply_edit,
    check_edit,
    with_test,
)
from app.codefix.draft import PROMPTS, draft_hash
from app.codefix.schemas import CodeFixResponse, FixRuns
from app.codefix.sources import load_sources
from app.codefix.store import load_fix, save_fix, update_fix
from app.db.models import LlmCall, User
from app.main import create_app

HEAD = '"""Quotes."""\n\nSTEP = 1\n\n\ndef quote(base, rate=None):\n    # note\n'
FAILING = "    return base - base * rate // 100\n"
TAIL = """

def card(base):
    return {"price": base, "base": base}


def twice(base):
    return base * 2
"""
SOURCE = HEAD + FAILING + TAIL
FAILING_CODE = FAILING.strip()
LINE = 8
TESTS = (
    "from pkg.quote import quote\n\n\n"
    "def test_a_rate_lowers_the_price():\n    assert quote(200, 10) == 180\n"
)
NEW_TEST = (
    "def test_an_empty_rate_means_full_price():\n"
    "    from pkg.quote import quote\n\n"
    "    assert quote(200, None) == 200\n"
)
GOOD = {
    "explanation": "An empty rate is treated as 0, so the full price is charged.",
    "old_text": "base * rate // 100",
    "new_text": "base * (rate or 0) // 100",
    "test_name": "test_an_empty_rate_means_full_price",
    "test_code": NEW_TEST,
}


def answer(**overrides) -> dict:
    return GOOD | overrides


def check(field="rate", source=SOURCE, tests=TESTS, approval=True, **overrides):
    body = answer(**overrides)
    body.pop("explanation")
    edit = Edit(**body)
    return check_edit(source, tests, "pkg.quote", edit, field, approval=approval)


# --- the checks --------------------------------------------------------------


def test_a_good_edit_passes_and_can_be_applied_exactly():
    got = check()
    assert got.ok and all(c.ok for c in got.checks) and len(got.checks) == 11
    assert [(d.n, d.text) for d in got.before] == [(LINE, FAILING.rstrip("\n"))]
    assert [(d.n, d.text) for d in got.after] == [
        (LINE, "    return base - base * (rate or 0) // 100")
    ]
    patched = apply_edit(SOURCE, got.before, got.after)
    assert patched == SOURCE.replace(GOOD["old_text"], GOOD["new_text"])


@pytest.mark.parametrize(
    "old,new",
    [
        (FAILING, "    rate = rate or 0\n" + FAILING),  # an insertion
        (FAILING, "    rate = rate or 0\n" + FAILING.rstrip("\n") + "  # note\n"),
        ("    return base * 2\n", "    return 2 * base"),  # the end of the file
        ('"""Quotes."""\n', '# top\n"""Quotes."""\n'),  # the start of the file
        ("STEP = 1\n\n\ndef quote", "def quote"),  # a removal
    ],
)
def test_whole_lines_rebuild_the_changed_file(old, new):
    got = check(old_text=old, new_text=new)
    assert got.before  # the place is always known
    assert apply_edit(SOURCE, got.before, got.after) == SOURCE.replace(old, new)


def test_an_edit_is_not_applied_to_another_version_of_the_file():
    got = check()
    with pytest.raises(ValueError):
        apply_edit("# new first line\n" + SOURCE, got.before, got.after)


@pytest.mark.parametrize(
    "overrides,words",
    [
        ({"old_text": "not in the file"}, "not in the failing file"),
        ({"old_text": ""}, "not in the failing file"),
        ({"old_text": "rate"}, "more than once"),
        ({"new_text": GOOD["old_text"]}, "changes nothing"),
        ({"new_text": "base * (rate"}, "not valid Python"),
        ({"old_text": "STEP = 1\n", "new_text": "import math\n"}, "adds an import"),
        ({"old_text": "STEP = 1\n", "new_text": "x = 1\n" * 21}, "22 lines"),
        # The feature goes away.
        ({"old_text": "base - base * rate // 100", "new_text": "base"}, "uses rate"),
        ({"old_text": "base, rate=None", "new_text": "base"}, "no longer takes rate"),
        ({"old_text": ', "base": base', "new_text": ""}, "no longer gives base"),
        (
            {"old_text": "def twice(base):\n    return base * 2\n", "new_text": ""},
            "removes twice",
        ),
        (
            {"old_text": "STEP = 1\n", "new_text": "def twice(x):\n    return x\n"},
            "twice a second time",
        ),
        # Files, processes and the network.
        ({"new_text": "base * len(open('x').read())"}, "open"),
        ({"new_text": "base * rate.__class__(0)"}, "__class__"),
        (
            {"test_code": NEW_TEST + "    eval('1')\n"},
            "eval",
        ),
        # The test file.
        ({"test_code": "def test_x(:\n"}, "not valid Python"),
        ({"test_code": NEW_TEST + "\n\nX = 1\n"}, "exactly one test function"),
        ({"test_name": "test_another"}, "does not match"),
        (
            {"test_code": NEW_TEST.replace("pkg.quote", "pkg.other")},
            "only from pkg.quote",
        ),
        (
            {"test_code": "import pkg.quote\n\n\n" + NEW_TEST},
            "exactly one test function",
        ),
    ],
)
def test_what_is_refused(overrides, words):
    got = check(**overrides)
    assert not got.ok and words in "; ".join(got.problems)
    assert not all(c.ok for c in got.checks)


def test_a_change_of_an_old_test_is_refused():
    got = check(
        test_name="test_a_rate_lowers_the_price",
        test_code="def test_a_rate_lowers_the_price():\n    assert True\n",
    )
    assert not got.ok and "old tests may not change" in "; ".join(got.problems)


def test_a_module_the_file_renamed_still_counts_as_network():
    source = "import httpx as h\n" + SOURCE
    got = check(source=source, new_text="base * h.get('x').status_code // 100")
    assert not got.ok and "adds h" in "; ".join(got.problems)


def test_a_line_that_holds_a_secret_is_refused():
    source = SOURCE.replace("// 100", "// 100  # password=hunter2", 1)
    got = check(source=source)
    assert not got.ok and "hidden" in "; ".join(got.problems)
    assert "hunter2" not in "; ".join(got.problems)


@pytest.mark.parametrize(
    "line",
    ["from pkg.quote import quote", "from pkg import quote", "import pkg.quote as q"],
)
def test_ways_to_import_the_failing_file_without_the_approval_rule(line):
    code = NEW_TEST.replace("from pkg.quote import quote", line)
    assert check(test_code=code, approval=False).ok


# What approval (apply.py) accepts as a test. True: accepted.
IMPORT = "    from pkg.quote import quote\n"
ASSERT = "    assert quote(200, None) == 200\n"
SHAPES = {
    "import-inside": (f"def test_x():\n{IMPORT}{ASSERT}", True),
    "expects-none": (f"def test_x():\n{IMPORT}    assert quote(0) == None\n", True),
    "file-import": (f"def test_x():\n{ASSERT}", "import"),
    "fixture": (f"def test_x(start):\n{IMPORT}{ASSERT}", "takes no arguments"),
    "default": (f"def test_x(a=1):\n{IMPORT}{ASSERT}", "takes no arguments"),
    "star": (f"def test_x(*a, **k):\n{IMPORT}{ASSERT}", "takes no arguments"),
    "keyword-only": (f"def test_x(*, a=1):\n{IMPORT}{ASSERT}", "takes no arguments"),
    "async": (f"async def test_x():\n{IMPORT}{ASSERT}", "plain function"),
    "decorator": (f"@staticmethod\ndef test_x():\n{IMPORT}{ASSERT}", "plain function"),
    "annotation": (f"def test_x() -> None:\n{IMPORT}{ASSERT}", "plain function"),
    "type-parameter": (f"def test_x[T]():\n{IMPORT}{ASSERT}", "plain function"),
    "docstring": (f'def test_x():\n    """Empty."""\n{IMPORT}{ASSERT}', "one import"),
    "two-asserts": (f"def test_x():\n{IMPORT}{ASSERT}{ASSERT}", "one import"),
    "variable": (
        f"def test_x():\n{IMPORT}    a = quote(200)\n    assert a == 200\n",
        "one import",
    ),
    "no-assert": (f"def test_x():\n{IMPORT}    quote(200, None)\n", "one import"),
    "alias": (
        "def test_x():\n    from pkg.quote import quote as q\n    assert q(2) == 2\n",
        "import only quote",
    ),
    "module-import": (
        "def test_x():\n    import pkg.quote\n    assert pkg.quote.quote(2) == 2\n",
        "import only quote",
    ),
    "two-names": (
        f"def test_x():\n    from pkg.quote import quote, twice\n{ASSERT}",
        "import only quote",
    ),
    "other-function": (
        "def test_x():\n    from pkg.quote import twice\n    assert twice(2) == 4\n",
        "import only quote",
    ),
    "keyword": (
        f"def test_x():\n{IMPORT}    assert quote(200, rate=None) == 200\n",
        "plain values",
    ),
    "negative": (
        f"def test_x():\n{IMPORT}    assert quote(-2) == -2\n",
        "plain values",
    ),
    "list": (f"def test_x():\n{IMPORT}    assert quote(2) == [2]\n", "plain values"),
    "part-of-it": (
        f'def test_x():\n{IMPORT}    assert quote(2)["a"] == 2\n',
        "plain values",
    ),
    "not-equal": (f"def test_x():\n{IMPORT}    assert quote(2) != 3\n", "plain values"),
    "chain": (
        f"def test_x():\n{IMPORT}    assert quote(2) == 2 == 2\n",
        "plain values",
    ),
    "bare": (f"def test_x():\n{IMPORT}    assert quote(2)\n", "plain values"),
    "message": (
        f"def test_x():\n{IMPORT}    assert quote(2) == 2, 'x'\n",
        "no message",
    ),
    "coding": (f"def test_x():\n{IMPORT}{ASSERT}    # coding: x\n", "coding"),
    "long": (f"def test_x():\n{IMPORT}{ASSERT}    # {'x' * 8200}\n", "8192"),
}


@pytest.mark.parametrize("code,want", SHAPES.values(), ids=SHAPES)
def test_only_a_test_that_approval_accepts_passes(code, want):
    got = check(test_name="test_x", test_code=code)
    fix = SimpleNamespace(test_code=got.test_code, test_name="test_x", path=FILE)
    try:
        apply._check_test(fix, "quote")
        approved = True
    except ValueError:
        approved = False
    assert got.ok == approved == (want is True), got.problems
    if want is not True:
        assert want in "; ".join(got.problems)


# What approval accepts as a change: the function before, after, and True (accepted) or
# words of the reason. "same" is the usual function.
SAME = '''def quote(base, rate=None):
    """A price."""
    return base - base * rate // 100
'''
HINTS = SAME.replace("rate=None", "rate: int")
PARTS = """def quote(base, rate=None):
    part = base * rate
    if part:
        return part
    return base - part
"""
LONG = """def quote(base, rate=None):
    return (
        base - base * rate // 100
    )
"""
KEYWORD = SAME.replace("base, rate", "base, *, rate")
RETURN = "    return base - base * rate // 100\n"
GUARD = "    if rate is None:\n        rate = 0\n"


def ret(value: str, source: str = SAME) -> tuple[str, str]:
    return source, source.replace(RETURN, f"    return {value}\n")


def first(new: str, source: str = SAME) -> tuple[str, str]:
    return source, source.replace(RETURN, new + RETURN)


FIXES = {
    # One return gets a new value.
    "x-or-0": (*ret("base - base * (rate or 0) // 100"), True),
    "and": (*ret("rate and base - base * rate // 100 or base"), True),
    "all-operators": (*ret("(base + rate - 1) * 2 / 3 // 4 % 5"), True),
    "text": (*ret("rate or 'none'"), True),
    "comment-too": (*ret("base - base * (rate or 0) // 100  # empty is 0"), True),
    "over-two-lines": (
        *ret("(\n        base - base * (rate or 0) // 100\n    )"),
        True,
    ),
    "last-of-two-returns": (PARTS, PARTS.replace("base - part", "base"), True),
    "conditional": (
        *ret("base - base * (0 if rate is None else rate) // 100"),
        "conditional",
    ),
    "comparison": (*ret("base * (rate == None)"), "comparison"),
    "not": (*ret("base - base * (not rate)"), "sign or a not"),
    "negative": (*ret("base * (rate or -1)"), "sign or a not"),
    "power": (*ret("base - base * (rate or 0) ** 2"), "operation"),
    "call": (*ret("base - base * int(rate or 0) // 100"), "a call"),
    "helper-call": (*ret("base - base * other(rate) // 100"), "a call"),
    "attribute": (*ret("base - base * rate.real // 100"), "attribute"),
    "index": (*ret("base - base * [rate, 0][0] // 100"), "operation"),
    "f-string": (*ret("f'{base}{rate}'"), "operation"),
    "file-constant": (*ret("base - base * (rate or STEP) // 100"), "STEP"),
    "local-variable": (
        PARTS,
        PARTS.replace("base - part", "base - (part or 0)"),
        "part",
    ),
    "keyword-only-input": (*ret("base - base * (rate or 0) // 100", KEYWORD), "rate"),
    "return-in-a-block": (
        PARTS,
        PARTS.replace("return part", "return rate or 0"),
        "two kinds",
    ),
    "inside-a-long-return": (
        LONG,
        LONG.replace("rate //", "(rate or 0) //"),
        "two kinds",
    ),
    "no-value": (SAME, SAME.replace(RETURN, "    return\n"), "two kinds"),
    "only-parentheses": (*ret("(base - base * rate // 100)"), "two kinds"),
    "only-a-comment": (*ret("base - base * rate // 100  # x"), "two kinds"),
    # One None guard.
    "guard": (*first(GUARD), True),
    "guard-on-one-line": (*first("    if rate is None: rate = 0\n"), True),
    "guard-float": (*first(GUARD.replace("= 0", "= 0.5")), True),
    "guard-no-docstring": (
        PARTS,
        PARTS.replace("    part =", GUARD + "    part =", 1),
        True,
    ),
    "guard-keyword-only": (*first(GUARD, KEYWORD), True),
    "guard-hint": (*first(GUARD, HINTS), True),
    "guard-wider-hint": (
        HINTS,
        first(GUARD, HINTS)[1].replace("rate: int", "rate: int | None"),
        True,
    ),
    "guard-other-hint": (
        HINTS,
        first(GUARD, HINTS)[1].replace("rate: int", "rate: float | None"),
        "two kinds",
    ),
    "guard-new-hint": (
        SAME,
        first(GUARD)[1].replace("rate=None", "rate: int | None = None"),
        "two kinds",
    ),
    "guard-both-hints": (
        HINTS.replace("(base,", "(base: int,"),
        first(GUARD, HINTS)[1]
        .replace("(base,", "(base: int | None,")
        .replace("rate: int", "rate: int | None"),
        "two kinds",
    ),
    "guard-negative": (*first(GUARD.replace("= 0", "= -1")), "two kinds"),
    "guard-true": (*first(GUARD.replace("= 0", "= True")), "two kinds"),
    "guard-text": (*first(GUARD.replace("= 0", "= '0'")), "two kinds"),
    "guard-equals": (*first(GUARD.replace("is None", "== None")), "two kinds"),
    "guard-not": (*first(GUARD.replace("rate is None", "not rate")), "two kinds"),
    "guard-else": (*first(GUARD + "    else:\n        rate = rate\n"), "two kinds"),
    "guard-other-name": (*first(GUARD.replace("rate = 0", "base = 0")), "two kinds"),
    "guard-not-an-input": (*first(GUARD.replace("rate", "STEP")), "two kinds"),
    "guard-twice": (*first(GUARD + GUARD.replace("rate", "base")), "two kinds"),
    "guard-later": (
        PARTS,
        PARTS.replace("    if part", GUARD + "    if part"),
        "two kinds",
    ),
    "guard-and-return": (
        SAME,
        first(GUARD)[1].replace("// 100", "// 50"),
        "two kinds",
    ),
    # Everything else.
    "assignment": (*first("    rate = rate or 0\n"), "two kinds"),
    "early-return": (
        *first("    if rate is None:\n        return base\n"),
        "two kinds",
    ),
    "try": (
        SAME,
        SAME.replace(
            RETURN,
            f"    try:\n    {RETURN}    except TypeError:\n        return base\n",
        ),
        "two kinds",
    ),
    "new-helper": (
        SAME,
        "def _or_zero(x):\n    return x or 0\n\n\n"
        + ret("base - base * _or_zero(rate) // 100")[1],
        "two kinds",
    ),
    "new-helper-below": (
        SAME,
        ret("base - base * _or_zero(rate) // 100")[1]
        + "\n\ndef _or_zero(x):\n    return x or 0\n",
        "a call",
    ),
    "changed-default": (SAME, SAME.replace("rate=None", "rate=0"), "two kinds"),
    "reordered": (*ret("base * (100 - rate) // 100"), True),
    "two-changed-lines": (
        PARTS,
        PARTS.replace("base * rate", "base * (rate or 0)").replace(
            "base - part", "base"
        ),
        "two kinds",
    ),
    "docstring-too": (
        SAME,
        ret("base - base * (rate or 0) // 100")[1].replace("A price.", "The price."),
        "two kinds",
    ),
    "async": (
        *[f"async {x}" for x in ret("base - base * (rate or 0) // 100")],
        "not inside",
    ),
    "method": (
        *[
            "class Shop:\n    " + x.replace("\n    ", "\n        ")
            for x in ret("rate or 0")
        ],
        "not inside",
    ),
    "carriage-return": (*ret("base - base * (rate or 0) // 100\r"), "line break"),
}


def approve(source: str, got: CheckedEdit, folder) -> bool:
    """What approval says: its two checks before anything is run."""
    path = "shoplite/services/quote.py"
    fix = CodeFixResponse(
        status="drafted", reason=None, explanation="e", path=path,
        before=got.before, after=got.after,
        test_name=GOOD["test_name"], test_code=got.test_code,
        checks=[], draft_hash="h", approved_by=None, branch=None, pull_request=None,
        runs=FixRuns(new_test_before=None, new_test_after=None, all_tests_after=None),
    )  # fmt: skip
    file = folder.resolve() / path
    file.parent.mkdir(parents=True)
    file.write_text(source, newline="")
    try:
        apply.validate_draft(fix, "quote")
        apply._edited_source(folder.resolve(), fix)
    except (ValueError, TypeError):
        return False
    return True


def check_fix(before: str, after: str, start: str, end: str):
    """The function `before` between other code, changed to `after`."""
    source = start + before + end
    code = NEW_TEST.replace("pkg.quote", "shoplite.services.quote")
    edit = Edit(before, after, GOOD["test_name"], code)
    module = "shoplite.services.quote"
    return source, check_edit(source, "import pytest\n", module, edit, None)


START = '"""Quotes."""\n\nSTEP = 1\n\n\ndef other(x):\n    return x\n\n\n'


@pytest.mark.parametrize("end", ["", "\n\ndef twice(x):\n    return x * 2\n"])
@pytest.mark.parametrize("before,after,want", FIXES.values(), ids=FIXES)
def test_only_a_change_that_approval_accepts_passes(tmp_path, before, after, want, end):
    source, got = check_fix(before, after, START, end)
    [mine] = [c.ok for c in got.checks if c.name == APPROVAL_CHANGE]
    assert mine == approve(source, got, tmp_path) == (want is True), got.problems
    if want is not True:
        assert want in "; ".join(got.problems)
    assert not got.ok or mine


@pytest.mark.parametrize(
    "source,old,new",
    [
        (
            SAME,
            "// 100\n",
            "// 100 + (rate or 0)",
        ),  # the file loses its last line break
        (SAME.rstrip("\n"), "* rate", "* (rate or 0)"),  # it never had one
        ("# \f\n" + SAME, "* rate", "* (rate or 0)"),  # another kind of line
    ],
    ids=["last-line-break-lost", "no-last-line-break", "form-feed"],
)
def test_both_sides_agree_on_odd_line_endings(tmp_path, source, old, new):
    code = NEW_TEST.replace("pkg.quote", "shoplite.services.quote")
    edit = Edit(old, new, GOOD["test_name"], code)
    got = check_edit(source, "import pytest\n", "shoplite.services.quote", edit, None)
    assert got.ok == approve(source, got, tmp_path), got.problems


def test_a_change_outside_a_function_is_refused_once():
    got = check(old_text="STEP = 1", new_text="STEP = 2")
    assert "; ".join(got.problems).count("not inside one function") == 1


def test_the_test_file_keeps_everything_it_had():
    assert with_test(TESTS, NEW_TEST) == TESTS + "\n\n" + NEW_TEST


def test_the_hash_covers_every_part():
    got = check()
    parts = ["a" * 40, FILE, got.before, got.after, "test_x", NEW_TEST]
    seen = {draft_hash(*parts)}
    for i, other in enumerate(["b" * 40, "x.py", got.after, got.before, "t", "c"]):
        seen.add(draft_hash(*[*parts[:i], other, *parts[i + 1 :]]))
    assert len(seen) == 7


# --- the routes --------------------------------------------------------------


class FakeGemini:
    """Stands where the real transport stands; nothing is sent."""

    def __init__(self, *script) -> None:
        self.script = list(script)
        self.requests: list = []
        self.during = lambda: None  # runs while "Gemini works"

    def send(self, request):
        self.requests.append(request)
        self.during()
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return TransportResult(json.dumps(item), "STOP", 10, 5, 1)

    def data(self) -> dict:
        return json.loads(self.requests[0].contents.partition("\n")[2])


def failing(code=FAILING_CODE, rate=None, **extras):
    return [
        log_entry(
            "ERROR",
            "quote failed",
            exception=traceback_text(line=LINE, code=code),
            rate=rate,
            item=f"A-{i}",
            **extras,
        )
        for i in range(8)
    ]


class Bench:
    def __init__(self, tmp_path, sessions, make_settings) -> None:
        self.sessions, self.root = sessions, tmp_path / "fixes"
        self.repo = Repo(tmp_path / "clone")
        before = SOURCE.replace(FAILING, "    return base\n")
        c1 = self.repo.commit({FILE: before, TEST_FILE: TESTS}, "first")
        self.commit = self.repo.commit({FILE: SOURCE}, "apply rates")
        self.inv = store(sessions, [rollout_row(5, c1, self.commit)])
        with sessions.begin() as session:
            session.add(User(username="r", role="responder", is_active=True))
        self.loki = FakeLoki(failing(), working())
        self.gemini = FakeGemini(GOOD)
        self.clients = 0
        path = write_sources(tmp_path, self.repo.path)
        app = create_app(make_settings(auto_investigate=False))
        app.dependency_overrides |= {
            code_api.get_code_sources: lambda: load_sources(path),
            code_api.get_code_telemetry: lambda: self.loki,
            code_api.get_fix_root: lambda: self.root,
            code_api.get_draft_client: lambda: self.make_client,
        }
        self.http = TestClient(app)
        self.url = f"/api/investigations/{self.inv}/code-fix"

    def make_client(self) -> GeminiClient:
        self.clients += 1
        limits = ModelLimits(rpm=100, rpd=1000, demo_reserve=0)
        return GeminiClient(
            GeminiSettings(api_key="k", model_investigate="big", model_light="small"),
            transport=self.gemini,
            sink=DbSink(self.sessions),
            limits={"big": limits, "small": limits},
            prices={},
            breaker=CircuitBreaker(),
            rate_limiter=RateLimiter(),
            sleep=lambda s: None,
            rng=random.Random(0),
        )

    def post(self, *script):
        if script:
            self.gemini.script = list(script)
        return self.http.post(self.url)

    def stored(self) -> CodeFixResponse | None:
        return load_fix(self.inv, self.root)


@pytest.fixture
def bench(tmp_path, sessions, make_settings):
    return Bench(tmp_path, sessions, make_settings)


def test_a_good_fix_is_drafted_stored_and_returned(bench):
    assert bench.http.get(bench.url).status_code == 404
    got = bench.post()
    assert got.status_code == 200
    fix = CodeFixResponse.model_validate(got.json())
    assert fix.status == "drafted" and fix.reason is None and fix.path == FILE
    assert all(c.ok for c in fix.checks)
    assert fix.approved_by is None and fix.runs.new_test_before is None
    assert fix.draft_hash == draft_hash(
        bench.commit, FILE, fix.before, fix.after, fix.test_name, fix.test_code
    )
    assert bench.http.get(bench.url).json() == got.json()
    # The clone is as it was.
    assert (bench.repo.path / FILE).read_text() == SOURCE


def test_what_is_sent_and_how_the_call_is_logged(bench):
    bench.post()
    [request] = bench.gemini.requests
    assert request.model == "big"
    data = bench.gemini.data()
    assert (data["line"], data["line_text"]) == (LINE, FAILING.rstrip("\n"))
    assert (data["trigger"]["field"], data["trigger"]["value"]) == ("rate", None)
    assert data["file_text"] == SOURCE and data["test_text"] == TESTS
    with bench.sessions() as session:
        [call] = session.scalars(select(LlmCall)).all()
    assert (call.purpose, call.status) == ("followup", "ok")


def test_the_product_sends_v2_which_is_v1_plus_two_rules(bench):
    bench.post()
    assert bench.gemini.requests[0].system_instruction == load_prompt(PROMPTS["v2"])
    v1, v2 = (load_prompt(PROMPTS[v]).splitlines() for v in ("v1", "v2"))
    gone = [line for line in v1 if line not in v2]
    new = [line for line in v2 if line not in v1]
    # Rule 9 loses the sentence that contradicts rule 11.
    allowed = " You may use fixtures and names that test_text already has."
    [nine] = gone
    assert nine.endswith(allowed)
    assert new[0] == nine.removesuffix(allowed)
    assert len(new) == 3 and new[1].startswith("11. ") and new[2].startswith("12. ")
    for words in ("no arguments", "no fixture", "no name from test_text", "assert"):
        assert words in new[1]
    for words in ("one of two forms", "return", "None", "docstring"):
        assert words in new[2]
    # General words: not the demo's case and not its answer.
    for words in ("discount", "price", "percent", "or 0"):
        assert words not in "".join(new)


def test_gemini_gets_the_redacted_answer_and_no_raw_log_line(bench):
    secret = "hunter2"
    bench.loki = FakeLoki(
        failing(rate=f"password={secret}", password=secret, extra_note="only-in-logs"),
        working(password="other", extra_note="only-in-logs"),
    )
    bench.post()
    [request] = bench.gemini.requests
    sent = request.system_instruction + request.contents
    assert secret not in sent and "only-in-logs" not in sent
    code = bench.http.get(f"/api/investigations/{bench.inv}/code").json()
    assert "REDACTED" in code["trigger"]["value"]
    assert bench.gemini.data()["trigger"] == code["trigger"]


@pytest.mark.parametrize(
    "bad,words",
    [
        (  # deletes the feature
            answer(old_text="base - base * rate // 100", new_text="base"),
            "no longer uses rate",
        ),
        (  # an edit to another file
            answer(old_text="assert quote(200, 10) == 180", new_text="pass"),
            "not in the failing file",
        ),
        (  # a changed old test
            answer(
                test_name="test_a_rate_lowers_the_price",
                test_code="def test_a_rate_lowers_the_price():\n    pass\n",
            ),
            "old tests may not change",
        ),
        (answer(old_text="rate", new_text="size"), "more than once"),
        (  # a test that only works inside the old test file
            answer(
                test_name="test_x",
                test_code="def test_x():\n    assert quote(200, None) == 200\n",
            ),
            "import",
        ),
        (  # right, but not a change that approval accepts
            answer(new_text="base * (0 if rate is None else rate) // 100"),
            "conditional",
        ),
    ],
    ids=[
        "deletes",
        "another-file",
        "changed-old-test",
        "appears-twice",
        "test-shape",
        "change-shape",
    ],
)
def test_a_draft_that_fails_a_check_is_saved_as_refused(bench, bad, words):
    got = bench.post(bad)
    assert got.status_code == 200
    fix = bench.stored()
    assert fix.model_dump(mode="json") == got.json()
    assert fix.status == "refused" and words in fix.reason
    assert fix.before is None and fix.test_code is None and fix.draft_hash is None
    assert any(not c.ok for c in fix.checks)


def test_after_a_refused_draft_post_can_be_called_again(bench):
    bad = answer(new_text="base * (0 if rate is None else rate) // 100")
    for _ in range(2):
        assert bench.post(bad).json()["status"] == "refused"
    again = bench.post(GOOD)
    assert again.status_code == 200 and again.json()["status"] == "drafted"
    assert bench.stored().status == "drafted" and bench.stored().reason is None
    assert len(bench.gemini.requests) == 3  # one each


def test_an_approval_that_lands_during_the_call_is_kept(bench):
    bench.post()
    first = bench.stored()

    def approve():
        update_fix(
            bench.inv, lambda f: f.model_copy(update={"approved_by": "ada"}), bench.root
        )

    bench.gemini.during = approve
    got = bench.post(answer(new_text="base * (rate or 1) // 100"))
    assert got.status_code == 409 and got.json()["error"]["code"] == "fix_locked"
    assert bench.stored() == first.model_copy(update={"approved_by": "ada"})


@pytest.mark.parametrize(
    "state",
    [{"approved_by": "ada"}, {"status": "testing"}, {"status": "proven"}],
    ids=["approved", "testing", "proven"],
)
def test_a_locked_fix_is_refused_before_gemini(bench, state):
    bench.post()
    locked = bench.stored().model_copy(update=state)
    save_fix(bench.inv, locked, bench.root)
    assert bench.post(GOOD).status_code == 409
    assert bench.clients == 1 and bench.stored() == locked


@pytest.mark.parametrize("status", ["drafted", "refused", "rejected", "not_proven"])
def test_these_fixes_may_be_replaced(bench, status):
    bench.post()
    by = None if status in ("drafted", "refused") else "ada"
    old = {"status": status, "reason": "r", "approved_by": by}
    save_fix(bench.inv, bench.stored().model_copy(update=old), bench.root)
    assert bench.post(GOOD).status_code == 200
    assert bench.stored().status == "drafted" and bench.stored().approved_by is None


def test_an_unconfirmed_line_is_409_and_saves_nothing(bench):
    bench.loki = FakeLoki(failing(code="something_else()"), working())
    got = bench.post()
    assert got.status_code == 409 and got.json()["error"]["code"] == "cannot_draft"
    assert "does not match" in got.json()["error"]["message"]
    assert bench.clients == 0 and bench.stored() is None


def test_no_location_is_409(bench):
    bench.loki = FakeLoki([], [])
    assert bench.post().status_code == 409
    assert bench.clients == 0 and bench.stored() is None


def test_a_null_trigger_still_drafts_and_gemini_is_told(bench):
    bench.loki = FakeLoki(failing(), [])  # nothing to compare with: partial
    code = bench.http.get(f"/api/investigations/{bench.inv}/code").json()
    assert code["status"] == "partial" and code["trigger"] is None
    assert bench.post().json()["status"] == "drafted"
    assert bench.gemini.data()["trigger"] is None
    assert "If trigger itself is null" in bench.gemini.requests[0].system_instruction


def test_gemini_down_is_503_after_two_attempts_and_keeps_the_old_draft(bench):
    bench.post()
    first = bench.stored()
    down = [APIError(503, {"error": {"code": 503, "message": "x"}}) for _ in range(3)]
    got = bench.post(*down)
    assert got.status_code == 503
    assert got.json()["error"]["code"] == "gemini_unavailable"
    assert len(bench.gemini.requests) == 1 + 2
    assert bench.stored() == first


def test_post_needs_a_responder(bench):
    with bench.sessions.begin() as session:
        session.scalars(select(User)).one().role = "viewer"
    assert bench.post().status_code in (403, 503)
    assert bench.clients == 0 and bench.stored() is None


@pytest.mark.parametrize("bad", ["nope", "00000000-0000-4000-8000-000000000000"])
def test_unknown_investigations_are_404(bench, bad):
    url = f"/api/investigations/{bad}/code-fix"
    assert bench.http.get(url).status_code == 404
    assert bench.http.post(url).status_code == 404
