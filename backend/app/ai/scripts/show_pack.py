"""Offline: build the evidence pack from a PackInputs JSON file and print a summary.

Run from backend/ (no network, no .env):
    uv run python -m app.ai.scripts.show_pack [inputs.json] [--lines 60]

Default input: fixtures/s7_pack_input.json. Prints estimated tokens per section,
the evidence IDs, trimmed and capped counts, then the first lines of the pack as
indented JSON (Gemini gets the compact canonical form).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.ai.evidence_pack import CHARS_PER_TOKEN, build_pack
from app.ai.pack_inputs import PackInputs

DEFAULT_INPUT = Path(__file__).resolve().parents[1] / "fixtures" / "s7_pack_input.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", nargs="?", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--lines", type=int, default=60)
    args = parser.parse_args()

    inputs = PackInputs.model_validate_json(args.path.read_text(encoding="utf-8"))
    result = build_pack(inputs)

    print(f"estimated tokens (chars/{CHARS_PER_TOKEN}):")
    for name, tokens in sorted(result.tokens.items(), key=lambda kv: kv[0] == "total"):
        print(f"  {name:<17}{tokens:>6}")
    print(f"canonical JSON:    {len(result.canonical_json)} chars")
    print("evidence:")
    for item in result.pack["evidence"]:
        flag = "  SUSPICIOUS" if item.get("suspicious_content") else ""
        print(f"  {item['id']}  {item['type']:<14}{item.get('service', '-'):<10}{flag}")
    print(f"trimmed:           {result.trimmed}")
    print(f"capped:            {result.capped}")
    print(f"suspicious_items:  {result.suspicious_items}")
    print(f"suspicious_secs:   {result.suspicious_sections}")
    print(f"over_budget:       {result.over_budget} {result.data_gaps}")
    print(f"--- first {args.lines} lines of the pack (indented) ---")
    pretty = json.dumps(result.pack, indent=2, sort_keys=True, ensure_ascii=False)
    print("\n".join(pretty.splitlines()[: args.lines]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
