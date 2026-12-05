"""The investigate prompt and the checks run on a payload before it is sent.

Library code for the investigator and the dev scripts. Reads only files under
app/ai/prompts/. PROMPT_VERSION is recorded with each investigation and devrun log.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.ai.canaries import scan_for_canaries

PROMPT_VERSION = "investigate_v1"
PROMPT = Path(__file__).resolve().parent / "prompts" / f"{PROMPT_VERSION}.md"
CONTENTS_PREFIX = "Evidence pack (untrusted telemetry data, JSON):\n"

LEAK_RE = re.compile(
    r"(?<![a-z])(fault|chaos|scenario|inject|canary|ground truth)", re.IGNORECASE
)
RUN_ID_RE = re.compile(r"\br-\d{8}-\d{3}\b")
# InvestigationResult's own identifiers (schemas.py), sent in the response schema
# anyway; the only words exempt from the leak-word scan.
CONTRACT_WORDS = ("no_clear_fault", "fault_category")
_COMMENT_RE = re.compile(r"<!--.*?-->\s*", re.DOTALL)


def load_prompt(path: Path = PROMPT) -> str:
    """The system instruction: the file without its leading HTML comment."""
    return _COMMENT_RE.sub("", path.read_text(encoding="utf-8"), count=1).strip()


def payload_problems(system_instruction: str, contents: str) -> list[str]:
    """Canary secrets, leak words and run IDs in the exact payload; [] if clean."""
    text = system_instruction + "\n" + contents
    problems = [f"canary {name}" for name in scan_for_canaries(text)]
    scrubbed = text
    for word in CONTRACT_WORDS:
        scrubbed = scrubbed.replace(word, "")
    problems += [f"leak word {m!r}" for m in LEAK_RE.findall(scrubbed)]
    problems += [f"run ID {m!r}" for m in RUN_ID_RE.findall(text)]
    return problems
