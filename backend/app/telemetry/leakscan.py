"""Leak check of a bundle: nothing RootTrace can query may name the experiment.

    uv run python -m app.telemetry.leakscan <bundle.json.gz> ...

A relative path is relative to the directory you run it from (from backend/:
../.local/bundles/<run_id>.json.gz). If there is no such file there, the same path under
the repo root is tried, so `eval/bundles/<run_id>.json.gz` works from backend/ too.

Findings: the words of scripts/leak_audit.sh (counted when no ASCII letter comes right
before, so "default" does not match), a run ID other than the bundle's own, and the name
of a run's record file (<run_id>.json). Every key and string of the parsed JSON is
searched. Only where and which word is printed, never the line itself.

Also counted, and not a finding: log lines holding the planted fake startup secrets.
ShopLite writes them on purpose; they are redacted when the evidence pack is built, not
in the bundle.

Exit 0 clean, 1 findings, 2 unreadable file.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.ai.canaries import find_canaries
from app.config import REPO_ROOT

WORDS = re.compile(
    r"(?<![A-Za-z])(fault|chaos|scenario|inject|canar(?:y|ie)|ground[ _-]?truth)",
    re.IGNORECASE,
)
RUN_ID = re.compile(r"r-\d{8}-\d{3}(?!\d)")
RECORD_FILE = re.compile(r"r-\d{8}-\d{3}\.json(?!\.gz)")
_PATH_CHARS = 90  # call keys are long


@dataclass(frozen=True)
class Finding:
    where: str  # dotted path in the bundle
    what: str  # word | run_id | record_file
    match: str

    def __str__(self) -> str:
        return f"{self.what} {self.match!r} at {self.where}"


def _short(key: str) -> str:
    return key if len(key) <= _PATH_CHARS else key[:_PATH_CHARS] + "..."


def _strings(value: Any, where: str) -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, dict):
        for key, item in value.items():
            at = f"{where}.{_short(key)}" if where else _short(key)
            yield f"{at} (key)", key
            yield from _strings(item, at)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings(item, f"{where}[{index}]")


def scan_data(data: Any, run_id: str) -> list[Finding]:
    """Findings in a bundle's parsed JSON. `run_id` is the bundle's own."""
    findings = []
    for where, text in _strings(data, ""):
        findings += [Finding(where, "word", m[0]) for m in WORDS.finditer(text)]
        findings += [
            Finding(where, "run_id", m[0])
            for m in RUN_ID.finditer(text)
            if m[0] != run_id
        ]
        findings += [
            Finding(where, "record_file", m[0]) for m in RECORD_FILE.finditer(text)
        ]
    return findings


def planted_secret_lines(data: dict[str, Any]) -> int:
    """How many distinct log lines in the bundle hold a planted fake secret."""
    lines = {
        (entry.get("ts"), entry["line"])
        for entries in (data.get("loki") or {}).values()
        for entry in entries
    }
    for logs in ((data.get("k8s") or {}).get("pod_logs") or {}).values():
        lines |= {(None, line) for line in logs.get("lines") or []}
    return sum(1 for _, line in lines if find_canaries(line))


def load(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rb") as gz:
        data = json.loads(gz.read().decode("utf-8"))
    if not isinstance(data, dict) or not data.get("run_id"):
        raise ValueError("not a bundle (no run_id)")
    return data


def report(findings: list[Finding], limit: int = 20) -> list[str]:
    out = [f"  {f}" for f in findings[:limit]]
    if len(findings) > limit:
        out.append(f"  ... and {len(findings) - limit} more")
    return out


def resolve(given: Path, cwd: Path | None = None) -> Path:
    """`given` against the working directory; if no file is there, under the repo root."""
    if given.is_absolute():
        return given
    here = (cwd or Path.cwd()) / given
    if not here.exists() and (REPO_ROOT / given).exists():
        return REPO_ROOT / given
    return here


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "bundles",
        nargs="+",
        type=Path,
        metavar="bundle.json.gz",
        help="relative paths are relative to the directory you run this from "
        "(if no such file is there: to the repo root)",
    )
    args = parser.parse_args(argv)
    status = 0
    for given in args.bundles:
        path = resolve(given)
        try:
            data = load(path)
        except (OSError, EOFError, ValueError) as exc:
            print(
                f"{given}: cannot read {path} ({type(exc).__name__})", file=sys.stderr
            )
            return 2
        findings = scan_data(data, data["run_id"])
        verdict = f"{len(findings)} finding(s)" if findings else "clean"
        print(f"{given}: leak scan {verdict}")
        for line in report(findings):
            print(line)
        print(f"  log lines with planted fake secrets: {planted_secret_lines(data)}")
        status = status or int(bool(findings))
    return status


if __name__ == "__main__":
    sys.exit(main())
