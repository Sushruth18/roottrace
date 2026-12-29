"""results.json and the history as a short Markdown report."""

from __future__ import annotations

import json
from pathlib import Path

from codefix_eval import launcher
from codefix_eval.drafts import MAX_REQUESTS
from codefix_eval.history import changes
from codefix_eval.score import COLUMNS

REVIEW_FILE = Path(__file__).with_name("review.json")
OUTCOME_FILE = Path(__file__).with_name("review_outcome.json")
STEPS = {
    "new_test_before": "New test, without the fix",
    "new_test_after": "New test, with the fix",
    "all_tests_after": "All old tests, with the fix",
    "all_tests_before": "All old tests, without the fix",
}
TAIL_LINES = 12


def load_review() -> dict | None:
    """Notes from reading the drafts. No score uses them."""
    return json.loads(REVIEW_FILE.read_text()) if REVIEW_FILE.exists() else None


def load_outcome() -> dict | None:
    """Whether each of those notes turned out right, written after the tests ran."""
    return json.loads(OUTCOME_FILE.read_text()) if OUTCOME_FILE.exists() else None


def _text(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _table(head: list[str], rows: list[list[object]]) -> list[str]:
    return [
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
        *("| " + " | ".join(map(_text, row)) + " |" for row in rows),
        "",
    ]


def _count(values: list[str]) -> list[object]:
    """yes of applicable, no, not run, applies to; anything else counts as "no"."""
    applies = [v for v in values if v != "n/a"]
    yes, waiting = applies.count("yes"), applies.count("not run")
    return [
        f"{yes} of {len(applies)}", len(applies) - yes - waiting, waiting, len(applies),
    ]  # fmt: skip


def _draft(bug: dict) -> list[str]:
    """One saved draft: what became of it, and its lines. The product keeps no lines of a
    refused draft, so those come from the saved answer."""
    saved, fix = bug["saved"], bug["draft"]
    out = [f"### {bug['id']}: {bug['title']}", ""]
    if saved["answer"] is None:
        return [*out, f"No answer: {saved['error']}.", ""]
    if fix["status"] == "refused":
        out.append(f"Refused: {bug['cells']['draft']['reason']}.")
        before = [f"- {t}" for t in saved["answer"]["old_text"].split("\n")]
        after = [f"+ {t}" for t in saved["answer"]["new_text"].split("\n")]
    else:
        ran = any(
            bug["cells"][name]["value"] not in ("not run", "n/a")
            for name in ("before", "after", "old_tests")
        )
        state = "Its tests are below" if ran else "Not tested"
        out.append(f"Accepted by the fixed checks. {state}, and a person must read it.")
        before = [f"- {d['n']} | {d['text']}" for d in fix["before"]]
        after = [f"+ {d['n']} | {d['text']}" for d in fix["after"]]
    return [*out, "", "````diff", *before, *after, "````", ""]


def _flags() -> list[str]:
    """The product's docker command next to the launcher's, one row for each part."""
    product, ours = launcher.product_command(), launcher.our_command()
    rows: list[list[object]] = []

    def pairs(what: str, theirs: list[str], mine: list[str]) -> None:
        for part in dict.fromkeys([*theirs, *mine]):
            a, b = part in theirs, part in mine
            shown = f"`{part}`"
            rows.append(
                [what, shown if a else "-", shown if b else "-", "same" if a and b else "differs"]
            )  # fmt: skip

    def joined(words: tuple[str, ...]) -> list[str]:
        """A flag and its separate value as one text."""
        text = " ".join(words)
        for flag in ("--tmpfs", "-k", "-p", "-m"):
            text = text.replace(f"{flag} ", f"{flag}\0")
        return [word.replace("\0", " ") for word in text.split(" ")]

    pairs("isolation", joined(product.isolation), joined(ours.isolation))
    pairs(
        "read-only mount",
        [f"/work/{name}" for name in product.mounted],
        [f"/work/{name}" for name in ours.mounted],
    )
    pairs("image", [product.image], [ours.image])
    pairs("time limit", [" ".join(product.time_limit)], [" ".join(ours.time_limit)])
    pairs("pytest", joined(product.pytest), joined(ours.pytest))
    return _table(["Part", "`scripts/test_fix.sh`", "`launcher.py`", ""], rows)


def _tests(tested: dict[str, dict]) -> list[str]:
    out = [
        "## How the drafts were tested",
        "",
        "- The same image and isolation as the product, but a separate launcher",
        "  (`launcher.py`). The product's own runner was not used and not changed.",
        "- `tests/test_leak_audit.py` was left out of the copies.",
        "- The launcher was added after the drafts were seen.",
        "- The product's approval would refuse these v1 drafts because of the style of",
        "  their tests: each test takes a fixture. It would also refuse the form of",
        "  all five changes. So this measures the fixes, not the approval step.",
        "- Each new test was added to the test file of its bug's service. The product",
        "  puts it in a file of its own.",
        '- "All old tests" is every test but the new one, which has its own columns.',
        "- A new test that fails before the fix counts only if the output shows the bug's",
        "  own error at the bug's own line.",
        "- `--tb=short` in place of `--tb=no` is what keeps the reason of a failure. The",
        "  end of every output is in `test_runs.json`.",
        "- The product also drops what docker writes to stderr; the launcher keeps it.",
        "",
        *_flags(),
        "## What pytest said",
        "",
    ]
    for bug, tests in tested.items():
        rows = []
        for step, label in STEPS.items():
            if step in tests["broken"]:
                rows.append([label, f"not run: {tests['broken'][step]}"])
            elif run := tests["runs"].get(step):
                rows.append([label, run["summary"]])
        out += [f"### {bug}", "", *_table(["Run", "Result"], rows)]
        if tests["bug_shown_before"]:
            out += [
                "Without the fix, the new test reached the bug:",
                "", "````text", tests["bug_shown_before"], "````", "",
            ]  # fmt: skip
        else:
            out += ["Without the fix, the output does not show the bug.", ""]
        for step, label in STEPS.items():
            run = tests["runs"].get(step)
            failed = run is not None and not run["ok"]
            if step in tests["broken"] or (failed and step != "new_test_before"):
                tail = (
                    tests["outputs"].get(step, "").rstrip().splitlines()[-TAIL_LINES:]
                )
                out += [f"{label}, end of the output:", ""]
                out += ["````text", *tail, "````", ""]
    return out


def render(
    results: dict,
    events: list[dict],
    review: dict | None = None,
    tested: dict[str, dict] | None = None,
    outcome: dict | None = None,
) -> str:
    bugs = results["bugs"]
    out = [
        "# Code reader and drafted fix: six small bugs",
        "",
        f"Run {results['at']} with `{results['mode']}`.",
        f"Shop: `{results['base']}` at `{results['base_commit']}`.",
        "",
        "## Counts",
        "",
        *_table(
            ["Column", "Yes", "No", "Not run", "Applies to (bugs)"],
            [
                [label, *_count([b["cells"][name]["value"] for b in bugs])]
                for name, label in COLUMNS.items()
            ],
        ),
        "`Not run` is neither a pass nor a fail.",
        f"Runner for drafted code: {results['runner']}.",
        "",
        "## Each bug",
        "",
        *_table(
            ["Bug", "Service", *COLUMNS.values()],
            [
                [
                    f"{b['id']}: {b['title']}",
                    b["service"],
                    *(b["cells"][name]["value"] for name in COLUMNS),
                ]
                for b in bugs
            ],
        ),
        "## Compared with rollback only",
        "",
        "The same requests, sent to the commit before the release.",
        "",
        *_table(
            ["Bug", "Failures stop", "Feature lost"],
            [
                [b["id"], b["rollback"]["failures_stop"], b["rollback"]["feature_lost"]]
                for b in bugs
            ],
        ),
        "## Misses",
        "",
    ]
    misses = [
        [b["id"], COLUMNS[name], cell["value"], cell["reason"]]
        for b in bugs
        for name, cell in b["cells"].items()
        if cell["value"] in ("no", "not known")
    ]
    out += (
        _table(["Bug", "Column", "Result", "Reason"], misses)
        if misses
        else ["None in the columns that were run.", ""]
    )

    drafted = [b for b in bugs if b.get("saved")]
    if drafted:
        sent = sum(b["saved"]["requests"] or 0 for b in drafted)
        models = ", ".join(sorted({f"`{b['saved']['model']}`" for b in drafted}))
        out += [
            "## Drafts",
            "",
            f"Requests to Gemini for these drafts: {sent} (limit {MAX_REQUESTS}).",
            f"Model: {models}.",
            "One draft per bug, saved as it came and never asked for again.",
            "Asked for with prompt v1 and scored by the checks that belong to it.",
            "The product now uses prompt v2 (`code_fix_v2.md`) and two more checks: the new",
            "test and the change must have a form that approval accepts. These results do",
            "not measure v2.",
            "",
        ]
        for b in drafted:
            out += _draft(b)

    if tested:
        out += _tests(tested)

    if review:
        out += [
            "## Review of the drafts by reading",
            "",
            review["written"],
            "It is an opinion and changes no score above.",
            "",
            *(f"- {bug}: {note}" for bug, note in review["notes"].items()),
            "",
            (
                '"Accepted" means the draft passed form and safety checks, not that it '
                "is correct, so a person approves every fix."
            ),
            "",
        ]

    if review and tested and outcome:
        out += [
            "## Did the review notes turn out right?",
            "",
            outcome["written"],
            "",
            *(f"- {bug}: {note}" for bug, note in outcome["notes"].items()),
            "",
        ]

    out += ["## Not run, and does not apply", ""]
    reasons: dict[tuple[str, str], dict[str, list[str]]] = {}
    for b in bugs:
        for name, cell in b["cells"].items():
            if cell["value"] in ("not run", "n/a"):
                key = (cell["value"], cell["reason"])
                reasons.setdefault(key, {}).setdefault(COLUMNS[name], []).append(
                    b["id"]
                )
    out += _table(
        ["Result", "Columns", "Bugs", "Reason"],
        [
            [
                value,
                ", ".join(columns),
                ", ".join(dict.fromkeys(i for ids in columns.values() for i in ids)),
                reason,
            ]
            for (value, reason), columns in reasons.items()
        ],
    )

    out += ["## Changes after a result was seen", ""]
    changed = changes(events)
    if changed:
        out += [f"- {c['at']}: {', '.join(c['parts'])}" for c in changed]
    else:
        out.append("No code changed after a result was seen.")
    out += [f"- Note, {e['at']}: {e['text']}" for e in events if e["event"] == "note"]

    out += [
        "",
        "## What this does not show",
        "",
        "- These are six bugs we wrote ourselves, small and in small files. They say",
        "  nothing about how often real bugs are read or fixed correctly.",
        "- The bugs were written after reading the reader's code, and they are small and",
        "  clean, so this is not a general success rate.",
        "- The service was given to the reader. In the product the diagnosis names it,",
        "  and it can be wrong.",
        "- The error logging was added with each release. The shop does not log request",
        "  fields with an unhandled error, and without them there is no trigger to find.",
        "- Gemini sees the feature tests: they are in the test file it is sent. So a",
        "  feature that is kept is partly a test it could read.",
        "- The database is the shop tests' stand-in, and the log lines go to the reader",
        "  directly and not through Loki. They are the lines the service really wrote.",
        "- Each service sent 8 failing and 10 working requests, with no other traffic.",
        "- Drafted code is tested without `tests/test_leak_audit.py`. It tests a",
        "  script of RootTrace that is not part of the shop, so it cannot load there.",
        "- The outgoing check refuses to send code with a name such as",
        "  `injected_dependency`. None of these files has one, so this is not measured.",
        "",
    ]
    return "\n".join(out)
