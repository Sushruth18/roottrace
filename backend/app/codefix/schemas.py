"""Shared format for the code-fix feature.

Responses
  GET  /api/investigations/{id}/code      -> CodeResponse
  GET  /api/investigations/{id}/code-fix  -> CodeFixResponse
Requests
  POST /api/investigations/{id}/code-fix/approve       ApproveCodeFixRequest
  POST /api/investigations/{id}/code-fix/reject        RejectCodeFixRequest
  POST /api/investigations/{id}/code-fix/pull-request  CreatePullRequestRequest

Every field is always present in the JSON. A field that can be null is typed
`X | None` and has no default, so a producer has to say null on purpose.
Unknown fields are refused, and status fields accept only the listed values.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

CodeStatus = Literal["found", "partial", "unavailable"]
CodeFixStatus = Literal[
    "drafted", "refused", "testing", "proven", "not_proven", "rejected"
]
PullRequestChecks = Literal["waiting", "passed", "failed"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- RESPONSE 1: GET .../code ------------------------------------------------


class CodeChange(_Strict):
    old_commit: str | None
    new_commit: str
    message: str | None
    author: str | None
    removed_by_rollback: list[str]


class SnippetLine(_Strict):
    n: int
    text: str
    failing: bool


class CodeLog(_Strict):
    """The newest failing log line whose traceback ends at the reported line."""

    at: str | None
    message: str
    trace_id: str | None
    traceback: str
    ending_here: int
    tracebacks_total: int


class CodeLocation(_Strict):
    path: str
    function: str
    line: int
    error: str
    evidence_id: str | None
    line_confirmed: bool
    added_by_release: bool
    snippet: list[SnippetLine]
    log: CodeLog | None = None


class CodeTrigger(_Strict):
    field: str
    value: str | int | float | bool | None  # null: the field was empty
    shown_as: str
    failing_with_value: int
    failing_total: int
    working_with_value: int
    working_total: int
    example_field: str
    examples: list[str]
    examples_total: int


class CodeResponse(_Strict):
    status: CodeStatus
    reason: str | None  # required (non-empty) unless status is "found"
    service: str | None
    change: CodeChange | None
    location: CodeLocation | None
    trigger: CodeTrigger | None

    @model_validator(mode="after")
    def _reason_when_not_found(self) -> CodeResponse:
        if self.status != "found" and not (self.reason and self.reason.strip()):
            raise ValueError(
                'reason must be a non-empty string unless status is "found"'
            )
        return self


# --- RESPONSE 2: GET .../code-fix --------------------------------------------


class DiffLine(_Strict):
    n: int
    text: str


class FixCheck(_Strict):
    name: str
    ok: bool


class TestRun(_Strict):
    ok: bool
    summary: str
    output: str


class PullRequest(_Strict):
    url: str
    checks: PullRequestChecks
    merged: bool


class FixRuns(_Strict):
    new_test_before: TestRun | None
    new_test_after: TestRun | None
    all_tests_after: TestRun | None


class CodeFixResponse(_Strict):
    status: CodeFixStatus
    reason: str | None  # when status is "refused": why
    explanation: str
    path: str
    # before, after, test_name, test_code and draft_hash may be null when refused.
    before: list[DiffLine] | None
    after: list[DiffLine] | None
    test_name: str | None
    test_code: str | None
    checks: list[FixCheck]
    draft_hash: str | None
    approved_by: str | None
    branch: str | None
    pull_request: PullRequest | None
    runs: FixRuns


# --- Requests ----------------------------------------------------------------


class ApproveCodeFixRequest(_Strict):
    typed_target: str
    draft_hash: str


class RejectCodeFixRequest(_Strict):
    reason: str


class CreatePullRequestRequest(_Strict):
    typed_target: str
