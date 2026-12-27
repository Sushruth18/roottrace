"""The answer every system writes, one file per run, system and repetition.

The blueprint's fields are run_id, system, repetition, model, hypotheses, citations,
tokens, latency_s, failures and degraded; the others say how the answer came about.
Nothing here says whether an answer is right.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

NO_GEMINI = ("A0", "B2")  # rules only: no model, no cost, one answer per run
SERVICE_ONLY = ("B2",)  # names a service, never a cause: judged on the service

Status = Literal["answered", "degraded", "failed", "not_run_quota"]
Level = Literal["low", "medium", "high"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Confidence(_Model):
    score: float
    level: Level
    source: Literal[
        "computed", "model label, not computed", "fixed by rule, not computed"
    ]


class Hypothesis(_Model):
    rank: int
    service: str
    category: str
    confidence: Confidence
    status: Literal["evidence_verified", "unsupported", "not_verified"]


class Citation(_Model):
    hypothesis_rank: int
    id: str
    role: Literal["supports", "contradicts"]
    verification: Literal["verified", "unverified", "contradicted", "hallucinated"]
    exists: bool  # the ID is in what the system was given
    source: Literal["model", "verifier"]  # verifier: not the model's own citation
    # For grading whether the item supports the claim. Redacted.
    claim: str | None = None  # what the citer says the item shows
    item: str | None = None  # what it cites; None when there is no such item


class ConsideredChange(_Model):
    id: str
    service: str | None
    verdict: str
    reason: str


class ProposedAction(_Model):
    """What the model proposed, also when it was blocked."""

    action_id: str
    target: str
    status: Literal["proposed", "blocked", "unchecked", "none"]


class RankedCandidate(_Model):
    service: str
    score: float


class Tokens(_Model):
    input: int | None = None  # summed over the attempts
    output: int | None = None
    thinking: int | None = None
    pack_est: int | None = None  # local estimate of the contents sent


class Call(_Model):
    model: str
    attempt: int
    status: str
    http_code: int | None
    latency_ms: int | None
    input_tokens: int | None
    output_tokens: int | None
    thinking_tokens: int | None
    est_cost_usd: float | None
    injected: bool = False  # a forced failure, not Gemini's


class AlertsUsed(_Model):
    count: int
    derivation: Literal["alerts_field", "history", "manual", "history+manual", "none"]


class Truncation(_Model):
    """Log lines of a raw-log prompt."""

    lines_total: int
    lines_sent: int
    omitted: int


class Answer(_Model):
    run_id: str
    system: str
    repetition: int
    model: str | None  # None: no model (NO_GEMINI)
    status: Status
    degraded: bool = False
    degraded_reason: str | None = None
    prompt_version: str | None = None
    prompt_sha256: str | None = None
    hypotheses: list[Hypothesis] = []
    citations: list[Citation] = []
    considered_changes: list[ConsideredChange] = []
    proposed_actions: list[ProposedAction] = []
    hallucinated_dropped: int | None = None  # verified systems only
    # Only when degraded: the scorer's ranking. Not hypotheses, not scored as any.
    rule_based_ranking: list[RankedCandidate] = []
    rule: str | None = None  # NO_GEMINI: what decided the answer
    tokens: Tokens = Tokens()
    calls: list[Call] = []
    latency_s: float | None = None  # without pacing waits
    failures: list[str] = []
    alerts_used: AlertsUsed | None = None
    truncation: Truncation | None = None


def answer_path(out: Path, run_id: str, system: str, repetition: int) -> Path:
    return out / system / f"{run_id}.r{repetition}.json"


def load_answer(path: Path) -> Answer:
    return Answer.model_validate_json(path.read_text(encoding="utf-8"))


def save_answer(out: Path, answer: Answer) -> Path:
    """Never overwrites: an earlier answer for the same job (a crash, a quota stop)
    is renamed to .prev-N so that it can still be reported."""
    path = answer_path(out, answer.run_id, answer.system, answer.repetition)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        n = 1
        while (kept := path.with_name(f"{path.stem}.prev-{n}.json")).exists():
            n += 1
        path.rename(kept)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(answer.model_dump_json(indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def current_answers(out: Path) -> list[Answer]:
    """The latest answer of every job in `out`."""
    return [
        load_answer(p) for p in sorted(out.glob("*/*.json")) if ".prev-" not in p.name
    ]
