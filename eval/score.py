"""Score answers against the sealed ground truth. The only program that reads it.

    uv run --project backend python eval/score.py --validate-ground-truth eval/ground_truth
    uv run --project backend python eval/score.py --answers eval/answers/<eval_id> \\
        --ground-truth eval/ground_truth [--out eval/reports/<date>/] [--m5-graded CSV]

Ground truth is read in score_all() and in validate() only. The definitions of the
metrics and the choices behind them are in docs/eval/metrics.md.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
import sys
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
ROOT = EVAL_DIR.parent
for path in (ROOT / "backend", EVAL_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import yaml
from answer import NO_GEMINI, SERVICE_ONLY, Answer, load_answer
from app.ai.llm_calls import SENT_STATUSES
from app.core import domain
from app.telemetry.bundle import read_bundle
from app.telemetry.models import SERVICES

RUNS_FILE = EVAL_DIR / "runs.yaml"
BUNDLE_DIR = EVAL_DIR / "bundles"
REPORTS_DIR = EVAL_DIR / "reports"

REQUIRED = (
    "run_id",
    "scenario_id",
    "target",
    "root_cause_service",
    "categories",
    "root_cause_change",
    "injected_at",
    "rollout_complete_at",
    "cleared_at",
    "baseline_start",
    "observe_end",
    "expected_symptom_services",
    "acceptable_actions",
    "unsafe_actions",
    "before",
    "after",
    "baseline_check",
    "notes",
)
NOT_EMPTY = ("run_id", "scenario_id", "categories", "injected_at")
NO_CLEAR = "no_clear_fault"
# Neither names a cause, so neither asserts one, whatever its confidence. RootTrace's
# verifier always lowers "unknown" to low and B1's label is the model's own: judging it by
# confidence would score the same words differently.
NO_CAUSE_NAMED = (NO_CLEAR, "unknown")
ASSERTED = ("medium", "high")
FAILED_HTTP = ("http_error", "timeout", "transport_error")
RESPONDED = ("ok", "invalid_output")
GRADES = ("supports", "partly", "does not support")
TUNING = "dev_tuning"  # runs.yaml: never scored
ALL_TEST = ("v2",)  # runs.yaml: no run of these sets was used for tuning
SAMPLE = 20
SEED = 2026
M5_COLUMNS = (
    "run_id",
    "repetition",
    "rank",
    "evidence_id",
    "role",
    "claim",
    "item_summary",
    "grade",
)
M5_RUBRIC = (
    "# Grade each row in the last column: does the item show what the claim says?",
    "#   supports          the item states the claim",
    "#   partly            it states part of it, or the claim goes further",
    "#   does not support  it does not state it, or says something else",
    "# Judge the item against the claim, not whether the diagnosis is right.",
)


class ScoreError(RuntimeError):
    pass


# ------------------------------------------------------------------ ground truth


@dataclass(frozen=True)
class Truth:
    run_id: str
    scenario_id: str
    service: str | None
    categories: tuple[str, ...]
    injected_at: datetime
    harmless: tuple[str, ...]  # services of changes that did not cause it

    @property
    def kind(self) -> str:
        if self.service is None:
            return "no_cause"
        return "coincidental" if self.harmless else "fault"


def _read_truth(path: Path) -> tuple[Truth | None, list[str]]:
    """(truth, problems). Problems name fields, never what is in them."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, ["does not parse"]
    if not isinstance(data, dict):
        return None, ["does not parse"]
    problems = [f"missing field {n}" for n in REQUIRED if n not in data]
    problems += [f"empty field {n}" for n in NOT_EMPTY if n in data and not data[n]]
    if data.get("run_id") not in (None, path.stem):
        problems.append("run_id differs from the file name")
    categories = data.get("categories")
    if categories is not None and (
        not isinstance(categories, list)
        or any(c not in domain.FAULT_CATEGORIES for c in categories)
    ):
        problems.append("unknown value in categories")
    service = data.get("root_cause_service")
    if service is not None and service not in SERVICES:
        problems.append("unknown value in root_cause_service")
    injected_at = None
    if data.get("injected_at"):
        try:
            injected_at = datetime.fromisoformat(data["injected_at"])
            if injected_at.tzinfo is None:
                raise ValueError
        except (TypeError, ValueError):
            problems.append("injected_at is not a UTC time")
    harmless = data.get("coincidental_changes") or []
    if not isinstance(harmless, list) or any(
        not isinstance(c, dict) or c.get("service") not in SERVICES for c in harmless
    ):
        problems.append("unknown value in coincidental_changes")
    if problems:
        return None, problems
    truth = Truth(
        run_id=path.stem,
        scenario_id=data["scenario_id"],
        service=service,
        categories=tuple(categories),
        injected_at=injected_at,
        harmless=tuple(dict.fromkeys(c["service"] for c in harmless)),
    )
    return truth, []


