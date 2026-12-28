"""Practice comparison for "Challenge the diagnosis" (docs/challenge.md).

    cd backend && uv run python ../scripts/challenge_practice.py [--signs RUN_ID ...]

For each of the 12 practice recordings: does the right answer do better than every other
service and cause, by the rules in app/challenge? No AI, no database, no cluster.

These are practice numbers, not results: the rules were adjusted on the same recordings.
The right answers are the published ones (docs/eval/eval-v1-summary.md and the report it
links to). Only the runs listed here are ever opened.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT / "backend", ROOT / "eval"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from alerts import derive_alerts

from app.ai import pipeline
from app.ai.pack_collect import gaps_of
from app.ai.rca_adapter import choose_baseline, drop_tooling
from app.challenge.evidence import Evidence
from app.challenge.service import SHOP_WIDE, compare, judge_evidence, score
from app.core import domain
from app.telemetry.bundle import BundleTelemetrySource
from app.telemetry.collect import collect_raw

NO_FAULT = ("-", SHOP_WIDE)
RIGHT_ANSWERS = {
    "r-20261205-001": ("payment", "deployment_regression"),
    "r-20261205-002": ("inventory", "pod_failure"),
    "r-20261205-003": ("payment", "network_latency"),
    "r-20261206-002": ("order", "config_error"),
    "r-20261206-003": ("payment", "deployment_regression"),
    "r-20261206-004": ("inventory", "pod_failure"),
    "r-20261206-005": ("payment", "network_latency"),
    "r-20261206-007": ("order", "config_error"),
    "r-20261206-008": ("order", "memory_exhaustion"),
    "r-20261206-009": ("order", "memory_exhaustion"),
    "r-20261207-001": NO_FAULT,
    "r-20261207-002": ("payment", "network_latency"),  # and a harmless change elsewhere
}
OUTCOMES = {
    "answer_better": "better",
    "equal": "equal",
    "challenger_better": "worse",
    "cannot_compare": "cannot compare",
}


def suspects() -> list[tuple[str, str]]:
    """Every service and cause; "no clear fault" once, because it ignores the service.
    "unknown" expects no signs, so there is nothing to compare."""
    causes = [c for c in domain.FAULT_CATEGORIES if c not in (SHOP_WIDE, "unknown")]
    return [(s, c) for s in domain.SERVICES for c in causes] + [NO_FAULT]


def load_run(run_id: str) -> tuple[Evidence, pipeline.Evidence]:
    """What an investigation of this recording would store, and what the verifier
    would check its answer against."""
    if run_id not in RIGHT_ANSWERS:
        raise SystemExit(f"{run_id} is not one of the 12 practice recordings")
    source = BundleTelemetrySource.from_file(
        ROOT / "eval" / "bundles" / f"{run_id}.json.gz"
    )
    raw, _ = drop_tooling(collect_raw(source, source.window()))
    alerts = derive_alerts(source, raw).alerts
    built = pipeline.build_evidence(source, alerts)
    pack = built.pack
    baseline = choose_baseline(raw, min(a.first_fired_at for a in alerts))
    stored = Evidence(
        pack.index.values(),
        pack.pack["coverage"],
        [*gaps_of(raw, baseline), *pack.data_gaps],
        raw.window.end,
    )
    return stored, built


def evidence_of(run_id: str) -> Evidence:
    """What an investigation of this recording would store."""
    return load_run(run_id)[0]


@dataclass(frozen=True)
class Row:
    outcome: str
    suspect: tuple[str, str]
    score: int


def compare_run(run_id: str, evidence: Evidence) -> tuple[int, list[Row]]:
    right = RIGHT_ANSWERS[run_id]
    answer = judge_evidence(*right, evidence)
    rows = []
    for suspect in suspects():
        if suspect != right:
            other = judge_evidence(*suspect, evidence)
            outcome = OUTCOMES[compare(answer, other).outcome]
            rows.append(Row(outcome, suspect, score(other)))
    return score(answer), rows


def show_signs(run_id: str, suspect: tuple[str, str], evidence: Evidence) -> None:
    judged = judge_evidence(*suspect, evidence)
    print(f"\n  {run_id} {'/'.join(suspect)}: score {score(judged)}")
    for sign in judged.signs:
        print(f"    {sign.state:15} {sign.key}: {sign.detail} {sign.evidence_ids}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--signs", nargs="*", default=[], metavar="RUN_ID")
    wanted = parser.parse_args().signs

    print(
        "Practice numbers, not results: the rules were adjusted on these recordings.\n"
    )
    names = list(OUTCOMES.values())
    print(f"| Recording | Right answer | Score | {' | '.join(names)} |")
    print("|---|---|---|" + "---|" * len(names))
    total: Counter[str] = Counter()
    notes, close = [], []
    for run_id, right in RIGHT_ANSWERS.items():
        evidence = evidence_of(run_id)
        own, rows = compare_run(run_id, evidence)
        count = Counter(r.outcome for r in rows)
        total += count
        cells = " | ".join(str(count[n]) for n in names)
        print(f"| {run_id} | {' / '.join(right)} | {own} | {cells} |")
        for outcome in ("worse", "equal"):
            for r in rows:
                if r.outcome == outcome:
                    notes.append(
                        f"- {outcome}: {run_id}, right {'/'.join(right)} ({own}) against "
                        f"{'/'.join(r.suspect)} ({r.score})"
                    )
        close += [
            f"- {run_id}, right {'/'.join(right)} ({own}) against {'/'.join(r.suspect)}"
            for r in rows
            if r.outcome == "better" and own - r.score == 1
        ]
        if run_id in wanted:
            show_signs(run_id, right, evidence)
            for r in rows:
                if r.outcome in ("worse", "equal"):
                    show_signs(run_id, r.suspect, evidence)
    print(f"| Total | | | {' | '.join(str(total[n]) for n in names)} |")
    print("\nEvery pair where the right answer does worse or only as well:")
    print("\n".join(notes) or "- none")
    print("\nBetter by one sign only:")
    print("\n".join(close) or "- none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
