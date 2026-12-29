"""Everything that was run, in order, with a hash of each part that can change a result."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from codefix_eval import shop
from codefix_eval.score import TRUTH_FILE

HISTORY_FILE = Path(__file__).with_name("history.jsonl")
_HERE = "codefix_eval/"
_CODEFIX = "backend/app/codefix/"

PARTS: dict[str, tuple[str, ...]] = {
    "reader": tuple(
        f"{_CODEFIX}{name}.py"
        for name in ("frames", "gitread", "release", "schemas", "service", "sources")
    ),
    "trigger finder": (f"{_CODEFIX}trigger.py",),
    "draft code": (f"{_CODEFIX}draft.py", "backend/app/ai/prompting.py"),
    "draft checks": (f"{_CODEFIX}checks.py",),
    "redaction": ("backend/app/ai/redaction.py",),
    "prompt": ("backend/app/ai/prompts/code_fix_v1.md",),
    "bugs": (f"{_HERE}bugs.py",),
    "truth": (f"{_HERE}truth.json",),
    "scoring": (f"{_HERE}score.py", f"{_HERE}cell.py"),
    "harness": tuple(
        f"{_HERE}{name}.py"
        for name in (
            "drafts",
            "launcher",
            "logs",
            "reader",
            "report",
            "run",
            "runner",
            "serve",
            "shop",
        )
    ),
}


def hashes() -> dict[str, str]:
    out = {}
    for part, files in PARTS.items():
        whole = hashlib.sha256()
        for name in files:
            whole.update((shop.REPO_ROOT / name).read_bytes())
        out[part] = whole.hexdigest()
    return out | {"base commit": shop.BASE_COMMIT}


def truth_hash() -> str:
    return hashlib.sha256(TRUTH_FILE.read_bytes()).hexdigest()


def load(file: Path = HISTORY_FILE) -> list[dict]:
    if not file.exists():
        return []
    return [json.loads(line) for line in file.read_text().splitlines()]


def append(event: dict, file: Path = HISTORY_FILE) -> None:
    with file.open("a") as out:
        out.write(json.dumps(event, ensure_ascii=False) + "\n")


def changes(events: list[dict]) -> list[dict]:
    """What differed from the run before, for every run after the first seen result."""
    found, last = [], None
    for event in events:
        if event["event"] != "run":
            continue
        if last is not None:
            names = sorted({*last, *event["hashes"]})
            parts = [n for n in names if last.get(n) != event["hashes"].get(n)]
            if parts:
                found.append({"at": event["at"], "parts": parts})
        if last is not None or event["saw_results"]:
            last = event["hashes"]
    return found
