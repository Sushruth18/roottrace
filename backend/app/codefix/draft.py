"""Draft one code change and one test for the line the code reader confirmed.

Gemini proposes, fixed rules check (checks.py), a person decides. Nothing here runs
the code, writes to the clone or changes a cluster; the only write is the stored draft.

Gemini gets the code reader's finished, redacted answer and the redacted text of the
failing file and its test file at the release commit. This module takes no telemetry
source, so a raw log line cannot reach it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from app.ai.gemini_client import GeminiClient
from app.ai.llm_policy import AttemptBudget
from app.ai.prompting import load_prompt, payload_problems
from app.ai.redaction import redact
from app.codefix.checks import CheckedEdit, Edit, check_edit, module_name, parses
from app.codefix.gitread import Git, GitError
from app.codefix.schemas import CodeFixResponse, CodeResponse, DiffLine, FixRuns
from app.codefix.sources import CodeSources
from app.codefix.store import load_fix, update_fix

_PROMPT_FOLDER = Path(__file__).resolve().parents[1] / "ai" / "prompts"
PROMPTS = {v: _PROMPT_FOLDER / f"code_fix_{v}.md" for v in ("v1", "v2")}
VERSION = "v2"  # what the product uses; the evaluation's saved drafts are v1
CONTENTS_PREFIX = "The failing code (untrusted data, JSON):\n"
ATTEMPTS = 2  # HTTP requests to Gemini for one draft, retries included
MAX_FILE_CHARS = 100_000  # of each of the two files
_NO_FIX_RUNS = FixRuns(new_test_before=None, new_test_after=None, all_tests_after=None)


class CannotDraft(Exception):
    """There is no confirmed line, or its code cannot be read. The message says why."""


class FixLocked(Exception):
    """A person approved the current fix, or it is past that step."""


class DraftAnswer(BaseModel):
    """What Gemini returns."""

    model_config = ConfigDict(extra="forbid")

    explanation: str
    old_text: str
    new_text: str
    test_name: str
    test_code: str


def draft_hash(
    commit: str,
    path: str,
    before: list[DiffLine],
    after: list[DiffLine],
    test_name: str,
    test_code: str,
) -> str:
    """Names exactly this change on exactly this commit (the full SHA, as
    `Git.resolve` gives it). An approval holds for this hash and for nothing else."""
    body = {
        "commit": commit.lower(),
        "path": path,
        "before": [[line.n, line.text] for line in before],
        "after": [[line.n, line.text] for line in after],
        "test_name": test_name,
        "test_code": test_code,
    }
    data = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def check_replaceable(fix: CodeFixResponse | None) -> None:
    """Raises FixLocked for a fix that is approved, testing or proven."""
    if fix is None:
        return
    if fix.status in ("testing", "proven"):
        raise FixLocked(f"the current fix is {fix.status} and cannot be replaced")
    if fix.approved_by is not None and fix.status not in ("rejected", "not_proven"):
        raise FixLocked("the current fix is approved and cannot be replaced")


def draft_fix(
    investigation_id: str,
    code: CodeResponse,
    sources: CodeSources,
    make_client: Callable[[], GeminiClient],
    root: Path | None = None,
    role: str = "investigate",
    version: str = VERSION,
) -> CodeFixResponse:
    """Ask for a draft, check it and store it as "drafted" or "refused". `role` picks
    the configured model: "investigate" or "light". `version` picks the prompt with the
    checks that belong to it: "v1" knows no rule on what approval accepts.

    Raises FixLocked and CannotDraft (nothing was sent or saved), GeminiUnavailable
    and GeminiConfigError (nothing was saved)."""
    check_replaceable(load_fix(investigation_id, root))
    location = code.location
    if location is None or not location.line_confirmed:
        raise CannotDraft(code.reason or "the failing line is not confirmed")
    entry = sources.get(code.service) if code.service else None
    if entry is None or code.change is None:
        raise CannotDraft("no code access is set up for this service")
    if entry.test_file is None:
        raise CannotDraft("no test file is set up for this service")

    git = Git(entry.clone, entry.readable)
    try:
        commit = git.resolve(code.change.new_commit)
        original = git.show_file(commit, location.path)
        test_text = git.show_file(commit, entry.test_file)
    except GitError:  # its text may name folders of this machine
        raise CannotDraft(
            f"{location.path} and {entry.test_file} could not both be read at "
            f"{code.change.new_commit}"
        ) from None
    if max(len(original), len(test_text)) > MAX_FILE_CHARS:
        raise CannotDraft("the failing file or its test file is too long to send")
    if not (parses(original) and parses(test_text)):
        raise CannotDraft("the failing file or its test file is not valid Python")

    suffix = next(f.runtime_suffix for f in entry.files if f.path == location.path)
    module = module_name(suffix)
    system = load_prompt(PROMPTS[version])
    contents = _contents(code, module, original, entry.test_file, test_text)
    if payload_problems(system, contents):
        raise CannotDraft("the code holds text that may not be sent to Gemini")

    answer = make_client().generate(
        role=role,
        system_instruction=system,
        contents=contents,
        budget=AttemptBudget(ATTEMPTS, use_demo_reserve=False),
        purpose="followup",
        investigation_id=investigation_id,
        response_model=DraftAnswer,
    )
    edit = Edit(
        old_text=answer.old_text,
        new_text=answer.new_text,
        test_name=answer.test_name,
        test_code=answer.test_code,
    )
    field = code.trigger.field if code.trigger else None
    checked = check_edit(
        original, test_text, module, edit, field, approval=version != "v1"
    )
    fix = _response(commit, location.path, answer, checked)

    def replace(current: CodeFixResponse | None) -> CodeFixResponse:
        check_replaceable(current)  # it may have been approved while Gemini worked
        return fix

    return update_fix(investigation_id, replace, root)


def _contents(
    code: CodeResponse, module: str, original: str, test_path: str, test_text: str
) -> str:
    location = code.location
    assert location is not None
    line_text = next((s.text for s in location.snippet if s.failing), None)
    body = {
        "service": code.service,
        "path": location.path,
        "module": module,
        "function": location.function,
        "line": location.line,
        "line_text": line_text,
        "error": location.error,
        "trigger": code.trigger.model_dump() if code.trigger else None,
        "file_text": redact(original).text,
        "test_path": test_path,
        "test_text": redact(test_text).text,
    }
    return CONTENTS_PREFIX + json.dumps(body, ensure_ascii=False, indent=1)


def _response(
    commit: str, path: str, answer: DraftAnswer, checked: CheckedEdit
) -> CodeFixResponse:
    """A refused draft keeps its explanation and its checks, not its code."""
    ok = checked.ok
    return CodeFixResponse(
        status="drafted" if ok else "refused",
        reason=None if ok else redact("; ".join(checked.problems)).text,
        explanation=redact(answer.explanation.strip()).text,
        path=path,
        before=checked.before if ok else None,
        after=checked.after if ok else None,
        test_name=answer.test_name if ok else None,
        test_code=checked.test_code if ok else None,
        checks=checked.checks,
        draft_hash=draft_hash(
            commit,
            path,
            checked.before,
            checked.after,
            answer.test_name,
            checked.test_code,
        )
        if ok
        else None,
        approved_by=None,
        branch=None,
        pull_request=None,
        runs=_NO_FIX_RUNS,
    )
