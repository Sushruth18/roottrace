"""Make `backend.app.ai` importable when running plain `pytest backend/app/ai`.

backend/ has no package config yet (MS owns it); drop this once it does.
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
