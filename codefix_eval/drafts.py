"""One Gemini draft per bug, saved, and replayed through the product's own draft code.

The answer is saved exactly as it came, before any check, because the product keeps no
code of a refused draft. A saved file is never written again, not even after a failed
call, so a bug cannot get a second draft; a person who wants one deletes the file.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from app.ai.gemini_client import (
    GeminiClient,
    GenerateRequest,
    Transport,
    TransportResult,
)
from app.ai.llm_policy import GeminiUnavailable
from app.codefix.draft import CannotDraft, draft_fix
from app.codefix.schemas import CodeFixResponse, CodeResponse
from app.codefix.sources import CodeSources
from codefix_eval.cell import Cell

ROLE = "light"
VERSION = "v1"  # the prompt and checks of the saved drafts; the product has moved on
SAVED = Path(__file__).with_name("drafts")
MAX_REQUESTS = 10  # to Gemini in one run, retries included


@dataclass(frozen=True)
class Drafted:
    cell: Cell
    fix: CodeFixResponse | None = None
    saved: dict | None = None


class Counted:
    """The wire to Gemini: counts every request, stops at the limit, keeps each reply."""

    def __init__(self, inner: Transport, limit: int = MAX_REQUESTS) -> None:
        self.inner, self.limit = inner, limit
        self.sent = 0
        self.replies: list[str | None] = []

    def send(self, request: GenerateRequest) -> TransportResult:
        if self.sent >= self.limit:
            raise RuntimeError(f"the limit of {self.limit} requests is reached")
        self.sent += 1
        result = self.inner.send(request)
        self.replies.append(result.text)
        return result


class _Stop(Exception):
    def __init__(self, value: str, reason: str) -> None:
        self.cell = Cell(value, reason)


class _Once:
    """Takes the place of the Gemini client inside `draft_fix`."""

    def __init__(
        self,
        file: Path,
        make_real: Callable[[], GeminiClient] | None,
        model: str | None,
        wire: Counted | None,
    ) -> None:
        self.file, self.make_real, self.model = file, make_real, model
        self.wire = wire
        self.saved: dict | None = None  # the one used for this answer

    def generate(self, **request) -> BaseModel:
        response_model = request["response_model"]
        text = json.dumps(
            [
                request["system_instruction"],
                request["contents"],
                response_model.model_json_schema(),
            ],
            sort_keys=True,
        )
        sha = hashlib.sha256(text.encode()).hexdigest()
        if self.file.exists():
            saved = json.loads(self.file.read_text())
            if saved["request_sha256"] != sha:
                raise _Stop(
                    "not run", "the request has changed since the draft was saved"
                )
        elif self.make_real is None:
            raise _Stop("not run", "no saved draft: Gemini has not been asked")
        else:
            saved = self._ask(request, sha)
        self.saved = saved
        if saved["error"] == "invalid_output":
            raise _Stop("no", "the reply was not in the asked format (invalid_output)")
        if saved["error"]:
            raise _Stop("not run", f"no answer from Gemini: {saved['error']}")
        return response_model.model_validate(saved["answer"])

    def _ask(self, request: dict, sha: str) -> dict:
        assert self.make_real is not None
        answer = error = None
        sent = self.wire.sent if self.wire else 0
        replies = len(self.wire.replies) if self.wire else 0
        try:
            answer = self.make_real().generate(**request).model_dump()
        except GeminiUnavailable as exc:
            nothing = self.wire.sent == sent if self.wire else exc.attempts == 0
            if nothing:  # so this was not the one draft
                raise _Stop("not run", f"nothing was sent: {exc.reason}") from None
            error = exc.reason + (f" (HTTP {exc.http_code})" if exc.http_code else "")
        saved = {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "role": request["role"],
            "model": self.model,
            "request_sha256": sha,
            "requests": self.wire.sent - sent if self.wire else None,
            "raw_replies": self.wire.replies[replies:] if self.wire else [],
            "error": error,
            "answer": answer,
        }
        self.file.parent.mkdir(exist_ok=True)
        with self.file.open("x") as out:
            out.write(json.dumps(saved, indent=2, ensure_ascii=False) + "\n")
        return saved


def draft(
    bug_id: str,
    code: CodeResponse,
    sources: CodeSources,
    folder: Path = SAVED,
    make_real: Callable[[], GeminiClient] | None = None,
    model: str | None = None,
    wire: Counted | None = None,
) -> Drafted:
    """`make_real` None: never ask Gemini, only replay what is saved."""
    client = _Once(folder / f"{bug_id}.json", make_real, model, wire)
    with tempfile.TemporaryDirectory() as store:
        try:
            fix = draft_fix(
                bug_id,
                code,
                sources,
                lambda: client,
                Path(store),
                role=ROLE,
                version=VERSION,
            )
        except _Stop as stop:
            return Drafted(stop.cell, saved=client.saved)
        except CannotDraft as exc:
            return Drafted(Cell("no", str(exc)))
    if fix.status == "drafted":
        return Drafted(Cell("yes"), fix, client.saved)
    return Drafted(Cell("no", fix.reason), fix, client.saved)
