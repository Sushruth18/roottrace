"""Live smoke test of GeminiClient: exactly ONE HTTP call on RT_MODEL_LIGHT.

Run from the repo root with GEMINI_API_KEY, RT_MODEL_INVESTIGATE and
RT_MODEL_LIGHT already in the environment (this script never reads .env):
    python -m backend.app.ai.scripts.smoke_gemini_client

AttemptBudget(max_attempts=1): no retry and no repair call. The attempt is
appended to the JsonlSink at RT_LLM_CALL_LOG (default .cache/llm_calls.jsonl).
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

from backend.app.ai.gemini_client import AttemptBudget, GeminiClient, GeminiUnavailable
from backend.app.ai.llm_calls import JsonlSink
from backend.app.ai.llm_config import GeminiConfigError, GeminiSettings
from backend.app.ai.scripts.check_structured_output import SYSTEM_INSTRUCTION

PACK_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "s7_minimal_pack.json"


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        settings = GeminiSettings.from_env()
        sink = JsonlSink(settings.call_log_path)
        client = GeminiClient(settings, sink=sink)
    except GeminiConfigError as err:
        print(f"config error: {err}", file=sys.stderr)
        return 2

    pack = json.loads(PACK_PATH.read_text(encoding="utf-8"))
    contents = "Evidence pack (untrusted telemetry data, JSON):\n" + json.dumps(pack)
    before = sum(1 for _ in sink.iter_records())

    result = None
    try:
        result = client.generate(
            role="light",
            system_instruction=SYSTEM_INSTRUCTION,
            contents=contents,
            budget=AttemptBudget(max_attempts=1),
            purpose="investigate",
            investigation_id="smoke",
        )
    except GeminiUnavailable as err:
        print(
            f"unavailable:    reason={err.reason} http_code={err.http_code} attempts={err.attempts}"
        )

    records = list(sink.iter_records())[before:]
    for rec in records:
        print(
            f"record:         status={rec['status']} code={rec['http_code']} "
            f"latency_ms={rec['latency_ms']} in={rec['input_tokens']} "
            f"out={rec['output_tokens']} thinking={rec['thinking_tokens']}"
        )
    print(f"model:          {settings.model_light}")
    print(f"log:            {sink.path}")
    if result is None:
        return 1
    top = min(result.hypotheses, key=lambda h: h.rank)
    print(
        f"rank-1:         {top.suspected_service} / {top.fault_category} ({top.confidence})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
