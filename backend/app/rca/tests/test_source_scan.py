"""Nothing under app/rca names run identifiers, answer keys or evaluation tables, or
imports an SDK, an HTTP library or a telemetry client. This file is excluded from
its own scan (it has to spell the patterns)."""

from __future__ import annotations

import re
from pathlib import Path

RCA = Path(__file__).resolve().parents[1]
SELF = Path(__file__).resolve()

BANNED_TEXT = [
    re.compile(r"\bS[1-7]\b"),
    re.compile(r"scenario", re.IGNORECASE),
    re.compile(r"ground_truth", re.IGNORECASE),
    re.compile(r"\beval_\w*"),
]
BANNED_IMPORT = [
    re.compile(r"\bgoogle\b"),
    re.compile(r"\bhttpx\b"),
    re.compile(
        r"app\.telemetry\.(prometheus|loki|k8s|http|source|bundle|probe|topology)\b"
    ),
    re.compile(r"\b\w*Client\b"),
]
ALLOWED_JAEGER = {"error_origin", "self_time"}


def _files() -> list[Path]:
    return sorted(
        p
        for p in RCA.rglob("*")
        if p.is_file()
        and p.suffix in (".py", ".md")
        and "__pycache__" not in p.parts
        and p.resolve() != SELF
    )


def test_no_banned_text():
    hits = [
        f"{p.relative_to(RCA)}:{n}: {line.strip()}"
        for p in _files()
        for n, line in enumerate(p.read_text().splitlines(), 1)
        if any(rx.search(line) for rx in BANNED_TEXT)
    ]
    assert not hits, "\n".join(hits)


def test_no_banned_imports():
    hits = []
    for p in _files():
        if p.suffix != ".py":
            continue
        for n, line in enumerate(p.read_text().splitlines(), 1):
            s = line.strip()
            if not s.startswith(("import ", "from ")):
                continue
            if any(rx.search(s) for rx in BANNED_IMPORT):
                hits.append(f"{p.relative_to(RCA)}:{n}: {s}")
            m = re.match(r"from app\.telemetry\.jaeger import (.+)", s)
            if m and not {x.strip() for x in m.group(1).split(",")} <= ALLOWED_JAEGER:
                hits.append(f"{p.relative_to(RCA)}:{n}: {s}")
    assert not hits, "\n".join(hits)


def test_scan_sees_the_package():
    names = {p.name for p in _files()}
    assert {"scoring.py", "anomaly.py", "README.md"} <= names
