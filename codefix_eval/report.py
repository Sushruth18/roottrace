"""results.json and the history as a short Markdown report."""

from __future__ import annotations

import json
from pathlib import Path

from codefix_eval.drafts import MAX_REQUESTS
from codefix_eval.history import changes
from codefix_eval.score import COLUMNS

REVIEW_FILE = Path(__file__).with_name("review.json")


def load_review() -> dict | None:
    """Notes from reading the drafts. No score uses them."""
    return json.loads(REVIEW_FILE.read_text()) if REVIEW_FILE.exists() else None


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
        out.append(
            "Accepted by the fixed checks. Not tested, and a person must read it."
        )
        before = [f"- {d['n']} | {d['text']}" for d in fix["before"]]
        after = [f"+ {d['n']} | {d['text']}" for d in fix["after"]]
    return [*out, "", "````diff", *before, *after, "````", ""]


def render(results: dict, events: list[dict], review: dict | None = None) -> str:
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
        "- Drafted code is to be tested without `tests/test_leak_audit.py`. It tests a",
        "  script of RootTrace that is not part of the shop, so it cannot load there.",
        "- The outgoing check refuses to send code with a name such as",
        "  `injected_dependency`. None of these files has one, so this is not measured.",
        "",
    ]
    return "\n".join(out)
