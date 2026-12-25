"""Challenge answers for the screen's mock mode, from exported evidence items.

    cd backend && uv run python -m app.challenge.mock_export <items.json> <out.json>

In:  {investigation_id, answer: {hypothesis_id, service, category, status} | null,
      coverage, data_gaps, items: [evidence items as GET /api/evidence gives them]}
Out: {"<service>/<category>": ChallengeOut} for every suspect but the answer itself.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from app.challenge.evidence import Evidence
from app.challenge.service import build_challenge
from app.core import domain


def export(given: dict[str, Any]) -> dict[str, Any]:
    answer = given.get("answer")
    own = (answer["service"], answer["category"]) if answer else None
    evidence = Evidence(
        given.get("items") or [], given.get("coverage"), given.get("data_gaps")
    )
    return {
        f"{service}/{category}": build_challenge(
            given["investigation_id"], answer, service, category, evidence
        ).model_dump(mode="json")
        for service in domain.SERVICES
        for category in domain.FAULT_CATEGORIES
        if (service, category) != own
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    given = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    text = json.dumps(export(given), indent=1, ensure_ascii=False) + "\n"
    Path(argv[1]).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
