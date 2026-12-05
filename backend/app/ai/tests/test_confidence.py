"""Offline tests for confidence.py."""

import pytest

from app.ai import confidence as conf


def compute(s=1.0, a=1.0, k=1.0, g="high", contradicted=False) -> conf.Confidence:
    return conf.compute(
        verified_share=s,
        scorer_agreement=a,
        coverage=k,
        model_label=g,
        contradicted=contradicted,
    )


def test_blueprint_clean_example():
    result = compute()
    assert (result.score, result.level) == (0.985, "high")


def test_blueprint_messy_example():
    result = compute(s=0.8, a=0.5, k=0.75, g="medium", contradicted=True)
    assert (result.score, result.level) == (0.388, "low")  # 0.3875, half-up
    assert round(result.score, 2) == 0.39


def test_as_dict_has_the_stored_breakdown_names():
    assert compute(contradicted=True, g="low").as_dict() == {
        "score": 0.58,
        "level": "medium",
        "breakdown": {
            "verified_share": 1.0,
            "scorer_agreement": 1.0,
            "coverage": 1.0,
            "model_label": "low",
            "contradiction_penalty": 0.3,
        },
    }


@pytest.mark.parametrize(
    ("s", "a", "k", "g", "score", "level"),
    [
        (0.68, 0.0, 0.76, "medium", 0.51, "medium"),
        (1.0, 0.0, 0.0, "low", 0.48, "medium"),
        (0.932, 0.0, 0.0, "low", 0.449, "low"),
        (0.934, 0.0, 0.0, "low", 0.45, "medium"),
        (0.8, 1.0, 0.0, "high", 0.745, "high"),
        (0.7, 1.0, 0.0, "high", 0.7, "medium"),  # exactly 0.70 is still medium
    ],
)
def test_score_and_level_boundaries(s, a, k, g, score, level):
    result = compute(s=s, a=a, k=k, g=g)
    assert (result.score, result.level) == (score, level)


def test_score_is_clamped_at_zero():
    result = compute(s=0, a=0, k=0, g="low", contradicted=True)
    assert (result.score, result.level) == (0.0, "low")


def test_weights_are_the_frozen_blueprint_values():
    weights = (
        conf.W_VERIFIED_SHARE,
        conf.W_SCORER_AGREEMENT,
        conf.W_COVERAGE,
        conf.W_MODEL_LABEL,
        conf.CONTRADICTION_PENALTY,
    )
    assert [str(w) for w in weights] == ["0.45", "0.25", "0.15", "0.15", "0.30"]


def test_scorer_agreement():
    ranked = ["payment", "order", "gateway", "catalog"]
    assert conf.scorer_agreement("payment", ranked) == 1.0
    assert conf.scorer_agreement("gateway", ranked) == 0.5
    assert conf.scorer_agreement("catalog", ranked) == 0.0
    assert conf.scorer_agreement("payment", []) == 0.0


def test_coverage_share():
    row = {
        "metrics": "available",
        "logs": "partial",
        "traces": "missing",
        "events": "available",
    }
    assert conf.coverage_share(row) == 0.625
    assert conf.coverage_share({"metrics": "available"}) == 0.25
    assert conf.coverage_share(None) == 0.0
