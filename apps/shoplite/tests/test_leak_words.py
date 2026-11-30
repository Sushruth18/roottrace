"""Leak audit (CLAUDE.md): RootTrace must not be able to read experiment vocabulary.

Source is checked as a whole, comments included, because tracebacks and database
logs can echo source lines.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
# Not preceded by a letter, so "default" is allowed but "faults" or "db_fault" are not.
BANNED = re.compile(r"(?<![a-z])(fault|chaos|scenario|inject|canary|ground[ _-]?truth)", re.IGNORECASE)
FILES = sorted(
    path
    for folder in ("shoplite", "sql", "scripts")
    for path in (ROOT / folder).rglob("*")
    if path.suffix in {".py", ".sql"}
)


@pytest.mark.parametrize("text", ["fault", "Faults", "db_fault", "CHAOS", "injected", "canary", "Ground Truth", "ground_truth"])
def test_pattern_catches(text):
    assert BANNED.search(text)


def test_pattern_allows_default():
    assert not BANNED.search("default DEFAULT_VERSIONS setdefault")


@pytest.mark.parametrize("path", FILES, ids=lambda path: str(path.relative_to(ROOT)))
def test_no_experiment_vocabulary(path):
    found = [
        f"line {number}: {line.strip()}"
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if BANNED.search(line)
    ]
    assert not found, found
    assert not BANNED.search(path.name)
