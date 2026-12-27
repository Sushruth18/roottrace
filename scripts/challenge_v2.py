"""The "Challenge the diagnosis" comparison on the held-out v2 recordings. Run once.

    cd backend && uv run python ../scripts/challenge_v2.py

The comparison is the one of challenge_practice.py; only the recordings and where the
right answers come from differ: set v2 of eval/runs.yaml, and eval/ground_truth read
with eval/score.py's loader. Writes docs/challenge-v2.md and refuses to if it exists.

Fixed before the run: if a ground truth accepts several causes, the first listed is the
right answer and the others are not counted as wrong suspects.
"""

from __future__ import annotations

import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import challenge_practice as practice  # also puts backend/ and eval/ on sys.path
import score as scorer

OUT = ROOT / "docs" / "challenge-v2.md"
NAMES = tuple(practice.OUTCOMES.values())

Suspect = tuple[str, str]


@dataclass(frozen=True)
class Result:
    run_id: str
    right: Suspect
    score: int
    rows: list  # practice.Row, one per wrong suspect


def right_answers(
    run_ids: list[str], truth_dir: Path
) -> dict[str, tuple[Suspect, set[Suspect]]]:
    """run -> (the right answer, every accepted one). All are read before any run is."""
    answers = {}
    for run_id in run_ids:
        truth, problems = scorer._read_truth(truth_dir / f"{run_id}.json")
        if truth is None:
            raise SystemExit(f"{run_id}: ground truth {'; '.join(problems)}")
        if truth.service is None:
            accepted = [practice.NO_FAULT]
        else:
            accepted = [(truth.service, c) for c in truth.categories]
        answers[run_id] = (accepted[0], set(accepted))
    return answers


def measure(run_ids: list[str], truth_dir: Path) -> list[Result]:
    answers = right_answers(run_ids, truth_dir)
    # evidence_of and compare_run look their run up here: these recordings only
    practice.RIGHT_ANSWERS = {r: right for r, (right, _) in answers.items()}
    results = []
    for run_id, (right, accepted) in answers.items():
        own, rows = practice.compare_run(run_id, practice.evidence_of(run_id))
        wrong = [r for r in rows if r.suspect not in accepted]
        results.append(Result(run_id, right, own, wrong))
    return results


def render(results: list[Result]) -> str:
    total: Counter[str] = Counter()
    table, notes, close = [], [], []
    for result in results:
        count = Counter(r.outcome for r in result.rows)
        total += count
        right = " / ".join(result.right)
        cells = " | ".join(str(count[n]) for n in NAMES)
        table.append(f"| {result.run_id} | {right} | {result.score} | {cells} |")
        for row in result.rows:
            pair = (
                f"{result.run_id}, right {'/'.join(result.right)} ({result.score}) "
                f"against {'/'.join(row.suspect)} ({row.score})"
            )
            if row.outcome in ("worse", "equal"):
                notes.append(f"- {row.outcome}: {pair}")
            elif row.outcome == "better" and result.score - row.score == 1:
                close.append(f"- {pair}")
    totals = " | ".join(str(total[n]) for n in NAMES)
    lines = [
        "# Challenge the diagnosis: the held-out v2 recordings",
        "",
        f"One run of `scripts/challenge_v2.py` on the {len(results)} recordings of set `v2` "
        "(`eval/runs.yaml`), with the rules of",
        "[challenge.md](challenge.md) unchanged. Right answers: `eval/ground_truth`. Each "
        "right answer is compared with",
        "every other service and cause; better, equal or worse is what the screen would "
        "show. No AI is called.",
        "",
        "## Counts",
        "",
        "| " + " | ".join(NAMES) + " | comparisons |",
        "|---|---|---|---|---|",
        f"| {totals} | {sum(total.values())} |",
        "",
        "## Per run",
        "",
        f"| Recording | Right answer | Score | {' | '.join(NAMES)} |",
        "|---|---|---|" + "---|" * len(NAMES),
        *table,
        f"| Total | | | {totals} |",
        "",
        "## Every pair where the right answer does worse or only as well",
        "",
        *(notes or ["- none"]),
        "",
        "## Better by one sign only",
        "",
        *(close or ["- none"]),
    ]
    return "\n".join(lines) + "\n"


def main(
    runs_file: Path = scorer.RUNS_FILE,
    truth_dir: Path = ROOT / "eval" / "ground_truth",
    out: Path = OUT,
) -> int:
    if out.exists():
        raise SystemExit(f"{out} exists: this measurement is made once")
    run_ids = yaml.safe_load(runs_file.read_text(encoding="utf-8"))["v2"]
    report = render(measure(run_ids, truth_dir))
    with out.open("x", encoding="utf-8") as file:
        file.write(report)
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
