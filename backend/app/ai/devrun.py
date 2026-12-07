"""Dev tool for tuning the prompt: one in-memory investigation of a dev bundle.

    cd backend
    uv run python -m app.ai.devrun --bundle r-20261204-001 [--model light|investigate]
                                   [--prompt investigate_v0] [--no-gemini]

collect -> score -> pack -> Gemini -> verify, with the investigator's own parts and
no database. Writes .local/devruns/<UTC>-<prompt version>-<model>/ (git-ignored):

    pack.json         the evidence pack, redacted, byte for byte as sent
    prompt_meta.json  prompt version and hashes, model, tokens, latency, attempts, cost
    response.json     the parsed answer, before verification (local only)
    verified.json     the verifier's result
    citations.md      every citation, one row each

Only the bundles in DEV_RUNS: a prompt must never be tuned on an evaluation run.
A run sends at most ONE HTTP request (no retry, no repair) and a ledger caps the
total per model role. It never uses the demo reserve.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.ai import investigator, verifier
from app.ai.evidence_pack import EvidencePack, build_pack
from app.ai.gemini_client import GeminiClient
from app.ai.llm_calls import SENT_STATUSES, InMemorySink, JsonlSink
from app.ai.llm_config import REPO_ROOT, GeminiSettings
from app.ai.llm_db_sink import CombinedSink
from app.ai.llm_policy import AttemptBudget, CircuitBreaker, GeminiUnavailable
from app.ai.pack_collect import build_pack_inputs, edges_of
from app.ai.pack_inputs import AlertInfo, IncidentInfo
from app.ai.prompting import (
    CONTENTS_PREFIX,
    PROMPT,
    PROMPT_VERSION,
    load_prompt,
    payload_problems,
)
from app.ai.rca_adapter import choose_baseline, to_rca_inputs
from app.ai.redaction import redact
from app.ai.schemas import InvestigationResult, cited_evidence_ids
from app.rca.anomaly import floor_minute
from app.rca.scoring import score_candidates
from app.rca.types import RcaResult
from app.telemetry.bundle import BundleTelemetrySource

DEV_RUNS = ("r-20261204-001",)
CALL_LIMITS = {"light": 6, "investigate": 1}
BUNDLE_DIR = REPO_ROOT / "eval" / "bundles"
OUT_ROOT = REPO_ROOT / ".local" / "devruns"
ITEM_CHARS = 100
REVIEW_COLUMN = "item says the claim? (filled by Claude, to be reviewed by TG)"
BLANK = "(to fill)"

# Seams for tests.
_load_settings: Callable[[], GeminiSettings] = GeminiSettings.from_env
_make_client: Callable[..., GeminiClient] = GeminiClient


class DevRunError(RuntimeError):
    pass


# ------------------------------------------------------------------ pipeline


def build(bundle: str) -> tuple[EvidencePack, RcaResult, datetime]:
    """The pack, scorer result and scoring start the investigator would get from this
    bundle."""
    if bundle not in DEV_RUNS:  # before any file is opened
        raise DevRunError(
            f"{bundle!r} is not a dev run; allowed: {', '.join(DEV_RUNS)}"
        )
    source = BundleTelemetrySource.from_file(BUNDLE_DIR / f"{bundle}.json.gz")
    first: dict[tuple[str, str], AlertInfo] = {}
    for a in sorted(source.prom_alerts(), key=lambda a: (a.active_at, a.name)):
        service = a.labels.get("service_name")
        first.setdefault(
            (a.name, service),
            AlertInfo(
                name=a.name,
                service=service,
                severity=a.labels.get("severity", "warning"),
                first_fired_at=a.active_at,
            ),
        )
    alerts = list(first.values())
    raw = investigator._collect(source, alerts)
    baseline = choose_baseline(raw, min(a.first_fired_at for a in alerts))
    edges = edges_of(raw)
    rca = score_candidates(to_rca_inputs(raw, baseline, edges))
    incident = IncidentInfo(
        incident_id="INC-0001",
        window_start=raw.window.start,
        window_end=raw.window.end,
        alerts=alerts,
    )
    pack = build_pack(build_pack_inputs(raw, rca, baseline, incident, edges))
    return pack, rca, baseline.scoring_start


def render_prompt(version: str, pack: EvidencePack) -> tuple[str, str]:
    path = PROMPT.with_name(f"{version}.md")
    if not path.is_file():
        raise DevRunError(f"no prompt file {path.name}")
    system = load_prompt(path)
    contents = CONTENTS_PREFIX + pack.canonical_json
    fatal = [
        p
        for p in payload_problems(system, contents)
        if p.startswith(("canary", "run ID"))
    ]
    if fatal:
        raise DevRunError("redaction check failed; nothing sent")
    return system, contents


# ------------------------------------------------------------------ call ledger


def read_ledger(out_root: Path) -> dict[str, int]:
    path = out_root / "ledger.json"
    counts = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return {role: counts.get(role, 0) for role in CALL_LIMITS}


def _write_ledger(out_root: Path, counts: dict[str, int]) -> None:
    out_root.mkdir(parents=True, exist_ok=True)
    (out_root / "ledger.json").write_text(json.dumps(counts), encoding="utf-8")


def ledger_line(out_root: Path) -> str:
    counts = read_ledger(out_root)
    return "calls used: " + ", ".join(
        f"{role} {counts[role]}/{limit}" for role, limit in CALL_LIMITS.items()
    )


# ------------------------------------------------------------------ citations.md


def _cell(text: Any) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def describe(item: dict[str, Any]) -> str:
    """What the item is, redacted, at most ITEM_CHARS characters."""
    text = item["summary"]
    data = item.get("data") or {}
    if item["type"] == "metric":
        base, window = data.get("baseline", {}), data.get("window", {})
        text += f": mean {base.get('mean')} -> {window.get('mean')}, max {window.get('max')}"
    elif item["type"] == "version_split":
        text = "5xx ratio by version: " + ", ".join(
            f"{v} {s.get('ratio_5xx')} of {s.get('requests')}" for v, s in data.items()
        )
    text = redact(text).text
    return text if len(text) <= ITEM_CHARS else text[: ITEM_CHARS - 3] + "..."


def citation_rows(
    answer: InvestigationResult,
    verified: verifier.VerifiedResult,
    pack: dict[str, Any],
    scoring_start: datetime,
) -> list[dict[str, str]]:
    """One row per citation in the answer (invented and repeated ones too), per
    related change, and per citation the verifier added."""
    items = {i["id"]: i for i in pack["evidence"]}
    since = floor_minute(scoring_start)
    originals = sorted(answer.hypotheses, key=lambda h: h.rank)
    rows = []

    def row(rank: int, eid: str, role: str, claim: str, status: str) -> None:
        item = items.get(eid)
        onset = verifier._onset(item, since) if item else None
        rows.append(
            {
                "rank": str(rank),
                "evidence_id": eid,
                "role": role,
                "claim": claim,
                "exists": "yes" if item else "no",
                "type": item["type"] if item else "-",
                "service": (item.get("service") or "-") if item else "-",
                "onset": onset.strftime("%H:%M:%S") if onset else "none",
                "item": describe(item) if item else "-",
                "review": BLANK if item else "no: the item does not exist",
                "status": status,
            }
        )

    for said, checked in zip(originals, verified.hypotheses, strict=True):
        status = {
            (c.evidence_id, c.relation): c.verification for c in checked.citations
        }
        for relation, cites in (
            ("supports", said.supporting_evidence),
            ("contradicts", said.contradicting_evidence),
        ):
            for c in cites:
                row(
                    checked.rank,
                    c.evidence_id,
                    relation,
                    redact(c.claim).text,
                    status.get((c.evidence_id, relation), "dropped (hallucinated)"),
                )
        for eid in said.related_change_ids:
            kept = eid in checked.related_change_ids
            row(
                checked.rank,
                eid,
                "related_change",
                "(no claim)",
                "kept" if kept else "dropped",
            )
        for c in checked.citations:
            if c.source == "verifier":
                row(
                    checked.rank,
                    c.evidence_id,
                    f"{c.relation} (added by verifier)",
                    c.claim,
                    c.verification,
                )
    # IDs written inside prose are citations too: one row per (field, ID).
    prose = [
        (checked.rank, f"in {name} text", getattr(said, name))
        for said, checked in zip(originals, verified.hypotheses, strict=True)
        for name in ("mechanism", "causality_note")
    ]
    prose += [
        ("-", f"in reason for {c.evidence_id}", c.reason)
        for c in answer.considered_changes
    ]
    for rank, role, text in prose:
        # A verdict reason belongs to no hypothesis: any citation list counts.
        listed = {
            r["evidence_id"]
            for r in rows
            if r["role"] in ("supports", "contradicts")
            and (rank == "-" or r["rank"] == str(rank))
        }
        for eid in dict.fromkeys(verifier.ID_IN_TEXT.findall(text)):
            status = "text only, not in a citation list"
            if eid in listed:
                status = "text; also listed"
            if eid not in items:
                status = "removed from text (hallucinated)"
            row(rank, eid, role, "(statement in text)", status)
    return rows


_COLUMNS = (
    ("rank", "rank"),
    ("evidence_id", "evidence_id"),
    ("role", "role"),
    ("claim", "claim"),
    ("exists", "V1 exists"),
    ("type", "type"),
    ("service", "service"),
    ("onset", "onset"),
    ("item", "what the item is"),
    ("review", REVIEW_COLUMN),
    ("status", "verifier status"),
)


def citations_markdown(
    answer: InvestigationResult,
    verified: verifier.VerifiedResult,
    pack: dict[str, Any],
    title: str,
    scoring_start: datetime,
) -> str:
    clean = verified.result
    lines = [f"# Citations: {title}", ""]
    lines.append("| " + " | ".join(name for _, name in _COLUMNS) + " |")
    lines.append("|" + "---|" * len(_COLUMNS))
    for r in citation_rows(answer, verified, pack, scoring_start):
        lines.append("| " + " | ".join(_cell(r[key]) for key, _ in _COLUMNS) + " |")

    lines += ["", "## Hypotheses"]
    for h, said in zip(verified.hypotheses, clean.hypotheses, strict=True):
        c = h.confidence
        lines += [
            "",
            f"### Rank {h.rank}: {h.suspected_service} / {h.fault_category}",
            f"- status: {h.status}"
            + (f" ({h.status_reason})" if h.status_reason else ""),
            f"- confidence: {c.score} {c.level} {c.as_dict()['breakdown']}",
            "- rules: "
            + "; ".join(f"{r.rule} {r.passed} ({r.detail})" for r in h.rules),
            f"- mechanism: {_cell(said.mechanism)}",
            f"- causality_note: {_cell(said.causality_note)}",
            f"- confirm_by: {_cell(said.confirm_by)}",
            f"- missing_evidence: {list(said.missing_evidence)}",
        ]
        if h.action:
            lines.append(
                f"- action: {h.action.action_id} on {h.action.target}: "
                f"{h.action.status} {h.action.reason or ''}"
            )
    lines += ["", "## Considered changes"]
    lines += [
        f"- {c.evidence_id}: {c.verdict}"
        f"{'' if c.assessed else ' (not assessed)'}: {_cell(c.reason)}"
        for c in verified.considered_changes
    ] or ["- none in the pack"]
    dropped = cited_evidence_ids(answer) - {i["id"] for i in pack["evidence"]}
    lines += [
        "",
        "## Answer",
        f"- summary: {_cell(clean.summary)}",
        f"- symptom_services: {list(clean.symptom_services)}",
        f"- uncertainty: {_cell(clean.uncertainty)}",
        f"- recommended_next_step: {_cell(clean.recommended_next_step)}",
        f"- data_gaps: {list(clean.data_gaps)}",
        f"- evidence_requests: {[e.model_dump() for e in clean.evidence_requests]}",
        "",
        "## Counts",
        f"- hallucinated_dropped: {verified.hallucinated_dropped}",
        f"- citations_dropped (dropped_unique): {len(dropped)}",
        f"- misplaced_ids: {list(verified.misplaced_ids)}",
        "",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------ run


def _dump(path: Path, value: Any) -> None:
    def default(obj: Any) -> Any:
        if isinstance(obj, BaseModel):
            return obj.model_dump(mode="json")
        raise TypeError(type(obj).__name__)

    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False, default=default) + "\n",
        encoding="utf-8",
    )


def _out_dir(out_root: Path, now: datetime, version: str, model: str) -> Path:
    name = f"{now.strftime('%Y%m%dT%H%M%SZ')}-{version}-{model}"
    path, n = out_root / name, 1
    while path.exists():
        n += 1
        path = out_root / f"{name}-{n}"
    path.mkdir(parents=True)
    return path


def run(
    bundle: str,
    *,
    role: str = "light",
    prompt_version: str = PROMPT_VERSION,
    no_gemini: bool = False,
    out_root: Path = OUT_ROOT,
) -> Path:
    if role not in CALL_LIMITS:
        raise DevRunError("model must be light or investigate")
    pack, rca, scoring_start = build(bundle)
    system, contents = render_prompt(prompt_version, pack)

    config = None
    if not no_gemini:
        if os.environ.get("RT_ENV") == "test" and _make_client is GeminiClient:
            raise DevRunError("real Gemini calls are off when RT_ENV=test")
        if read_ledger(out_root)[role] >= CALL_LIMITS[role]:
            raise DevRunError(
                f"{role} call limit reached ({CALL_LIMITS[role]}); ask before more"
            )
        config = _load_settings()
    model = "none" if config is None else config.model_for(role)

    out = _out_dir(out_root, datetime.now(UTC), prompt_version, model)
    (out / "pack.json").write_text(pack.canonical_json, encoding="utf-8")
    meta: dict[str, Any] = {
        "bundle": bundle,
        "prompt_version": prompt_version,
        "system_sha256": hashlib.sha256(system.encode()).hexdigest(),
        "rendered_sha256": hashlib.sha256(f"{system}\n{contents}".encode()).hexdigest(),
        "role": role,
        "model": model,
        "pack_estimated_tokens": pack.tokens["total"],
        "contents_bytes": len(contents.encode()),
        "pack_trimmed": pack.trimmed,
        "pack_capped": pack.capped,
        "calls": [],
    }
    if config is None:
        _dump(out / "prompt_meta.json", meta)
        return out

    records = InMemorySink()
    client = _make_client(
        config,
        sink=CombinedSink(JsonlSink(config.call_log_path), records),
        breaker=CircuitBreaker(),
    )
    counts = read_ledger(out_root)
    counts[role] += 1  # counted before sending, so a crash cannot hide a call
    _write_ledger(out_root, counts)
    answer = error = None
    try:
        answer = client.generate(
            role=role,
            system_instruction=system,
            contents=contents,
            budget=AttemptBudget(1, use_demo_reserve=False),
            purpose="investigate",
            investigation_id=f"devrun-{out.name}"[:64],
            response_model=InvestigationResult,
        )
    except GeminiUnavailable as err:
        error = investigator.degraded_reason(err)
    finally:
        sent = [c for c in records.calls if c.status in SENT_STATUSES]
        if records.calls and not sent:  # blocked before sending
            counts[role] -= 1
            _write_ledger(out_root, counts)
        meta["calls"] = [
            {
                "status": c.status,
                "http_code": c.http_code,
                "attempt": c.attempt,
                "latency_ms": c.latency_ms,
                "input_tokens": c.input_tokens,
                "output_tokens": c.output_tokens,
                "thinking_tokens": c.thinking_tokens,
                "est_cost_usd": c.est_cost_usd,
            }
            for c in records.calls
        ]
        meta["attempts"] = len(sent)
        _dump(out / "prompt_meta.json", meta)

    if answer is None:
        _dump(out / "response.json", {"error": error})
        return out
    verified = verifier.verify(answer, pack, rca, scoring_start=scoring_start)
    _dump(out / "response.json", answer)
    _dump(out / "verified.json", asdict(verified))
    title = f"{bundle}, {prompt_version}, {model}"
    (out / "citations.md").write_text(
        citations_markdown(answer, verified, pack.pack, title, scoring_start),
        encoding="utf-8",
    )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dev run of the investigation.")
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--model", choices=sorted(CALL_LIMITS), default="light")
    parser.add_argument("--prompt", default=PROMPT_VERSION)
    parser.add_argument("--no-gemini", action="store_true")
    args = parser.parse_args(argv)
    try:
        out = run(
            args.bundle,
            role=args.model,
            prompt_version=args.prompt,
            no_gemini=args.no_gemini,
        )
    except DevRunError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    meta = json.loads((out / "prompt_meta.json").read_text(encoding="utf-8"))
    print(f"wrote {out}")
    for call in meta["calls"]:
        print("call:", call)
    print(ledger_line(OUT_ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