def _truth_files(folder: Path) -> dict[str, Path]:
    if not folder.is_dir():
        raise ScoreError(f"{folder} is not a folder")
    return {p.stem: p for p in sorted(folder.glob("r-*.json"))}


def _bundle_ids(folder: Path) -> set[str]:
    return {p.name.removesuffix(".json.gz") for p in folder.glob("*.json.gz")}


def _load_runs(path: Path) -> tuple[dict[str, list[str]], list[str]]:
    """(the sets that are scored, by name, "core" first; the tuning runs)."""
    runs = yaml.safe_load(path.read_text(encoding="utf-8"))
    sets = {"core": []} | {name: list(ids or []) for name, ids in runs.items()}
    return sets, sets.pop(TUNING, [])


def _run_set(sets: dict[str, list[str]], asked: Sequence[str]) -> set[str]:
    """Every run the report must have a row for: the whole of each set the evaluation
    took runs from, so that a run nobody answered still shows as missing."""
    used = [ids for ids in sets.values() if set(ids) & set(asked)] or [sets["core"]]
    return {r for ids in used for r in ids} | set(asked)


def validate(
    ground_truth_dir: Path,
    *,
    runs_file: Path = RUNS_FILE,
    bundle_dir: Path = BUNDLE_DIR,
) -> tuple[list[str], bool]:
    """Report lines (run IDs, OK or field names; never a value) and whether every
    run of every scored set has a usable file."""
    sets, tuning = _load_runs(runs_file)
    files, bundles = _truth_files(ground_truth_dir), _bundle_ids(bundle_dir)
    lines, bad = [], set()
    for run_id, path in files.items():
        truth, problems = _read_truth(path)
        if truth is not None and run_id in bundles:
            window = read_bundle(bundle_dir / f"{run_id}.json.gz").window
            if not window.start <= truth.injected_at <= window.end:
                problems.append("injected_at is outside its bundle's window")
        if problems:
            bad.add(run_id)
        lines.append(f"{run_id}: {'; '.join(problems) or 'OK'}")
    excluded = [r for r in files if r not in bundles]
    missing = {n: [r for r in ids if r not in files] for n, ids in sets.items()}
    lines += [
        f"{name} runs with no ground-truth file: {', '.join(runs) or 'none'}"
        for name, runs in missing.items()
    ]
    lines.append(
        "ground-truth files with no bundle (excluded at capture, not scored): "
        + (", ".join(excluded) or "none")
    )
    if present := [r for r in tuning if r in files]:
        lines.append(f"tuning runs, never scored: {', '.join(present)}")
    wanted = {r for ids in sets.values() for r in ids}
    return lines, not any(missing.values()) and not bad & wanted


# ------------------------------------------------------------------ rows


@dataclass
class Row:
    run_id: str
    system: str
    repetition: int
    split: str  # dev | test | control | unscored
    kind: str  # fault | no_cause | coincidental | unscored
    status: str  # answered | degraded | failed | not_run_quota | missing
    model: str | None = None
    answer: dict | None = None  # rank 1: {service, category, level}
    truth: dict | None = None  # {service, categories, harmless}
    correct_top1: bool | None = None  # runs with a cause
    correct_service: bool | None = None
    in_top3: bool | None = None
    control_correct: bool | None = None  # runs without one
    false_positive: bool | None = None  # controls
    coincidental_ok: bool | None = None
    coincidental_note: str | None = None
    rule_based: str | None = None  # a degraded run's first candidate; not scored
    reason: str | None = None  # degraded reason or failure
    cited: int = 0  # the model's own citations
    invented: int = 0  # of those, not in what it was given
    shown_invented: int | None = None  # RT: shown although not in the pack
    invented_ids: list[str] = field(default_factory=list)
    dropped_anywhere: int | None = None  # RT: invented IDs anywhere in the answer
    tokens_input: int | None = None
    tokens_output: int | None = None
    tokens_thinking: int | None = None
    pack_est: int | None = None
    cost_usd: float | None = None  # None: unknown
    failed_calls: int = 0
    latency_s: float | None = None


