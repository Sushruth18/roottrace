"""The only way drafted code may run: a teammate's isolated runner, behind one adapter.

backend/app/codefix/runner.py was not there when this was written and its signature is not
settled. When it lands, write the adapter in `load`; nothing else here changes.
"""

from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path
from typing import Protocol

from app.codefix.schemas import CodeFixResponse, FixRuns


class Runner(Protocol):
    def run(
        self, clone: Path, commit: str, fix: CodeFixResponse, test_file: str
    ) -> FixRuns:
        """The new test before and after the fix, and all tests after it, at `commit`."""


def load() -> tuple[Runner | None, str | None]:
    """The runner, or why there is none."""
    if find_spec("app.codefix.runner") is None:
        return None, "backend/app/codefix/runner.py does not exist yet"
    return None, "the adapter to backend/app/codefix/runner.py is not written yet"


def try_run(
    runner: Runner, clone: Path, commit: str, fix: CodeFixResponse, test_file: str
) -> tuple[FixRuns | None, str | None]:
    try:
        return runner.run(clone, commit, fix, test_file), None
    except Exception as exc:  # noqa: BLE001 -- a runner that broke measured nothing
        return None, f"the runner stopped: {type(exc).__name__}"
