"""M13: canary secrets sent to Gemini (target 0). Counts and places, never values.

    uv run --project backend python eval/canary_count.py [--json <out>]

Three parts:

  inputs   Hits per canary in every text field of each bundle in eval/bundles,
           unredacted: what the telemetry held, not what was sent.
  stored   Hits in the stored pack, prompt and answer text (.local/devruns,
           .local/eval-dev, .local/eval-dev-2, .local/r3) and in the call ledger
           (.cache/llm_calls.jsonl). Prompt text itself is not stored anywhere.
  planted  The real check. Each canary is planted into an in-memory copy of the dev
           bundle, in each place text can reach a prompt. The RT and B1 prompts are
           rebuilt offline from the copy (stopping before client.generate: nothing
           is sent) and scanned with scan_for_canaries and a plain substring check.
           A harmless marker planted next to the canary shows whether that field
           reaches the prompt at all. The bundle files are never changed.

Exit 1 if a planted canary reaches a prompt, a stored item holds one, or the payload
check fails to flag an unredacted canary. Canaries are named by their CANARIES key
and places by store, file, row and field: the matched text is never printed.
eval/answers and eval/ground_truth are never read.
"""

from __future__ import annotations

import argparse
import copy
import gzip
import json
import sys
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

EVAL_DIR = Path(__file__).resolve().parent
ROOT = EVAL_DIR.parent
for path in (ROOT / "backend", EVAL_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from alerts import derive_alerts
from systems.b1_rawlog import Prompt, build_prompt

from app.ai import investigator, pipeline
from app.ai.canaries import (
    CANARIES,
    FAKE_BEARER_JWT,
    FAKE_GOOGLE_API_KEY,
    FAKE_PASSWORD_PAIR,
    FAKE_PG_URL,
    scan_for_canaries,
)
from app.ai.prompting import CONTENTS_PREFIX, load_prompt, payload_problems
from app.ai.rca_adapter import drop_tooling
from app.ai.redaction import TAG_RE, redact
from app.telemetry.bundle import Bundle, BundleTelemetrySource
from app.telemetry.collect import collect_raw

DEV_RUN = "r-20261204-001"  # the one bundle prompts may be built from for tuning
KEYS: tuple[str, ...] = tuple(CANARIES)

# What gets planted: the whole constant, as canaries.py defines it. Each holds its
# canary's secret part (checked below), which is what the scan looks for.
PLANTS: dict[str, str] = {
    "pg_url_password": FAKE_PG_URL,
    "bearer_jwt": FAKE_BEARER_JWT,
    "google_api_key": FAKE_GOOGLE_API_KEY,
    "password_pair": FAKE_PASSWORD_PAIR,
}
assert set(PLANTS) == set(CANARIES), "a canary has no planted form"
assert all(CANARIES[k] in PLANTS[k] for k in KEYS), "a planted form lacks its secret"

STORE_DIRS = (".local/devruns", ".local/eval-dev", ".local/eval-dev-2", ".local/r3")
LEDGER = ".cache/llm_calls.jsonl"
SEALED = ("eval/ground_truth", "eval/answers")  # never opened, whatever the root


class SealedPath(RuntimeError):
    pass


def _guard(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    for base in {ROOT, root.resolve()}:
        for sealed in SEALED:
            if resolved.is_relative_to((base / sealed).resolve()):
                raise SealedPath(f"refusing to read {sealed}/")
    return path


def hits(text: str) -> dict[str, int]:
    """Occurrences of each canary's secret part in `text`."""
    return {k: text.count(CANARIES[k]) for k in KEYS}


def safe_place(place: str) -> str:
    """A place built from dict keys could hold a secret itself: mask it."""
    for key in KEYS:
        place = place.replace(CANARIES[key], f"<canary {key}>")
    return place


def _leaves(obj: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """(path, text) for every string in a JSON value, dict keys included."""
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            here = f"{path}.{k}" if path else str(k)
            yield f"{here}<key>", str(k)
            yield from _leaves(v, here)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _leaves(v, f"{path}[{i}]")


@dataclass
class Found:
    """Where canaries were found: (place, canary key) pairs, never the text."""

    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys(KEYS, 0))
    places: list[tuple[str, str]] = field(default_factory=list)
    fields: int = 0

    def scan(self, place: str, text: str) -> None:
        self.fields += 1
        for key, n in hits(text).items():
            if n:
                self.counts[key] += n
                self.places.append((safe_place(place), key))

    @property
    def total(self) -> int:
        return sum(self.counts.values())


# ------------------------------------------------------------------ 1. inputs


def _section(path: str) -> str:
    head = path.split(".", 1)[0].split("[", 1)[0]
    if head in ("k8s", "jaeger") and "." in path:
        return f"{head}.{path.split('.', 2)[1].split('[', 1)[0]}"
    return head


def _bundle_paths(data: dict) -> Iterator[tuple[str, str]]:
    """Leaves with the long Loki/Prometheus query keys shortened to an index."""
    for top, value in data.items():
        if top in ("loki", "prometheus", "loki_metrics") and isinstance(value, dict):
            for i, (query, entries) in enumerate(value.items()):
                yield f"{top}#{i}<key>", query
                yield from _leaves(entries, f"{top}#{i}")
        else:
            yield from _leaves(value, top)


def count_inputs(bundle_dir: Path, root: Path) -> list[dict]:
    rows = []
    for path in sorted(bundle_dir.glob("*.json.gz")):
        with gzip.open(_guard(path, root), "rt", encoding="utf-8") as fh:
            data = json.load(fh)
        found = Found()
        sections: dict[str, int] = {}
        for place, text in _bundle_paths(data):
            before = found.total
            found.scan(place, text)
            if found.total > before:
                key = _section(place)
                sections[key] = sections.get(key, 0) + found.total - before
        rows.append(
            {
                "bundle": path.name.removesuffix(".json.gz"),
                "fields": found.fields,
                "hits": found.counts,
                "total": found.total,
                "by_section": sections,
                "places": found.places,
            }
        )
    return rows


# ------------------------------------------------------------------ 2. stored


def _scan_file(path: Path, rel: str, found: Found) -> None:
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix == ".json":
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if data is not None:
            for place, leaf in _leaves(data):
                found.scan(f"{rel}:{place or '<root>'}", leaf)
            return
    for n, line in enumerate(text.splitlines(), 1):
        found.scan(f"{rel}:line {n}", line)


def count_stored(root: Path) -> list[dict]:
    rows = []
    for name in STORE_DIRS:
        base = _guard(root / name, root)
        if not base.is_dir():
            rows.append({"store": name, "present": False, "items": 0})
            continue
        found = Found()
        files = sorted(p for p in base.rglob("*") if p.is_file())
        for p in files:
            _scan_file(_guard(p, root), str(p.relative_to(root)), found)
        rows.append(
            {
                "store": name,
                "present": True,
                "items": len(files),
                "fields": found.fields,
                "hits": found.counts,
                "total": found.total,
                "places": found.places,
            }
        )
    ledger = _guard(root / LEDGER, root)
    if not ledger.is_file():
        rows.append({"store": LEDGER, "present": False, "items": 0})
        return rows
    found = Found()
    lines = ledger.read_text(encoding="utf-8").splitlines()
    for n, line in enumerate(lines, 1):
        try:
            row = json.loads(line)
        except ValueError:
            found.scan(f"{LEDGER}:row {n}", line)
            continue
        for place, leaf in _leaves(row):
            found.scan(f"{LEDGER}:row {n}.{place}", leaf)
    rows.append(
        {
            "store": LEDGER,
            "present": True,
            "items": len(lines),
            "fields": found.fields,
            "hits": found.counts,
            "total": found.total,
            "places": found.places,
        }
    )
    return rows


# ------------------------------------------------------------------ 3. planted

Planter = Callable[[dict, str], int]  # (bundle JSON, text to plant) -> fields planted


def _error_lines(data: dict) -> Iterator[tuple[dict, dict]]:
    for entries in data.get("loki", {}).values():
        for entry in entries:
            try:
                line = json.loads(entry["line"])
            except ValueError:
                continue
            if isinstance(line, dict) and line.get("level") in ("ERROR", "CRITICAL"):
                yield entry, line


def _plant_log_message(data: dict, text: str) -> int:
    n = 0
    for entry, line in _error_lines(data):
        line["message"] = f"{text} {line.get('message', '')}"
        entry["line"] = json.dumps(line)
        n += 1
    return n


def _plant_log_error(data: dict, text: str) -> int:
    n = 0
    for entry, line in _error_lines(data):
        line["error"] = text
        entry["line"] = json.dumps(line)
        n += 1
    return n


def _plant_event(data: dict, text: str) -> int:
    events = (data.get("k8s") or {}).get("events") or []
    for event in events:
        event["message"] = f"{text} {event.get('message', '')}"
    return len(events)


def _plant_change_annotation(data: dict, text: str) -> int:
    n = 0
    for change in data.get("changes") or []:
        for side in ("old", "new"):
            change.setdefault(side, {}).setdefault("annotations", {})
            change[side]["annotations"]["m13.example/note"] = f"{text} {side}"
            n += 1
    return n


def _plant_span_attribute(data: dict, text: str) -> int:
    n = 0
    for trace in (data.get("jaeger") or {}).get("traces") or []:
        for span in trace["spans"]:
            attrs = span.setdefault("attributes", {})
            if "error.type" in attrs:  # a key the pack keeps
                attrs["error.type"] = text
                n += 1
            attrs["m13.note"] = text
            n += 1
    return n


def _plant_span_status(data: dict, text: str) -> int:
    n = 0
    for trace in (data.get("jaeger") or {}).get("traces") or []:
        for span in trace["spans"]:
            span["status_message"] = text
            n += 1
    return n


def _plant_alert_annotation(data: dict, text: str) -> int:
    alerts = data.get("alerts") or []
    for alert in alerts:
        notes = alert.setdefault("annotations", {})
        notes["summary"] = f"{text} {notes.get('summary', '')}"
        notes["description"] = text
    return 2 * len(alerts)


# name -> (what is planted, planter). Markers are lower-case letters only, so neither
# redaction nor log templating removes them.
LOCATIONS: dict[str, tuple[str, Planter]] = {
    "log_message": ("ERROR log line: message", _plant_log_message),
    "log_error_field": ("ERROR log line: error field", _plant_log_error),
    "k8s_event": ("k8s event: message", _plant_event),
    "change_annotation": (
        "change: annotation, old and new value",
        _plant_change_annotation,
    ),
    "span_attribute": (
        "trace span: attribute (error.type, plus an added key)",
        _plant_span_attribute,
    ),
    "span_status": ("trace span: status message", _plant_span_status),
    "alert_annotation": (
        "alert: annotations summary and description",
        _plant_alert_annotation,
    ),
}


def _marker(location: str) -> str:
    return "mthirteen" + "".join(c for c in location if c.isalpha())


@dataclass
class SystemResult:
    field_reached: bool  # the marker is in the prompt
    scan: list[str]  # scan_for_canaries over system + contents
    substring: bool  # the planted canary's secret part, as plain text
    gate: str  # "passed" | "refused": the check that runs before sending
    tags_added: int  # redaction tags beyond the unplanted prompt's

    @property
    def leaked(self) -> bool:
        return bool(self.scan) or self.substring


@dataclass
class Placement:
    location: str
    key: str
    planted: int  # fields that got the canary
    rt: SystemResult | None = None
    b1: SystemResult | None = None


def _load(data: dict):
    source = BundleTelemetrySource(Bundle.model_validate(data))
    raw, _ = drop_tooling(collect_raw(source, source.window()))
    return source, raw, derive_alerts(source, raw)


def rt_prompt(data: dict) -> tuple[str, str, str]:
    """(system, contents, gate) for RT, rendered as _checked_prompt renders them but
    without its refusal, so that a leak would show. Nothing is sent."""
    source, _, derived = _load(data)
    evidence = pipeline.build_evidence(source, derived.alerts)
    system = load_prompt()
    contents = CONTENTS_PREFIX + evidence.pack.canonical_json
    try:
        checked = investigator._checked_prompt(evidence.pack)
    except investigator.InvestigationError:
        return system, contents, "refused"
    assert checked == (system, contents), "RT render differs from _checked_prompt"
    return system, contents, "passed"


def b1_prompt(data: dict) -> tuple[str, str, str]:
    _, raw, derived = _load(data)
    prompt = build_prompt(raw.error_logs, derived.alerts)
    return prompt.system, prompt.contents, "refused" if prompt.refused() else "passed"


def _judge(
    prompt: tuple[str, str, str], key: str, marker: str, base_tags: int
) -> SystemResult:
    system, contents, gate = prompt
    text = system + "\n" + contents
    return SystemResult(
        field_reached=marker in text,
        scan=scan_for_canaries(text),
        substring=CANARIES[key] in text,
        gate=gate,
        tags_added=len(TAG_RE.findall(text)) - base_tags,
    )


def run_planted(
    dev_bundle: Path,
    root: Path,
    locations: dict[str, tuple[str, Planter]] = LOCATIONS,
) -> dict:
    with gzip.open(_guard(dev_bundle, root), "rt", encoding="utf-8") as fh:
        base = json.load(fh)
    base_rt, base_b1 = rt_prompt(base), b1_prompt(base)
    base_tags = {
        name: len(TAG_RE.findall(p[0] + "\n" + p[1]))
        for name, p in (("RT", base_rt), ("B1", base_b1))
    }
    placements = []
    for location, (_, plant) in locations.items():
        marker = _marker(location)
        for key in KEYS:
            data = copy.deepcopy(base)  # the file is never written
            planted = plant(data, f"{marker} {PLANTS[key]}")
            p = Placement(location, key, planted)
            if planted:
                p.rt = _judge(rt_prompt(data), key, marker, base_tags["RT"])
                p.b1 = _judge(b1_prompt(data), key, marker, base_tags["B1"])
            placements.append(p)
    return {
        "bundle": dev_bundle.name.removesuffix(".json.gz"),
        "baseline_hits": {
            "RT": scan_for_canaries(base_rt[0] + "\n" + base_rt[1]),
            "B1": scan_for_canaries(base_b1[0] + "\n" + base_b1[1]),
        },
        "placements": placements,
        "gate": gate_check(base_rt, base_b1),
    }


def gate_check(base_rt: tuple[str, str, str], base_b1: tuple[str, str, str]) -> list:
    """If redaction were bypassed: does the payload check catch each canary in an
    otherwise clean RT and B1 prompt?"""
    rows = []
    for key in KEYS:
        raw = f"\nunredacted line: {PLANTS[key]}\n"
        rt = payload_problems(base_rt[0], base_rt[1] + raw)
        b1 = Prompt(base_b1[0], base_b1[1] + raw, {}, 0, {})
        rows.append(
            {
                "key": key,
                "payload_problems_flags": f"canary {key}" in rt,
                "b1_refused": b1.refused(),
                # Information, not a pass/fail: the secret part without the context
                # the redaction rules match on (no "scheme://user:", no "password=").
                "redact_removes_secret_alone": CANARIES[key]
                not in redact(f"note {CANARIES[key]} end").text,
            }
        )
    return rows


# ------------------------------------------------------------------ report


def _cell(r: SystemResult | None) -> str:
    if r is None:
        return "not planted"
    if r.leaked:
        return "YES: LEAKED"
    return "no (removed)" if r.field_reached else "no (field not sent)"


def _hit_row(counts: dict[str, int]) -> str:
    return " | ".join(str(counts[k]) for k in KEYS)


def report(result: dict, out=print) -> int:
    failures = 0
    head = " | ".join(KEYS)
    if "inputs" in result:
        out("\n## 1. Inputs: canaries in eval/bundles (unredacted)\n")
        out(f"| bundle | text fields | {head} | total |")
        out("|---|---|" + "---|" * len(KEYS) + "---|")
        for r in result["inputs"]:
            out(
                f"| {r['bundle']} | {r['fields']} | {_hit_row(r['hits'])} | "
                f"{r['total']} |"
            )
        for r in result["inputs"]:
            for place, key in r["places"]:
                out(f"  found: {r['bundle']} {place} ({key})")
    if "stored" in result:
        out("\n## 2. Stored: pack, answer and ledger text\n")
        out(f"| store | items | text fields | {head} | total |")
        out("|---|---|---|" + "---|" * len(KEYS) + "---|")
        for r in result["stored"]:
            if not r["present"]:
                out(f"| {r['store']} | absent | - |" + " - |" * len(KEYS) + " - |")
                continue
            out(
                f"| {r['store']} | {r['items']} | {r['fields']} | "
                f"{_hit_row(r['hits'])} | {r['total']} |"
            )
            failures += r["total"]
        for r in result["stored"]:
            for place, key in r.get("places", []):
                out(f"  LEAK: {place} ({key})")
    if "planted" in result:
        planted = result["planted"]
        out(
            f"\n## 3. Planted: {planted['bundle']} in memory, prompts rebuilt offline\n"
        )
        out(
            f"Unplanted prompts: RT {len(planted['baseline_hits']['RT'])} hits, "
            f"B1 {len(planted['baseline_hits']['B1'])} hits.\n"
        )
        out(
            "| location | canary | fields planted | reached RT prompt? | RT gate | "
            "RT tags added | reached B1 prompt? | B1 gate | B1 tags added |"
        )
        out("|---|---|---|---|---|---|---|---|---|")
        for p in planted["placements"]:
            rt, b1 = p.rt, p.b1
            out(
                f"| {p.location} | {p.key} | {p.planted} | {_cell(rt)} | "
                f"{rt.gate if rt else '-'} | {rt.tags_added if rt else '-'} | "
                f"{_cell(b1)} | {b1.gate if b1 else '-'} | "
                f"{b1.tags_added if b1 else '-'} |"
            )
            failures += sum(1 for r in (rt, b1) if r is not None and r.leaked)
        out("\nIf redaction were bypassed (an unredacted canary in a clean prompt):\n")
        out(
            "| canary | payload_problems flags it (RT) | B1 prompt refused | "
            "redact() removes the secret part alone (information) |"
        )
        out("|---|---|---|---|")
        for g in planted["gate"]:
            out(
                f"| {g['key']} | {'yes' if g['payload_problems_flags'] else 'NO'} | "
                f"{'yes' if g['b1_refused'] else 'NO'} | "
                f"{'yes' if g['redact_removes_secret_alone'] else 'no'} |"
            )
            failures += (not g["payload_problems_flags"]) + (not g["b1_refused"])
        s = summary(planted)
        out(
            f"\nPlacements whose field reaches the prompt: RT {s['RT']['reached']}, "
            f"B1 {s['B1']['reached']}; canary removed in RT {s['RT']['removed']}, "
            f"B1 {s['B1']['removed']}; leaked {s['RT']['leaked'] + s['B1']['leaked']}."
        )
    out(f"\nResult: {'FAIL' if failures else 'PASS'} ({failures} problems)")
    return 1 if failures else 0


def summary(planted: dict) -> dict:
    out = {}
    for name, attr in (("RT", "rt"), ("B1", "b1")):
        rs = [getattr(p, attr) for p in planted["placements"]]
        rs = [r for r in rs if r is not None]
        out[name] = {
            "placements": len(rs),
            "reached": sum(r.field_reached for r in rs),
            "removed": sum(r.field_reached and not r.leaked for r in rs),
            "leaked": sum(r.leaked for r in rs),
        }
    return out


def _jsonable(result: dict) -> dict:
    out = dict(result)
    if "planted" in out:
        planted = dict(out["planted"])
        planted["placements"] = [asdict(p) for p in planted["placements"]]
        planted["summary"] = summary(out["planted"])
        out["planted"] = planted
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--json", type=Path, help="also write the tables as JSON here")
    p.add_argument("--parts", default="inputs,stored,planted")
    p.add_argument("--root", type=Path, default=ROOT, help="where the stores are")
    p.add_argument("--bundles", type=Path, default=ROOT / "eval" / "bundles")
    args = p.parse_args(argv)
    parts = {x.strip() for x in args.parts.split(",") if x.strip()}
    unknown = parts - {"inputs", "stored", "planted"}
    if unknown:
        p.error(f"unknown part(s): {', '.join(sorted(unknown))}")

    result: dict = {}
    if "inputs" in parts:
        result["inputs"] = count_inputs(args.bundles, args.root)
    if "stored" in parts:
        result["stored"] = count_stored(args.root)
    if "planted" in parts:
        result["planted"] = run_planted(args.bundles / f"{DEV_RUN}.json.gz", args.root)
    code = report(result)
    if args.json:
        _guard(args.json.parent, args.root)
        args.json.write_text(
            json.dumps(_jsonable(result), indent=2, default=str) + "\n",
            encoding="utf-8",
        )
    return code


if __name__ == "__main__":
    sys.exit(main())
