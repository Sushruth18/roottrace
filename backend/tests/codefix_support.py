"""Helpers for the code-access tests: a temporary git repo, stored log lines, a fake Loki.

The names below are made up for the tests; the product code never names a service,
a field or a file (only the settings file does).
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from app.telemetry.errors import TelemetryMissing
from app.telemetry.models import LogEntry

# One of the seven services: the hypotheses table only accepts those.
SERVICE = "catalog"
FILE = "pkg/quote.py"
TEST_FILE = "tests/test_quote.py"
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
T1 = datetime(2026, 12, 1, 10, 30, tzinfo=UTC)

LINE_BEFORE = "    return base\n"
LINE_AFTER = "    return base - base * rate // scale\n"
ERROR = "TypeError: unsupported operand type(s) for *: 'int' and 'NoneType'"


def source_text(last_line: str, extra_line: str = "    scale = 100\n") -> str:
    return (
        '"""Quotes."""\n\n\ndef quote(base, rate=None):\n' + extra_line + last_line
    )  # the last line is line 6


def _git(repo: Path, *args: str, author: str = "Ada Dev") -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": author,
        "GIT_AUTHOR_EMAIL": "ada@example.test",
        "GIT_COMMITTER_NAME": author,
        "GIT_COMMITTER_EMAIL": "ada@example.test",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
    }
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "commit.gpgsign=false", *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    return done.stdout.strip()


class Repo:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.mkdir(parents=True, exist_ok=True)
        _git(path, "init", "-q", "-b", "main")

    def commit(
        self, files: dict[str, str], message: str, author: str = "Ada Dev"
    ) -> str:
        for name, text in files.items():
            target = self.path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        _git(self.path, "add", "-A")
        _git(self.path, "commit", "-q", "-m", message, author=author)
        return _git(self.path, "rev-parse", "HEAD")


def three_commit_repo(path: Path) -> tuple[Repo, str, str, str]:
    """c1: first release. c2: adds a line. c3: the failing line changes."""
    repo = Repo(path)
    c1 = repo.commit({FILE: source_text(LINE_BEFORE)}, "quote: first release")
    c2 = repo.commit({FILE: source_text(LINE_BEFORE) + "# note\n"}, "quote: add a note")
    c3 = repo.commit(
        {FILE: source_text(LINE_AFTER) + "# note\n"},
        "quote: apply rates",
        author="Grace Dev",
    )
    return repo, c1, c2, c3


def write_sources(
    directory: Path,
    clone: str | Path,
    *,
    service: str = SERVICE,
    files: tuple[tuple[str, str | None], ...] = ((FILE, None),),
    test_file: str | None = TEST_FILE,
) -> Path:
    lines = [f"[services.{service}]", f'clone = "{clone}"']
    if test_file:
        lines.append(f'test_file = "{test_file}"')
    for path, suffix in files:
        escaped = path.replace("\\", "\\\\")
        lines += ["", f"[[services.{service}.files]]", f'path = "{escaped}"']
        if suffix:
            lines.append(f'runtime_suffix = "{suffix}"')
    out = directory / "code_sources.toml"
    out.write_text("\n".join(lines) + "\n")
    return out


def traceback_text(
    code: str | None = "return base - base * rate // scale",
    *,
    line: int = 6,
    path: str = f"/usr/local/lib/python3.12/site-packages/{FILE}",
    error: str = ERROR,
    carets: bool = True,
) -> str:
    out = [
        "Traceback (most recent call last):",
        '  File "/usr/local/lib/python3.12/site-packages/framework/app.py", line 10, in handle',
        "    return view(request)",
        f'  File "{path}", line {line}, in quote',
    ]
    if code is not None:
        out.append(f"    {code}")
        if carets:
            out.append("           ~~~~~^~~~~~")
    out.append(error)
    return "\n".join(out)


def log_entry(
    level: str = "INFO",
    message: str = "handled",
    *,
    exception: str | None = None,
    version: str = "2.0.0",
    service: str = SERVICE,
    trace_id: str = "",
    minute: int = 10,
    **extras: object,
) -> LogEntry:
    body = {
        "ts": f"2026-12-01T10:{minute:02d}:00.000Z",
        "level": level,
        "service": service,
        "version": version,
        "pod": "pod-1",
        "logger": "app",
        "message": message,
        "trace_id": trace_id,
        "span_id": "",
        **extras,
    }
    if exception is not None:
        body["exception"] = exception
    return LogEntry(
        ts=datetime(2026, 12, 1, 10, minute, tzinfo=UTC),
        labels={"service_name": service},
        line=json.dumps(body),
    )


def failing_entries(
    n: int = 8, *, rate: object = None, **fixed: object
) -> list[LogEntry]:
    return [
        log_entry(
            "ERROR",
            "quote failed",
            exception=traceback_text(),
            trace_id=f"{i:032x}",
            rate=rate,
            item=f"A-{i}",
            **fixed,
        )
        for i in range(n)
    ]


def working_entries(n: int = 10, **fixed: object) -> list[LogEntry]:
    return [
        log_entry("INFO", "quoted", rate=10 + i % 3, item=f"B-{i}", **fixed)
        for i in range(n)
    ]


class FakeLoki:
    """The slice of TelemetrySource that /code uses. It answers the failing query and
    the working query separately and keeps the calls."""

    mode = "bundle"

    def __init__(
        self,
        failing: list[LogEntry] | None = None,
        working: list[LogEntry] | None = None,
        *,
        missing: str | None = None,
    ) -> None:
        self.failing = failing or []
        self.working = working or []
        self.missing = missing
        self.calls: list[dict] = []

    def loki_query_range(self, logql, start, end, limit=1000, direction="backward"):
        self.calls.append({"logql": logql, "start": start, "end": end, "limit": limit})
        if self.missing:
            return TelemetryMissing(source="loki", key="k", reason=self.missing)
        return list(self.failing if "exception !=" in logql else self.working)
