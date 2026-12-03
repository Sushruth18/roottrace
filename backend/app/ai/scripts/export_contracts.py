"""Write contracts/schemas/investigation_result.schema.json from the Pydantic model.

Run from backend/ (offline, no API calls):
    uv run python -m app.ai.scripts.export_contracts

Exports the raw (non-flattened) schema: the form Gemini accepted in the live
structured-output check. Output is stable (sorted keys, 2-space indent,
trailing newline) so a test can compare the committed file to a fresh export.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.ai.schemas import gemini_response_schema

REPO_ROOT = Path(__file__).resolve().parents[4]
OUTPUT_PATH = REPO_ROOT / "contracts" / "schemas" / "investigation_result.schema.json"

SCHEMA_ID = "urn:roottrace:contracts:investigation_result"
SCHEMA_TITLE = "InvestigationResult"


def investigation_result_schema() -> dict[str, Any]:
    schema = gemini_response_schema(flatten=False)
    schema["$id"] = SCHEMA_ID
    schema["title"] = SCHEMA_TITLE
    return schema


def render() -> str:
    return json.dumps(investigation_result_schema(), indent=2, sort_keys=True) + "\n"


def main() -> int:
    OUTPUT_PATH.write_text(render(), encoding="utf-8")
    print(f"wrote {OUTPUT_PATH.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
