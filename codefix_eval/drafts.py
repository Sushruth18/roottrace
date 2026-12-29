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

from app.ai.gemini_client import GeminiClient
from app.ai.llm_policy import GeminiUnavailable
from app.codefix.draft import CannotDraft, draft_fix
from app.codefix.schemas import CodeFixResponse, CodeResponse
from app.codefix.sources import CodeSources
from codefix_eval.cell import Cell

ROLE = "light"
SAVED = Path(__file__).with_name("drafts")


@dataclass(frozen=True)
class Drafted:
    cell: Cell
    fix: CodeFixResponse | None = None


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
    ) -> None:
        self.file, self.make_real, self.model = file, make_real, model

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
        if saved["error"]:
            bad = saved["error"] == "invalid_output"
            raise _Stop("no" if bad else "not run", f"Gemini: {saved['error']}")
        return response_model.model_validate(saved["answer"])

    def _ask(self, request: dict, sha: str) -> dict:
        assert self.make_real is not None
        answer = error = None
        try:
            answer = self.make_real().generate(**request).model_dump()
        except GeminiUnavailable as exc:
            if exc.attempts == 0:  # nothing was sent, so this was not the one draft
                raise _Stop("not run", f"nothing was sent: {exc.reason}") from None
            error = exc.reason
        saved = {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "role": request["role"],
            "model": self.model,
            "request_sha256": sha,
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
) -> Drafted:
    """`make_real` None: never ask Gemini, only replay what is saved."""
    client = _Once(folder / f"{bug_id}.json", make_real, model)
    with tempfile.TemporaryDirectory() as store:
        try:
            fix = draft_fix(
                bug_id, code, sources, lambda: client, Path(store), role=ROLE
            )
        except _Stop as stop:
            return Drafted(stop.cell)
        except CannotDraft as exc:
            return Drafted(Cell("no", str(exc)))
    if fix.status == "drafted":
        return Drafted(Cell("yes"), fix)
    return Drafted(Cell("no", fix.reason), fix)
