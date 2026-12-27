"""Final confidence of a hypothesis. Computed by code, never by Gemini. Pure.

c = 0.45 s + 0.25 a + 0.15 k + 0.15 g - 0.30 [verified contradiction]

s  verified share of the supporting citations (verifier.py)
a  1 if the service is the scorer's top candidate, 0.5 if in its top 3, else 0
k  share of the 4 signal types available for the service in the coverage matrix
   (available 1, partial 0.5, missing 0; a service not in the matrix gets 0)
g  Gemini's own label: low 0.2, medium 0.6, high 0.9

Clamped to [0, 1] and rounded half-up to 3 decimals (decimal arithmetic, so binary
float error never moves a score across a level boundary). Level: low below 0.45,
medium 0.45 to 0.70 inclusive, high above 0.70. An unsupported answer is capped at the
top of low (at_most_low); its breakdown still shows the uncapped parts.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from types import MappingProxyType
from typing import Any, Final

from app.ai.schemas import Level

# ------------------------------------------------------------------ weights
# Frozen before the evaluation (blueprint). Never tuned on test runs. These are the
# confidence weights only; the candidate-score weights live in rca/config.py.
W_VERIFIED_SHARE: Final = Decimal("0.45")
W_SCORER_AGREEMENT: Final = Decimal("0.25")
W_COVERAGE: Final = Decimal("0.15")
W_MODEL_LABEL: Final = Decimal("0.15")
CONTRADICTION_PENALTY: Final = Decimal("0.30")

MODEL_LABEL_VALUES: Final = MappingProxyType(
    {"low": Decimal("0.2"), "medium": Decimal("0.6"), "high": Decimal("0.9")}
)
COVERAGE_VALUES: Final = MappingProxyType(
    {"available": 1.0, "partial": 0.5, "missing": 0.0}
)
SIGNAL_TYPES: Final = ("metrics", "logs", "traces", "events")

MEDIUM_FROM: Final = Decimal("0.45")  # below: low
MEDIUM_TO: Final = Decimal("0.70")  # above: high
LOW_MAX: Final = MEDIUM_FROM - Decimal("0.001")


@dataclass(frozen=True)
class Breakdown:
    """Stored as hypotheses.confidence_breakdown. Do not rename: the UI reads these."""

    verified_share: float
    scorer_agreement: float
    coverage: float
    model_label: str  # "low" | "medium" | "high"
    contradiction_penalty: float  # 0.0 or 0.3, as a positive number


@dataclass(frozen=True)
class Confidence:
    score: float
    level: Level
    breakdown: Breakdown

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def scorer_agreement(service: str, ranked_services: Sequence[str]) -> float:
    """a. `ranked_services` is the scorer's ranking, best first."""
    if ranked_services and ranked_services[0] == service:
        return 1.0
    return 0.5 if service in ranked_services[:3] else 0.0


def coverage_share(row: Mapping[str, str] | None) -> float:
    """k. `row` is one service's entry of the pack's coverage matrix."""
    row = row or {}
    total = sum(COVERAGE_VALUES.get(row.get(s, "missing"), 0.0) for s in SIGNAL_TYPES)
    return total / len(SIGNAL_TYPES)


def _round3(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def at_most_low(confidence: Confidence) -> Confidence:
    score = min(confidence.score, float(LOW_MAX))
    return replace(confidence, score=score, level="low")


def compute(
    *,
    verified_share: float,
    scorer_agreement: float,
    coverage: float,
    model_label: Level,
    contradicted: bool,
) -> Confidence:
    """`contradicted`: at least one verified contradiction. The penalty applies once."""
    s, a, k = (Decimal(str(v)) for v in (verified_share, scorer_agreement, coverage))
    penalty = CONTRADICTION_PENALTY if contradicted else Decimal(0)
    raw = (
        W_VERIFIED_SHARE * s
        + W_SCORER_AGREEMENT * a
        + W_COVERAGE * k
        + W_MODEL_LABEL * MODEL_LABEL_VALUES[model_label]
        - penalty
    )
    score = _round3(min(Decimal(1), max(Decimal(0), raw)))
    if score < MEDIUM_FROM:
        level: Level = "low"
    elif score <= MEDIUM_TO:
        level = "medium"
    else:
        level = "high"
    return Confidence(
        score=float(score),
        level=level,
        breakdown=Breakdown(
            verified_share=float(_round3(s)),
            scorer_agreement=float(_round3(a)),
            coverage=float(_round3(k)),
            model_label=model_label,
            contradiction_penalty=float(penalty),
        ),
    )