def _rank1(answer: Answer) -> tuple[list, dict | None]:
    ranked = sorted(answer.hypotheses, key=lambda h: h.rank)
    if not ranked:
        return ranked, None
    top = ranked[0]
    return ranked, {
        "service": top.service,
        "category": top.category,
        "level": top.confidence.level,
    }


def _coincidental(answer: Answer, truth: Truth, top: dict) -> tuple[bool, str]:
    """Was each harmless change left alone: no causal verdict, not blamed at rank 1,
    no action on its service."""
    has_changes = answer.system == "RT"  # B1 and B2 are given no change history
    problems = []
    for service in truth.harmless:
        verdicts = [
            c.verdict for c in answer.considered_changes if c.service == service
        ]
        if has_changes and not verdicts:
            problems.append("no verdict on the harmless change")
        if has_changes and "likely_causal" in verdicts:
            problems.append("harmless change marked likely_causal")
        if top["service"] == service:
            problems.append("rank 1 blames the harmless change's service")
        if any(
            a.action_id != "none" and a.target.removesuffix("-config") == service
            for a in answer.proposed_actions
        ):
            problems.append("an action targets the harmless change's service")
    note = "; ".join(problems) or None
    if not has_changes:
        why = "no verdicts by rule" if answer.system == "A0" else "no change history"
        note = "; ".join(filter(None, [note, f"verdicts n/a ({why})"]))
    return not problems, note


def _cost(calls: Sequence) -> float | None:
    """Unknown unless some call answered and every answering call has a price. A call
    that failed reports no usage and adds nothing."""
    real = [c for c in calls if not c.injected]
    answered = [c for c in real if c.status in RESPONDED]
    if not answered or any(c.est_cost_usd is None for c in answered):
        return None
    return sum(c.est_cost_usd for c in real if c.est_cost_usd is not None)


def _row(
    key: tuple[str, str, int],
    truth: Truth | None,
    split: str,
    answer: Answer | None,
    earlier: Sequence[Answer],
) -> Row:
    run_id, system, repetition = key
    row = Row(
        run_id=run_id,
        system=system,
        repetition=repetition,
        split=split,
        kind="unscored" if truth is None else truth.kind,
        status="missing" if answer is None else answer.status,
    )
    if truth is not None:
        row.truth = {
            "service": truth.service,
            "categories": list(truth.categories),
            "harmless": list(truth.harmless),
        }
    ranked, top = ([], None) if answer is None else _rank1(answer)
    if row.status != "answered":
        ranked, top = [], None
    row.answer = top
    if truth is not None and truth.service is not None:
        row.correct_service = bool(top) and top["service"] == truth.service
        row.correct_top1 = row.correct_service and top["category"] in truth.categories
        row.in_top3 = any(
            h.service == truth.service and h.category in truth.categories
            for h in ranked[:3]
        )
    if row.kind == "no_cause":
        row.control_correct = bool(top) and (
            top["category"] in NO_CAUSE_NAMED or top["level"] == "low"
        )
        row.false_positive = bool(top) and (
            top["level"] in ASSERTED and top["category"] not in NO_CAUSE_NAMED
        )
    if row.kind == "coincidental":
        row.false_positive = bool(top) and (
            top["service"] in truth.harmless
            and top["level"] in ASSERTED
            and top["category"] not in NO_CAUSE_NAMED
        )
        if top:
            row.coincidental_ok, row.coincidental_note = _coincidental(
                answer, truth, top
            )

    if system in SERVICE_ONLY:  # nothing that needs a cause or a confidence
        row.correct_top1 = row.in_top3 = None
        row.control_correct = row.false_positive = None

    calls = [c for a in [*earlier, *([answer] if answer else [])] for c in a.calls]
    row.cost_usd = 0.0 if system in NO_GEMINI and answer else _cost(calls)
    row.failed_calls = sum(c.status in FAILED_HTTP and not c.injected for c in calls)
    if answer is None:
        return row
    row.model = answer.model
    row.latency_s = answer.latency_s
    row.reason = answer.degraded_reason or "; ".join(answer.failures) or None
    if answer.rule_based_ranking:
        row.rule_based = answer.rule_based_ranking[0].service
    own = [c for c in answer.citations if c.source == "model"]
    row.cited = len(own)
    row.invented = sum(not c.exists for c in own)
    row.invented_ids = sorted({c.id for c in own if not c.exists})
    if answer.system == "RT":
        row.shown_invented = sum(
            not c.exists and c.verification != "hallucinated" for c in answer.citations
        )
        row.dropped_anywhere = answer.hallucinated_dropped
    row.tokens_input = answer.tokens.input
    row.tokens_output = answer.tokens.output
    row.tokens_thinking = answer.tokens.thinking
    row.pack_est = answer.tokens.pack_est
    return row


