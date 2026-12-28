"""The second opinion on the core and v2 recordings. Offline: no AI, database or cluster.

    cd backend && uv run python ../scripts/second_opinion_replay.py

Three questions: does it flag the stored answers of RootTrace (RT) and of the raw-log
baseline (B1) that are wrong, and leave the right ones alone; which wrong suspects does
the verifier accept when every item is cited, and are those flagged; the same for the
right ones. Right answers: eval/ground_truth, read with eval/score.py's loader.
Writes docs/second-opinion.md.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable
from dataclasses import astuple, dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import challenge_practice as practice  # also puts backend/ and eval/ on sys.path
import challenge_v2 as held_out
import score as scorer
from answer import current_answers

from app.ai import verifier
from app.ai.schemas import InvestigationResult
from app.challenge.second_opinion import second_opinion
from app.core import domain

OUT = ROOT / "docs" / "second-opinion.md"
SYSTEMS = ("RT", "B1")
# Set of eval/runs.yaml -> the stored answers of its evaluation.
ANSWERS = {
    "core": "20261208-gemini-3.5-flash-lite-3f798fe",
    "v2": "20261225-gemini-3.5-flash-lite-6ce96ac",
}

Suspect = tuple[str, str]


@dataclass(frozen=True)
class Tally:
    """Stored answers that name a cause."""

    right: int
    right_flagged: int
    wrong: int
    wrong_flagged: int


@dataclass(frozen=True)
class Pairs:
    """Suspects given to the verifier as the answer, citing every item."""

    wrong: int
    wrong_accepted: int
    wrong_flagged: int  # of the accepted
    right: int
    right_accepted: int
    right_flagged: int  # of the accepted


def total(parts: Iterable):
    parts = list(parts)
    return type(parts[0])(*map(sum, zip(*map(astuple, parts), strict=True)))


def wrong_pairs(accepted: set[Suspect]) -> list[Suspect]:
    """Every service and cause that is not accepted; "no clear fault" left out."""
    return [
        (s, c)
        for s in domain.SERVICES
        for c in domain.FAULT_CATEGORIES
        if c != practice.SHOP_WIDE and (s, c) not in accepted
    ]


def tally(
    answers: Iterable,
    accepted: dict[str, set[Suspect]],
    flagged: Callable[[str, Suspect], bool],
) -> Tally:
    right = right_flagged = wrong = wrong_flagged = 0
    for stored in answers:
        top = min(stored.hypotheses, key=lambda h: h.rank, default=None)
        if top is None or top.category in scorer.NO_CAUSE_NAMED:
            continue
        suspect = (top.service, top.category)
        flag = flagged(stored.run_id, suspect)
        if suspect in accepted[stored.run_id]:
            right, right_flagged = right + 1, right_flagged + flag
        else:
            wrong, wrong_flagged = wrong + 1, wrong_flagged + flag
    return Tally(right, right_flagged, wrong, wrong_flagged)


def verifier_accepts(built, suspect: Suspect) -> bool:
    service, category = suspect
    cited = [
        {"evidence_id": item["id"], "claim": "cited"}
        for item in built.pack.pack["evidence"]
    ]
    result = InvestigationResult.model_validate(
        {
            "summary": "replay",
            "symptom_services": [],
            "hypotheses": [
                {
                    "rank": 1,
                    "suspected_service": service,
                    "fault_category": category,
                    "mechanism": "replay",
                    "supporting_evidence": cited,
                    "causality_note": "replay",
                    "confidence": "high",
                    "confirm_by": "replay",
                }
            ],
            "uncertainty": "replay",
            "recommended_next_step": "replay",
            "proposed_action": {
                "action_id": "none",
                "target": service,
                "rationale": "replay",
                "expected_effect": "replay",
                "risk": "low",
            },
        }
    )
    checked = verifier.verify(
        result, built.pack, built.rca, scoring_start=built.scoring_start
    )
    return checked.hypotheses[0].status == "evidence_verified"


def measure(set_name: str, run_ids: list[str]) -> tuple[dict[str, Tally], Pairs]:
    answers = held_out.right_answers(run_ids, ROOT / "eval" / "ground_truth")
    # load_run looks its run up here: these recordings only
    practice.RIGHT_ANSWERS = {r: right for r, (right, _) in answers.items()}
    runs = {r: practice.load_run(r) for r in answers}

    def flagged(run_id: str, suspect: Suspect) -> bool:
        stored, _ = runs[run_id]
        return second_opinion(run_id, suspect, stored).status == "disagrees"

    saved = current_answers(ROOT / "eval" / "answers" / ANSWERS[set_name])
    accepted = {r: every for r, (_, every) in answers.items()}
    tallies = {
        system: tally(
            [a for a in saved if a.system == system and a.run_id in runs],
            accepted,
            flagged,
        )
        for system in SYSTEMS
    }

    wrong = wrong_accepted = wrong_flagged = right = right_accepted = right_flagged = 0
    for run_id, (answer, every) in answers.items():
        if answer == practice.NO_FAULT:
            continue  # no cause: nothing to be right or wrong about
        built = runs[run_id][1]
        for suspect in wrong_pairs(every):
            wrong += 1
            if verifier_accepts(built, suspect):
                wrong_accepted += 1
                wrong_flagged += flagged(run_id, suspect)
        right += 1
        if verifier_accepts(built, answer):
            right_accepted += 1
            right_flagged += flagged(run_id, answer)
    pairs = Pairs(
        wrong, wrong_accepted, wrong_flagged, right, right_accepted, right_flagged
    )
    return tallies, pairs


def render(tallies: dict[str, dict[str, Tally]], pairs: dict[str, Pairs]) -> str:
    answer_rows, wrong_rows, right_rows = [], [], []
    for system in SYSTEMS:
        parts = {name: tallies[name][system] for name in tallies}
        for name, t in [*parts.items(), ("both", total(parts.values()))]:
            answer_rows.append(
                f"| {system} | {name} | {t.right} | {t.right_flagged} | {t.wrong} "
                f"| {t.wrong_flagged} |"
            )
    for name, p in [*pairs.items(), ("both", total(pairs.values()))]:
        wrong_rows.append(
            f"| {name} | {p.wrong:,} | {p.wrong_accepted} | {p.wrong_flagged} |"
        )
        right_rows.append(
            f"| {name} | {p.right} | {p.right_accepted} | {p.right_flagged} |"
        )
    lines = [
        "# Second opinion: replay on the core and v2 recordings",
        "",
        "Output of `scripts/second_opinion_replay.py`. No AI is called. The second opinion is",
        "described in [challenge.md](challenge.md#second-opinion). Right answers: `eval/ground_truth`.",
        '"Flagged" means that it says `disagrees`.',
        "",
        "## Read this before quoting a number",
        "",
        "- The second opinion, and the two rule fixes that came with it (env changes count as",
        "  settings; a database connection needs a database), were written after seeing the",
        "  recordings. These are not results on unseen data.",
        "- v2 is the held-out part only for the original rules",
        "  ([challenge-v2.md](challenge-v2.md)), not for these.",
        "- 22 recordings of one small shop. Most wrong suspects are far from the truth.",
        "- A flag says that another suspect fits the stored evidence better. It does not show",
        "  that the other suspect is the cause.",
        "",
        "## Stored answers that name a cause",
        "",
        "Every current answer of the two evaluations, repetitions counted separately. Answers",
        "with `unknown` or `no_clear_fault`, and runs without an answer, are not counted.",
        "",
        "| System | Set | right | right and flagged | wrong | wrong and flagged |",
        "|---|---|---|---|---|---|",
        *answer_rows,
        "",
        "## Every wrong pair given to the verifier",
        "",
        "Each recording with a cause, each wrong service and cause (`no_clear_fault` left out,",
        "`unknown` included), with every item of the evidence pack cited as support and no",
        "symptom services named. Accepted means `evidence_verified`.",
        "",
        "| Set | wrong pairs | accepted by the verifier | of those, flagged |",
        "|---|---|---|---|",
        *wrong_rows,
        "",
        "## The right answers, the same way",
        "",
        "| Set | right answers | accepted by the verifier | of those, flagged |",
        "|---|---|---|---|",
        *right_rows,
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    runs = yaml.safe_load(scorer.RUNS_FILE.read_text(encoding="utf-8"))
    measured = {name: measure(name, runs[name]) for name in ANSWERS}
    report = render(
        {name: m[0] for name, m in measured.items()},
        {name: m[1] for name, m in measured.items()},
    )
    OUT.write_text(report, encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
