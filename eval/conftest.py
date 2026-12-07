"""Makes `app` (backend/) and the eval modules importable for eval/tests."""

import sys
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
for path in (EVAL_DIR.parent / "backend", EVAL_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