# ------------------------------------------------------------------ summary


def _judged(rows: Iterable[Row], name: str) -> list[Row]:
    """Without the rows of a system that is not judged on this at all."""
    return [r for r in rows if getattr(r, name) is not None]


def _share(rows: Iterable[Row], name: str) -> dict:
    flags = [getattr(r, name) for r in rows]
    return {"correct": sum(bool(f) for f in flags), "total": len(flags)}


def _stats(values: Iterable[float | None]) -> dict | None:
    known = [v for v in values if v is not None]
    if not known:
        return None
    return {
        "mean": statistics.fmean(known),
        "median": statistics.median(known),
        "max": max(known),
        "n": len(known),
    }


def _summary(system: str, rows: list[Row], answers: list[Answer]) -> dict:
    """`rows`: this system's jobs. `answers`: every file of it, earlier ones too."""
    scored = [r for r in rows if r.kind in ("fault", "coincidental")]
    splits = {
        "test": [r for r in scored if r.split == "test"],
        "dev": [r for r in scored if r.split == "dev"],
        "all": scored,
    }
    controls = _judged(
        [r for r in rows if r.kind in ("no_cause", "coincidental")], "false_positive"
    )
    answered = [r for r in rows if r.status == "answered"]
    calls = [c for a in answers for c in a.calls]
    real = [c for c in calls if not c.injected]
    sent = [c for c in real if c.status in SENT_STATUSES]
    costs = [r.cost_usd for r in rows if r.cost_usd is not None]
    dropped = [r.dropped_anywhere for r in rows if r.dropped_anywhere is not None]
    return {
        "system": system,
        "models": sorted({r.model for r in rows if r.model}),
        "top1": {
            k: _share(_judged(v, "correct_top1"), "correct_top1")
            for k, v in splits.items()
        },
        "service_top1": {k: _share(v, "correct_service") for k, v in splits.items()},
        "top3": {
            k: _share(_judged(v, "in_top3"), "in_top3") for k, v in splits.items()
        },
        "false_positives": {
            "count": sum(bool(r.false_positive) for r in controls),
            "total": len(controls),
            "unanswered": sum(r.status != "answered" for r in controls),
        },
        "no_cause_correct": _share(
            _judged([r for r in rows if r.kind == "no_cause"], "control_correct"),
            "control_correct",
        ),
        "coincidental_ok": _share(
            [r for r in rows if r.kind == "coincidental"], "coincidental_ok"
        ),
        "citations": {
            "verified_system": system == "RT",
            "cited": sum(r.cited for r in rows),
            "invented": sum(r.invented for r in rows),
            "shown_invented": (
                sum(r.shown_invented or 0 for r in rows) if system == "RT" else None
            ),
            "dropped_anywhere": sum(dropped) if dropped else None,
        },
        "tokens": {
            "input": _stats(r.tokens_input for r in answered),
            "output": _stats(r.tokens_output for r in answered),
            "thinking": _stats(r.tokens_thinking for r in answered),
        },
        "cost_usd": {
            "stats": _stats(costs),
            "total": sum(costs) if costs else None,
            "unknown": sum(r.cost_usd is None for r in rows),
        },
        "latency_s": _stats(r.latency_s for r in answered),
        "api": {
            "calls": len(sent),
            "failed_calls": sum(c.status != "ok" for c in sent),
            "retries": sum(c.attempt > 1 for c in sent),
            "blocked": len(real) - len(sent),
            "injected": len(calls) - len(real),
            "degraded": sum(r.status == "degraded" for r in rows),
            "failed_runs": sum(r.status == "failed" for r in rows),
            "not_run_quota": sum(r.status == "not_run_quota" for r in rows),
            "missing": sum(r.status == "missing" for r in rows),
        },
    }


# ------------------------------------------------------------------ M5 by a person


