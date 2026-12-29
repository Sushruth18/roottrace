"""Makes `codefix_eval` importable, and a folder for a shop copy that is deleted at once
(pytest's own tmp_path keeps the last three runs)."""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.append(str(REPO_ROOT))


@contextmanager
def short_lived_folder() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix="codefix-eval-test-") as name:
        yield Path(name)
