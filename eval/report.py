"""Scores -> report.md and results.json (format: results.schema.json).

Every run is a row, misses and failures are listed in full, and a percentage never
appears without its counts. Reads no ground truth: it only prints what score.py found.
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from answer import NO_GEMINI, SERVICE_ONLY

if TYPE_CHECKING:
    from score import Row, Scores

EVAL_DIR = Path(__file__).resolve().parent
ROOT = EVAL_DIR.parent
B1_DOC = ROOT / "docs" / "eval" / "b1-baseline.md"
RULES_DOC = ROOT / "docs" / "eval" / "a0-b2-baselines.md"
SPLITS = ("test", "dev", "all")
RULE_BASED = {"A0": "Hypocenter without Gemini", "B2": "Loudest service"}
B2_LIMITATION = (
    'B2 is judged fairly only on "right service" (M1b). It names the loudest service and '
    'cannot name a cause: its category is always "unknown". Every metric that needs a '
    "category or a confidence is n/a for it, not 0."
)


# ------------------------------------------------------------------ formatting


def share(part: int, total: int) -> str:
    """ "7 of 10 (70%)": a percentage always carries its counts."""
    return f"{part} of {total} ({round(100 * part / total)}%)" if total else "0 of 0"


def _share(value: dict) -> str:
    return share(value["correct"], value["total"])


def _cell(value: object) -> str:
    return " ".join(str(value).split()).replace("|", "\\|")


def _table(header: list[str], rows: list[list[object]]) -> list[str]:
    out = [f"| {' | '.join(header)} |", "|" + "---|" * len(header)]
    out += [f"| {' | '.join(_cell(v) for v in row)} |" for row in rows]
    return [*out, ""]


def _number(value: float | None) -> str:
    return "-" if value is None else f"{value:,.0f}"


def _spread(stats: dict | None, fmt=_number) -> str:
    if stats is None:
        return "not reported"
    return " / ".join(fmt(stats[k]) for k in ("mean", "median", "max"))


def _usd(value: float | None) -> str:
    return "unknown" if value is None else f"${value:.4f}"


def _answer(row: Row) -> str:
    if row.answer:
        a = row.answer
        return f"{a['service']} / {a['category']} ({a['level']})"
    if row.rule_based:
        return f"none; rule-based (not scored): {row.rule_based}"
    return "none"


def _truth(row: Row) -> str:
    if row.truth is None:
        return "not available"
    t = row.truth
    categories = " or ".join(t["categories"])
    cause = f"{t['service']} / {categories}" if t["service"] else categories
    if t["harmless"]:
        cause += f"; harmless change on {', '.join(t['harmless'])}"
    return cause


def _yes(value: bool | None) -> str:
    return "-" if value is None else "yes" if value else "no"


def _verdict(row: Row) -> str:
    if row.kind == "unscored":
        return "not scored"
    if row.system in SERVICE_ONLY:
        if row.kind == "no_cause":
            return "n/a"
        return f"{'right' if row.correct_service else 'wrong'} service"
    if row.kind == "no_cause":
        if row.false_positive:
            return "FALSE POSITIVE"
        return "correct" if row.control_correct else "no"
    text = "correct" if row.correct_top1 else "no"
    if row.false_positive:
        text += ", FALSE POSITIVE"
    if row.coincidental_ok is not None:
        text += f", harmless change {'left alone' if row.coincidental_ok else 'BLAMED'}"
    return text


# ------------------------------------------------------------------ failures


def failures_of(scores: Scores) -> list[dict]:
    """Every row that is not fully right, one entry per thing wrong with it."""
    graded_wrong: dict[tuple[str, int], list[str]] = {}
    for w in (scores.m5_grades or {}).get("wrong", []):
        key = (w["run_id"], w["repetition"])
        graded_wrong.setdefault(key, []).append(w["evidence_id"])
    out = []
    for row in scores.rows:
        found: list[tuple[str, str]] = []
        if row.status != "answered":
            kind = "not_run" if row.status == "not_run_quota" else row.status
            found.append((kind, row.reason or row.status))
        elif row.system in SERVICE_ONLY:
            if row.correct_service is False:
                found.append(("miss", "wrong service"))
        elif row.kind in ("fault", "coincidental") and not row.correct_top1:
            where = "wrong service" if not row.correct_service else "wrong category"
            found.append(("miss", where + (", in top 3" if row.in_top3 else "")))
        elif row.kind == "no_cause" and not row.control_correct:
            found.append(("miss", "asserted a cause where there was none"))
        elif row.kind == "unscored":
            found.append(("unscored", "no usable ground truth"))
        if row.false_positive:
            found.append(("false_positive", "a cause asserted on a control run"))
        if row.coincidental_ok is False:
            found.append(("harmless_change", row.coincidental_note or "blamed"))
        if row.invented:
            shown = " SHOWN" if row.shown_invented else ""
            found.append(("invented_citation", f"{', '.join(row.invented_ids)}{shown}"))
        graded = graded_wrong.get((row.run_id, row.repetition))
        if graded and row.system == "RT":  # only RT's citations are sampled
            found.append(
                ("unsupported_citation", f"graded by a person: {', '.join(graded)}")
            )
        out += [
            {
                "run_id": row.run_id,
                "system": row.system,
                "repetition": row.repetition,
                "split": row.split,
                "kind": kind,
                "detail": detail,
                "answer": _answer(row),
                "truth": _truth(row),
            }
            for kind, detail in found
        ]
    return out


# ------------------------------------------------------------------ text


def b1_limitation(path: Path = B1_DOC) -> str:
    """The paragraph under "## Limitation" in the B1 document."""
    text = path.read_text(encoding="utf-8")
    match = re.search(
        r"^## Limitation\n+(.*?)(?=\n## |\Z)", text, re.MULTILINE | re.DOTALL
    )
    if match is None:
        raise ValueError(f"{path.name} has no Limitation section")
    return " ".join(match[1].split())


def answers_per_run(scores: Scores) -> dict[str, int] | None:
    """Per system, in report order. None for version 1, where k says it for all."""
    planned = scores.manifest.get("repetitions")
    if not planned:
        return None
    given = {s["system"]: 0 for s in scores.summary}
    for row in scores.rows:
        given[row.system] = max(given[row.system], row.repetition)
    return given


def threats(scores: Scores) -> list[str]:
    models = sorted({m for s in scores.summary for m in s["models"]})
    k = scores.manifest.get("k", 1)
    few = scores.b1_few_lines
    times = answers_per_run(scores)
    if times is None:
        repeated = f"k = {k}: each system answered each run {'once' if k == 1 else f'{k} times'}."
    else:
        repeated = (
            "Answers per run: "
            + ", ".join(f"{name} {n}" for name, n in times.items())
            + ". Every answer counts in a rate, and answers to the same run are not "
            "independent, so repeating does not make the sample larger."
        )
    flash = (
        "RT and B1 on Flash-Lite, not the configured Flash."
        if all("lite" in m for m in models)
        else f"Models used: {', '.join(models) or 'none'}."
    )
    return [
        (
            f"Small n: one run moves a rate by many points ({len(scores.input_sizes)} "
            "runs). No significance is claimed."
        ),
        "Synthetic application.",
        "Our own ground truth.",
        "The model is not deterministic.",
        repeated,
        flash,
        "Latency on a bundle is pipeline latency, not time saved for a person.",
        (
            "B1 sees only the ERROR/CRITICAL lines the bundle kept "
            f"({few['runs']} of {few['total']} bundles give it 2 lines or fewer)."
        ),
        *([B2_LIMITATION] if any(s["system"] == "B2" for s in scores.summary) else []),
    ]


def _header(scores: Scores, out_dir: Path) -> list[str]:
    m = scores.manifest
    shas = ", ".join(m.get("git_shas") or [m["git_sha"]])
    rows: list[list[object]] = [
        ["Evaluation", m["eval_id"]],
        ["Report date", datetime.now(UTC).strftime("%Y-%m-%d")],
        ["Git", shas + (" (uncommitted changes)" if m.get("git_dirty") else "")],
        ["k", m.get("k", 1)],
        ["B1 token cap", f"{m['b1_token_cap']:,}"],
    ]
    for system in scores.summary:
        name = system["system"]
        if name in NO_GEMINI:
            version = m.get("rules", {}).get(name, "?")
            rows.append([name, f"{RULE_BASED[name]}: no model, rules {version}"])
            continue
        prompt = m["prompts"].get(name, {})
        rows.append([f"{name} model", ", ".join(system["models"]) or "none"])
        rows.append(
            [
                f"{name} prompt",
                f"{prompt.get('version', '?')} ({prompt.get('sha256', '?')[:12]})",
            ]
        )
    lines = [f"# Evaluation report: {m['eval_id']}", ""]
    lines += ["Hackathon prototype. Nothing here is a claim of significance.", ""]
    lines += _table(["", ""], rows)
    mixed = {r.model for r in scores.rows if r.model}
    if len(mixed) > 1:
        lines += ["**More than one model answered.** Per run:", ""]
        lines += _table(
            ["run", "system", "model"],
            [[r.run_id, r.system, r.model] for r in scores.rows if r.model],
        )
    shown = sum(s["citations"]["shown_invented"] or 0 for s in scores.summary)
    if shown:
        lines += [
            (
                f"> **WARNING: RT showed {shown} citation(s) that are not in its evidence. "
                "The target is 0.**"
            ),
            "",
        ]
    if scores.unscored:
        lines += [
            (
                "> **WARNING: not scored, no usable ground truth: "
                f"{', '.join(scores.unscored)}.**"
            ),
            "",
        ]
    return lines


def _summary_table(scores: Scores) -> list[str]:
    systems = scores.summary
    times = answers_per_run(scores)
    labels = {"top1": "M1 top-1", "service_top1": "M1b service", "top3": "M2 top-3"}
    rows: list[list[object]] = [
        [
            f"{label}, {split}",
            *(
                "n/a: names no cause"
                if s["system"] in SERVICE_ONLY and key != "service_top1"
                else _share(s[key][split])
                for s in systems
            ),
        ]
        for key, label in labels.items()
        for split in SPLITS
    ]

    def add(label: str, value) -> None:
        rows.append([label, *(value(s) for s in systems)])

    if times is not None:
        rows.insert(0, ["Answers per run", *(times[s["system"]] for s in systems)])

    add(
        "M5 cited IDs not in its input, before verification",
        lambda s: share(s["citations"]["invented"], s["citations"]["cited"]),
    )
    add(
        "M5 invented citations shown (target 0)",
        lambda s: (
            s["citations"]["shown_invented"]
            if s["citations"]["verified_system"]
            else "n/a: no citations"
            if s["system"] in NO_GEMINI
            else "n/a: unverified"
        ),
    )
    add(
        "M5 invented IDs anywhere in the answers",
        lambda s: (
            "n/a"
            if s["citations"]["dropped_anywhere"] is None
            else s["citations"]["dropped_anywhere"]
        ),
    )
    grades = scores.m5_grades
    add(
        "M5 graded by a person: item supports the claim",
        lambda s: (
            "n/a: no citations"
            if s["system"] in NO_GEMINI
            else "not graded (B1)"
            if s["system"] != "RT"
            else "not graded yet"
            if not grades or not grades["graded"]
            else f"supports {share(grades['supports'], grades['graded'])}, "
            f"partly {grades['partly']}, no {grades['does_not_support']} "
            f"({grades['graded']} of {grades['sampled']} sampled graded)"
        ),
    )
    add(
        "M6 false positives on controls (target 0)",
        lambda s: (
            "n/a: names no cause"
            if s["system"] in SERVICE_ONLY
            else share(s["false_positives"]["count"], s["false_positives"]["total"])
            + (
                f"; {s['false_positives']['unanswered']} not answered"
                if s["false_positives"]["unanswered"]
                else ""
            )
        ),
    )
    for name in ("input", "output", "thinking"):
        add(
            f"M10 {name} tokens: mean / median / max",
            lambda s, name=name: _spread(s["tokens"][name]),
        )
    add(
        "M11 cost per investigation: mean / median / max",
        lambda s: (
            _spread(s["cost_usd"]["stats"], _usd)
            if s["cost_usd"]["stats"]
            else "unknown"
        ),
    )
    add(
        "M11 cost, total of the known",
        lambda s: (
            _usd(s["cost_usd"]["total"]) + f"; {s['cost_usd']['unknown']} unknown"
        ),
    )
    add(
        "M12 failed Gemini calls",
        lambda s: share(s["api"]["failed_calls"], s["api"]["calls"]),
    )
    add("M12 retries", lambda s: s["api"]["retries"])
    add("M12 calls blocked before sending", lambda s: s["api"]["blocked"])
    add("M12 degraded investigations", lambda s: s["api"]["degraded"])
    add("M12 failed runs", lambda s: s["api"]["failed_runs"])
    add("M12 not run (quota)", lambda s: s["api"]["not_run_quota"])
    add("M12 no answer file", lambda s: s["api"]["missing"])
    add("Injected calls (not in M12)", lambda s: s["api"]["injected"])
    add(
        "Latency s: mean / median / max",
        lambda s: _spread(s["latency_s"], lambda v: f"{v:.1f}"),
    )
    return [
        "## Summary",
        "",
        (
            "Accuracy counts runs with a cause. A degraded, failed or not-run job is a "
            "miss. Cost is the list-price equivalent; the free tier billed 0."
        ),
        "",
        *([B2_LIMITATION, ""] if any(s["system"] == "B2" for s in systems) else []),
        *_table(["Metric", *(s["system"] for s in systems)], rows),
    ]


def _controls(scores: Scores) -> list[str]:
    rows = [r for r in scores.rows if r.split == "control"]
    out = ["## Controls", ""]
    for s in scores.summary:
        no_cause = (
            "n/a (names no cause)"
            if s["system"] in SERVICE_ONLY
            else _share(s["no_cause_correct"])
        )
        out.append(
            f"- {s['system']}: no-cause control correct {no_cause}; "
            "harmless change left alone "
            f"{_share(s['coincidental_ok'])}"
        )
    out.append("")
    out += _table(
        ["run", "system", "status", "rank 1", "truth", "result", "note"],
        [
            [
                r.run_id,
                r.system,
                r.status,
                _answer(r),
                _truth(r),
                _verdict(r),
                r.coincidental_note or r.reason or "",
            ]
            for r in rows
        ],
    )
    return out


def _every_run(scores: Scores) -> list[str]:
    def row(r: Row) -> list[object]:
        return [
            r.run_id,
            r.split,
            r.system if r.repetition == 1 else f"{r.system} r{r.repetition}",
            r.status,
            _answer(r),
            _verdict(r),
            _yes(r.in_top3),
            f"{r.invented} of {r.cited}",
            f"{_number(r.tokens_input)} / {_number(r.tokens_output)}",
            _usd(r.cost_usd),
            "-" if r.latency_s is None else f"{r.latency_s:.1f}",
            r.reason or "",
        ]

    return [
        "## Every run",
        "",
        *_table(
            [
                "run",
                "split",
                "system",
                "status",
                "rank 1 (level)",
                "correct",
                "top 3",
                "invented / cited",
                "tokens in / out",
                "cost",
                "latency s",
                "degraded or failure",
            ],
            [row(r) for r in scores.rows],
        ),
    ]


def render(scores: Scores, out_dir: Path) -> str:
    lines = _header(scores, out_dir)
    lines += _summary_table(scores)
    lines += _controls(scores)
    lines += ["## Input size per run (M10)", ""]
    lines += _table(
        ["run", "RT pack, estimate", "RT input", "B1 input"],
        [
            [
                s["run_id"],
                _number(s["rt_pack_est"]),
                _number(s["rt_input"]),
                _number(s["b1_input"]),
            ]
            for s in scores.input_sizes
        ],
    )
    lines += _every_run(scores)
    failures = failures_of(scores)
    lines += ["## Misses and failures", ""]
    if failures:
        lines += _table(
            ["run", "system", "split", "what", "detail", "answered", "truth"],
            [
                [
                    f["run_id"],
                    f["system"],
                    f["split"],
                    f["kind"],
                    f["detail"],
                    f["answer"],
                    f["truth"],
                ]
                for f in failures
            ],
        )
    else:
        lines += ["None.", ""]
    lines += ["## Earlier attempts replaced by --resume", ""]
    if scores.superseded:
        lines += _table(
            ["run", "system", "status", "reason", "calls"],
            [
                [s["run_id"], s["system"], s["status"], s["reason"] or "", s["calls"]]
                for s in scores.superseded
            ],
        )
    else:
        lines += ["None.", ""]
    lines += ["## Excluded at capture, not scored", ""]
    lines += [f"- {run_id}" for run_id in scores.excluded] or ["None."]
    lines += ["", "## B1's limitation", "", b1_limitation(), ""]
    lines += ["## Threats to validity", ""]
    lines += [f"- {t}" for t in threats(scores)]
    prompts = {
        "RT": ROOT / "backend" / "app" / "ai" / "prompts",
        "B1": EVAL_DIR / "systems",
    }
    lines += ["", "## Prompts", ""]
    for name, folder in prompts.items():
        if prompt := scores.manifest["prompts"].get(name):
            path = os.path.relpath(folder / f"{prompt['version']}.md", out_dir)
            lines.append(f"- {name}: [{prompt['version']}]({path})")
    if rules := scores.manifest.get("rules"):
        path = os.path.relpath(RULES_DOC, out_dir)
        named = ", ".join(f"{name} {version}" for name, version in rules.items())
        lines.append(f"- No prompt, fixed rules: [{named}]({path})")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ results.json


def results(scores: Scores) -> dict:
    m = scores.manifest
    grades = scores.m5_grades
    times = answers_per_run(scores)
    # Absent in version 1's file, whose k says it for every system.
    more = {} if times is None else {"answers_per_run": times, "rules": m["rules"]}
    return {
        **more,
        "version": 1,
        "eval_id": m["eval_id"],
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_sha": m["git_sha"],
        "git_dirty": bool(m.get("git_dirty")),
        "k": m.get("k", 1),
        "b1_token_cap": m["b1_token_cap"],
        "prompts": m["prompts"],
        "summary": scores.summary,
        "citation_grades": (
            None if not grades else {k: v for k, v in grades.items() if k != "wrong"}
        ),
        "runs": [
            {
                "run_id": r.run_id,
                "system": r.system,
                "repetition": r.repetition,
                "split": r.split,
                "kind": r.kind,
                "status": r.status,
                "model": r.model,
                "answer": r.answer,
                "truth": r.truth,
                "rule_based": r.rule_based,
                "correct_top1": r.correct_top1,
                "in_top3": r.in_top3,
                "control_correct": r.control_correct,
                "false_positive": r.false_positive,
                "coincidental_ok": r.coincidental_ok,
                "cited": r.cited,
                "invented": r.invented,
                "tokens_input": r.tokens_input,
                "tokens_output": r.tokens_output,
                "cost_usd": r.cost_usd,
                "latency_s": r.latency_s,
                "reason": r.reason,
            }
            for r in scores.rows
        ],
        "failures": failures_of(scores),
        "excluded": scores.excluded,
        "unscored": scores.unscored,
        "b1_limitation": b1_limitation(),
        "threats": threats(scores),
    }


def write_report(scores: Scores, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    report, data = out_dir / "report.md", out_dir / "results.json"
    report.write_text(render(scores, out_dir), encoding="utf-8")
    data.write_text(json.dumps(results(scores), indent=2) + "\n", encoding="utf-8")
    return report, data
