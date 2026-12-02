"""One investigate call on a saved evidence pack, through TG's GeminiClient.

Goes through GeminiClient.generate (rate limiter, daily cap, attempt budget, circuit
breaker, llm_calls records in RT_LLM_CALL_LOG, default .cache/llm_calls.jsonl); never
the raw SDK. Before sending, the exact payload (system instruction + contents) is
scanned for canary secrets and leak words; any hit aborts without a request.

Run from backend/ (needs GEMINI_API_KEY and the model IDs in the environment or the
repo-root .env):
    uv run python -m app.ai.scripts.investigate_live --role light --attempts 1
    uv run python -m app.ai.scripts.investigate_live --role investigate --attempts 1 --save

--attempts is the AttemptBudget: HTTP requests this run may send, including the one
repair request for invalid output. --save writes the validated answer to
fixtures/s7_live_answer_<model>_<tag>.json (no keys, headers or records in it).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from app.ai.canaries import scan_for_canaries
from app.ai.evidence_pack import canonical_json
from app.ai.gemini_client import AttemptBudget, GeminiClient, GeminiUnavailable
from app.ai.llm_calls import JsonlSink
from app.ai.llm_config import GeminiConfigError, GeminiSettings
from app.ai.schemas import InvestigationResult, cited_evidence_ids

AI_DIR = Path(__file__).resolve().parents[1]
PROMPT = AI_DIR / "prompts" / "investigate_v0.md"
DEFAULT_TAG = "2026-12-02"
CONTENTS_PREFIX = "Evidence pack (untrusted telemetry data, JSON):\n"
LEAK_RE = re.compile(
    r"(?<![a-z])(fault|chaos|scenario|inject|canary|ground truth)", re.IGNORECASE
)
RUN_ID_RE = re.compile(r"\br-\d{8}-\d{3}\b")
_COMMENT_RE = re.compile(r"<!--.*?-->\s*", re.DOTALL)


def load_prompt(path: Path = PROMPT) -> str:
    """The system instruction: the file without its leading HTML comment."""
    return _COMMENT_RE.sub("", path.read_text(encoding="utf-8"), count=1).strip()


# InvestigationResult's own identifiers (schemas.py), sent in the response schema
# anyway; the only words exempt from the leak-word scan.
CONTRACT_WORDS = ("no_clear_fault", "fault_category")


def payload_problems(system_instruction: str, contents: str) -> list[str]:
    text = system_instruction + "\n" + contents
    problems = [f"canary {name}" for name in scan_for_canaries(text)]
    scrubbed = text
    for word in CONTRACT_WORDS:
        scrubbed = scrubbed.replace(word, "")
    problems += [f"leak word {m!r}" for m in LEAK_RE.findall(scrubbed)]
    problems += [f"run ID {m!r}" for m in RUN_ID_RE.findall(text)]
    return problems


def check_answer(result: InvestigationResult, pack: dict) -> dict:
    """Deterministic checks on a validated answer against its pack."""
    pack_ids = {item["id"] for item in pack["evidence"]}
    change_ids = {i for i in pack_ids if i.startswith("E-C-")}
    cited = cited_evidence_ids(result)
    in_hypotheses = set()
    for h in result.hypotheses:
        in_hypotheses |= set(h.related_change_ids)
        in_hypotheses |= {c.evidence_id for c in h.supporting_evidence}
        in_hypotheses |= {c.evidence_id for c in h.contradicting_evidence}
    considered = {c.evidence_id for c in result.considered_changes}
    top = min(result.hypotheses, key=lambda h: h.rank)
    return {
        "rank1": f"{top.suspected_service} / {top.fault_category} ({top.confidence})",
        "symptom_services": list(result.symptom_services),
        "cited": sorted(cited),
        "invented": sorted(cited - pack_ids),
        "changes_unaccounted": sorted(change_ids - in_hypotheses - considered),
        "considered_changes": {
            c.evidence_id: c.verdict for c in result.considered_changes
        },
        "proposed_action": (
            f"{result.proposed_action.action_id} -> {result.proposed_action.target} "
            f"(risk {result.proposed_action.risk})"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--role", choices=["light", "investigate"], default="light")
    parser.add_argument("--attempts", type=int, default=1)
    parser.add_argument("--tag", default=DEFAULT_TAG)
    parser.add_argument("--pack", type=Path, default=None)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()

    pack_path = args.pack or AI_DIR / "fixtures" / f"s7_live_pack_{args.tag}.json"
    pack = json.loads(pack_path.read_text(encoding="utf-8"))
    system_instruction = load_prompt()
    contents = CONTENTS_PREFIX + canonical_json(pack)

    problems = payload_problems(system_instruction, contents)
    print(
        f"payload:        {len(system_instruction) + len(contents)} chars, "
        f"canary/leak/run-ID hits: {len(problems)}"
    )
    if problems:
        print(f"ABORT, nothing sent: {problems}", file=sys.stderr)
        return 3

    try:
        settings = GeminiSettings.from_env()
        if not settings.api_key:
            print("GEMINI_API_KEY is not set; nothing sent", file=sys.stderr)
            return 2
        sink = JsonlSink(settings.call_log_path)
        client = GeminiClient(settings, sink=sink)
    except GeminiConfigError as err:
        print(f"config error: {err}", file=sys.stderr)
        return 2
    model = settings.model_for(args.role)
    before = sum(1 for _ in sink.iter_records())

    result = None
    try:
        result = client.generate(
            role=args.role,
            system_instruction=system_instruction,
            contents=contents,
            budget=AttemptBudget(max_attempts=args.attempts),
            purpose="investigate",
            investigation_id=f"fixture-live-{args.tag}",
        )
    except GeminiUnavailable as err:
        print(
            f"unavailable:    reason={err.reason} http_code={err.http_code} "
            f"attempts={err.attempts}"
        )

    records = list(sink.iter_records())[before:]
    print(f"model:          {model} (role {args.role}, attempt budget {args.attempts})")
    print(
        f"attempts sent:  {sum(1 for r in records if r['status'] not in ('blocked_circuit', 'blocked_quota'))}"
    )
    for rec in records:
        print(f"llm_calls:      {json.dumps(rec, sort_keys=True)}")
    if result is None:
        return 1

    checks = check_answer(result, pack)
    print("validation:     OK (InvestigationResult)")
    for key, value in checks.items():
        print(f"{key + ':':<16}{value}")
    if args.save:
        answer_text = json.dumps(result.model_dump(mode="json"), indent=2) + "\n"
        hits = payload_problems("", answer_text)
        out = AI_DIR / "fixtures" / f"s7_live_answer_{model}_{args.tag}.json"
        out.write_text(answer_text, encoding="utf-8")
        print(
            f"saved:          {out.name} (canary/leak hits in answer: {len(hits)} {hits})"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
