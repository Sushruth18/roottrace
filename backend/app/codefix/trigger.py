"""What the failing log lines have in common that the working lines do not.

Inputs are the extra fields of parsed log lines (the log parser's `extras`).
A field counts on a side only for the lines that carry it: a missing field is not null.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from functools import lru_cache
from typing import Any

from app.ai.redaction import redact
from app.codefix.schemas import CodeTrigger

MIN_LINES = 5
MAX_EXAMPLES = 50

# Never the trigger and never an example: log metadata, ids of one request, times, pods.
_IGNORED = frozenset(
    {
        "level", "message", "logger", "exception", "stack", "service", "version",
        "ts", "time", "timestamp", "pod", "host", "hostname", "thread", "process",
        "pathname", "filename", "lineno", "funcname", "module", "file", "line",
        "source", "func", "function", "caller", "name",
        "id", "request_id", "req_id", "correlation_id", "trace_id", "span_id", "uuid",
    }
)  # fmt: skip
_TIME_SUFFIXES = ("_at", "_ts", "_time", "_timestamp")


# Names the shared redaction rules miss. Whole names, without case, "_" or "-".
_MORE_SECRET_NAMES = frozenset(
    {
        "secretkey", "passwordhash", "pass", "passwd", "credential", "credentials",
        "cookie", "session", "sessionid",
    }
)  # fmt: skip


@lru_cache(maxsize=1024)
def is_secret_name(field: str) -> bool:
    """Whether the redaction rules would hide any value written after this name, or
    it is on the short list of names they miss.

    The answer carries a field's name and value apart, where those rules cannot see
    that they belong together, so such a field is dropped before the comparison."""
    if field.lower().replace("_", "").replace("-", "") in _MORE_SECRET_NAMES:
        return True
    counts = redact(f"{field}: Basic placeholder").counts_by_type
    return "kv_secret" in counts or "basic_auth" in counts


def is_ignored(field: str) -> bool:
    name = field.lower()
    return name in _IGNORED or name.endswith(_TIME_SUFFIXES) or is_secret_name(field)


def _key(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def _shown(value: Any) -> str:
    return "empty" if value is None else str(value)


def _names(field: str, code: str) -> bool:
    return bool(
        re.search(rf"(?<![A-Za-z0-9_]){re.escape(field)}(?![A-Za-z0-9_])", code)
    )


def find_trigger(
    failing: Sequence[Mapping[str, Any]],
    working: Sequence[Mapping[str, Any]],
    code_line: str,
) -> tuple[CodeTrigger | None, str | None]:
    """(trigger, None), or (None, why there is none). Never guesses."""
    if len(failing) < MIN_LINES:
        return (
            None,
            f"only {len(failing)} failing log lines; at least {MIN_LINES} are needed to compare",
        )
    fields = sorted({f for line in failing for f in line if not is_ignored(f)})
    short_of_working = False
    qualified: list[str] = []
    for field in fields:
        if any(field not in line for line in failing):
            continue  # every failing line must carry it
        values = {_key(line[field]) for line in failing}
        if len(values) != 1:
            continue
        seen = [_key(line[field]) for line in working if field in line]
        if len(seen) < MIN_LINES:
            short_of_working = True
            continue
        if next(iter(values)) in seen:
            continue
        qualified.append(field)

    if not qualified:
        why = "no field has the same value on every failing line and on no working line"
        if short_of_working:
            why += f"; for some fields fewer than {MIN_LINES} working lines carry them"
        return None, why
    if len(qualified) > 1:
        named = [f for f in qualified if _names(f, code_line)]
        if len(named) != 1:
            return None, (
                f"several fields qualify ({', '.join(qualified)}) and the failing line "
                f"names {'none' if not named else 'more than one'} of them"
            )
        qualified = named
    field = qualified[0]

    value = failing[0][field]
    carrying = [line[field] for line in working if field in line]
    example_field, examples = _examples(failing, working)
    return (
        CodeTrigger(
            field=field,
            value=value,
            shown_as=_shown(value),
            failing_with_value=len(failing),
            failing_total=len(failing),
            working_with_value=0,
            working_total=len(carrying),
            example_field=example_field,
            examples=examples[:MAX_EXAMPLES],
            examples_total=len(examples),
        ),
        None,
    )


def _examples(
    failing: Sequence[Mapping[str, Any]], working: Sequence[Mapping[str, Any]]
) -> tuple[str, list[str]]:
    """The field with the most distinct values seen only on failing lines, and them."""
    best_field, best = "", []
    for field in sorted({f for line in failing for f in line if not is_ignored(f)}):
        in_working = {_key(line[field]) for line in working if field in line}
        only: dict[str, str] = {}
        for line in failing:
            if field in line and _key(line[field]) not in in_working:
                only.setdefault(_key(line[field]), _shown(line[field]))
        if len(only) > len(best):
            best_field, best = field, sorted(only.values())
    return best_field, best
