"""Only the prebuilt, network-isolated Docker image may run a drafted test."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from app.codefix.schemas import TestRun
from app.config import REPO_ROOT


def run(worktree: Path, node: str | None) -> TestRun:
    args = ["bash", str(REPO_ROOT / "scripts/test_fix.sh"), str(worktree)]
    if node is not None:
        args.append(node)
    summary = "test run failed"
    ok = False
    try:
        result = subprocess.run(
            args,
            check=False,
            capture_output=True,
            text=True,
            timeout=210,
            stdin=subprocess.DEVNULL,
        )
        counts = result.stdout.strip()
        if result.returncode == 124:
            summary = "timeout"
        elif result.returncode == 0 and re.fullmatch(r"[1-9]\d* passed", counts):
            if node is None or counts == "1 passed":
                ok, summary = True, counts
        elif result.returncode == 1 and counts == "1 failed":
            summary = counts
    except subprocess.TimeoutExpired:
        summary = "timeout"
    except (OSError, UnicodeError):
        pass
    # No raw pytest output, subprocess arguments, tracebacks or environment values.
    return TestRun(ok=ok, summary=summary, output=summary)