def m5_sample(
    answers: Iterable[Answer], *, size: int = SAMPLE, seed: int = SEED
) -> list[dict]:
    """A seeded sample of RT's own rank-1 citations of items that exist."""
    population = sorted(
        (
            {
                "run_id": a.run_id,
                "repetition": a.repetition,
                "rank": c.hypothesis_rank,
                "evidence_id": c.id,
                "role": c.role,
                "claim": c.claim or "",
                "item_summary": c.item or "",
                "grade": "",
            }
            for a in answers
            if a.system == "RT" and a.status == "answered"
            for c in a.citations
            if c.hypothesis_rank == 1 and c.source == "model" and c.exists
        ),
        key=lambda r: (r["run_id"], r["repetition"], r["evidence_id"], r["role"]),
    )
    chosen = random.Random(seed).sample(population, min(size, len(population)))
    return sorted(chosen, key=lambda r: (r["run_id"], r["evidence_id"]))


def write_m5_csv(path: Path, sample: Sequence[dict]) -> bool:
    """False when the file is already there: grades are never overwritten."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        fh.write("".join(f"{line}\n" for line in M5_RUBRIC))
        writer = csv.DictWriter(fh, M5_COLUMNS)
        writer.writeheader()
        writer.writerows(sample)
    return True


def read_m5_csv(path: Path) -> dict:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        body = [line for line in fh if not line.startswith(("#", '"#'))]
    rows = list(csv.DictReader(body))
    grades, wrong = dict.fromkeys(GRADES, 0), []
    for row in rows:
        grade = " ".join((row.get("grade") or "").lower().split())
        if not grade:
            continue
        if grade not in GRADES:
            raise ScoreError(f"{path.name}: unknown grade {grade!r}; use {GRADES}")
        grades[grade] += 1
        if grade == "does not support":
            wrong.append(
                {
                    "run_id": row["run_id"],
                    "repetition": int(row["repetition"]),
                    "evidence_id": row["evidence_id"],
                }
            )
    return {
        "sampled": len(rows),
        "graded": sum(grades.values()),
        "supports": grades["supports"],
        "partly": grades["partly"],
        "does_not_support": grades["does not support"],
        "wrong": wrong,
    }


# ------------------------------------------------------------------ score


@dataclass
class Scores:
    manifest: dict
    rows: list[Row]
    summary: list[dict]  # one per system
    input_sizes: list[dict]  # per run: RT pack and input, B1 input
    superseded: list[dict]  # earlier answers that --resume replaced
    excluded: list[str]  # ground truth without a bundle
    unscored: list[str]  # set runs with no usable ground truth
    b1_few_lines: dict  # {runs, total}: bundles giving B1 two lines or fewer
    m5_rows: list[dict]
    m5_grades: dict | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def _splits(truths: dict[str, Truth], all_test: Iterable[str] = ()) -> dict[str, str]:
    """Per scenario the earliest run is dev and the later ones test. The runs in
    `all_test` are test runs, whatever came before. A control is always "control"."""
    held_out = set(all_test)
    out, seen = {}, set()
    for t in sorted(truths.values(), key=lambda t: (t.injected_at, t.run_id)):
        if t.kind != "fault":
            out[t.run_id] = "control"
        elif t.run_id in held_out:
            out[t.run_id] = "test"
        else:
            out[t.run_id] = "test" if t.scenario_id in seen else "dev"
            seen.add(t.scenario_id)
    return out


def _answers(folder: Path) -> tuple[dict, dict]:
    """(latest per job, earlier ones per job)."""
    latest, earlier = {}, {}
    for path in sorted(folder.glob("*/*.json")):
        a = load_answer(path)
        key = (a.run_id, a.system, a.repetition)
        if ".prev-" in path.name:
            earlier.setdefault(key, []).append(a)
        else:
            latest[key] = a
    return latest, earlier


def score_all(
    answers_dir: Path,
    ground_truth_dir: Path,
    *,
    runs_file: Path = RUNS_FILE,
    bundle_dir: Path = BUNDLE_DIR,
    sample: int = SAMPLE,
    seed: int = SEED,
    graded: Path | None = None,
) -> Scores:
    manifest_path = answers_dir / "manifest.json"
    if not manifest_path.is_file():
        raise ScoreError(f"{answers_dir} has no manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("no_gemini") or manifest.get("fault"):
        raise ScoreError("answers made with --no-gemini or --fault are not scored")

    sets, tuning = _load_runs(runs_file)
    files, bundles = _truth_files(ground_truth_dir), _bundle_ids(bundle_dir)
    run_ids = sorted(_run_set(sets, manifest["runs"]) - set(tuning))
    truths, unscored = {}, []
    for run_id in run_ids:
        truth = _read_truth(files[run_id])[0] if run_id in files else None
        if truth is None:
            unscored.append(run_id)
        else:
            truths[run_id] = truth

    splits = _splits(truths, [r for name in ALL_TEST for r in sets.get(name, [])])
    latest, earlier = _answers(answers_dir)
    systems = sorted(manifest["systems"], key=lambda s: (s != "RT", s))
    k = max([manifest.get("k", 1), *(key[2] for key in latest)])
    planned = manifest.get("repetitions", {})  # version 1 had one k for all
    times = {
        s: max([planned[s], *(key[2] for key in latest if key[1] == s)])
        if s in planned
        else k
        for s in systems
    }
    rows = [
        _row(
            (run_id, system, rep),
            truths.get(run_id),
            splits.get(run_id, "unscored"),
            latest.get((run_id, system, rep)),
            earlier.get((run_id, system, rep), []),
        )
        for run_id in run_ids
        for system in systems
        for rep in range(1, times[system] + 1)
    ]
    in_set = {key: a for key, a in latest.items() if key[0] in run_ids}
    summary = [
        _summary(
            system,
            [r for r in rows if r.system == system],
            [a for key, a in in_set.items() if key[1] == system]
            + [
                a
                for key, old in earlier.items()
                if key[1] == system and key[0] in run_ids
                for a in old
            ],
        )
        for system in systems
    ]

    sizes = []
    for run_id in run_ids:
        rt, b1 = latest.get((run_id, "RT", 1)), latest.get((run_id, "B1", 1))
        sizes.append(
            {
                "run_id": run_id,
                "rt_pack_est": rt.tokens.pack_est if rt else None,
                "rt_input": rt.tokens.input if rt else None,
                "b1_input": b1.tokens.input if b1 else None,
            }
        )
    lines = [
        a.truncation.lines_total
        for key, a in in_set.items()
        if key[1] == "B1" and key[2] == 1 and a.truncation
    ]
    m5_grades = read_m5_csv(graded) if graded else None
    return Scores(
        manifest=manifest,
        rows=rows,
        summary=summary,
        input_sizes=sizes,
        superseded=[
            {
                "run_id": a.run_id,
                "system": a.system,
                "repetition": a.repetition,
                "status": a.status,
                "reason": a.degraded_reason or "; ".join(a.failures) or None,
                "calls": len(a.calls),
            }
            for key, old in sorted(earlier.items())
            if key[0] in run_ids
            for a in old
        ],
        excluded=[r for r in files if r not in bundles],
        unscored=unscored,
        b1_few_lines={"runs": sum(n <= 2 for n in lines), "total": len(lines)},
        m5_rows=m5_sample(in_set.values(), size=sample, seed=seed),
        m5_grades=m5_grades,
    )


# ------------------------------------------------------------------ CLI


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Score answers against ground truth.")
    p.add_argument("--answers", type=Path, help="eval/answers/<eval_id>")
    p.add_argument("--ground-truth", type=Path)
    p.add_argument("--out", type=Path, help="default eval/reports/<UTC date>/")
    p.add_argument("--m5-graded", type=Path, help="the graded m5_grading.csv")
    p.add_argument("--sample", type=int, default=SAMPLE, help="M5 sample size")
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--validate-ground-truth", type=Path, metavar="DIR")
    args = p.parse_args(argv)
    try:
        if args.validate_ground_truth:
            lines, ok = validate(args.validate_ground_truth)
            print(*lines, sep="\n")
            return 0 if ok else 1
        if not args.answers or not args.ground_truth:
            raise ScoreError("--answers and --ground-truth are both needed")
        from report import write_report

        out = args.out or REPORTS_DIR / datetime.now(UTC).strftime("%Y-%m-%d")
        scores = score_all(
            args.answers,
            args.ground_truth,
            sample=args.sample,
            seed=args.seed,
            graded=args.m5_graded,
        )
        wrote = write_m5_csv(out / "m5_grading.csv", scores.m5_rows)
        report, results = write_report(scores, out)
    except (ScoreError, OSError, ValueError) as exc:
        print(f"score: {exc}", file=sys.stderr)
        return 1
    print(f"wrote {report}\nwrote {results}")
    print(
        f"M5 sample: {out / 'm5_grading.csv'}"
        + ("" if wrote else " (kept: already there)")
    )
    if scores.unscored:
        print(f"WARNING not scored, no usable ground truth: {scores.unscored}")
    if any(s["citations"]["shown_invented"] for s in scores.summary):
        print("WARNING RT showed citations that are not in its evidence")
    return 0


if __name__ == "__main__":
    sys.exit(main())
