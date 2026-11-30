"""Offline tests for the InvestigationResult contract. No network."""

import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.app.ai.schemas import (
    InvestigationResult,
    cited_evidence_ids,
    gemini_response_schema,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
BANNED = ("fault", "chaos", "inject", "scenario", "s7", "canary", "ground truth")


@pytest.fixture
def pack() -> dict:
    return json.loads((FIXTURES / "s7_minimal_pack.json").read_text())


@pytest.fixture
def answer() -> dict:
    return json.loads((FIXTURES / "s7_example_answer.json").read_text())


def test_example_answer_validates(answer):
    result = InvestigationResult.model_validate(answer)
    assert result.hypotheses[0].suspected_service == "payment"


def test_example_answer_cites_only_pack_ids(pack, answer):
    pack_ids = {item["id"] for item in pack["evidence"]}
    assert cited_evidence_ids(InvestigationResult.model_validate(answer)) <= pack_ids


def test_four_hypotheses_rejected(answer):
    hyp = answer["hypotheses"][0]
    answer["hypotheses"] = [{**hyp, "rank": r} for r in range(1, 5)]
    with pytest.raises(ValidationError, match="hypotheses"):
        InvestigationResult.model_validate(answer)


def test_zero_hypotheses_rejected(answer):
    answer["hypotheses"] = []
    with pytest.raises(ValidationError, match="hypotheses"):
        InvestigationResult.model_validate(answer)


def test_bad_service_name_rejected(answer):
    answer["hypotheses"][0]["suspected_service"] = "frontend"
    with pytest.raises(ValidationError, match="suspected_service"):
        InvestigationResult.model_validate(answer)


def test_four_evidence_requests_rejected(answer):
    answer["evidence_requests"] = answer["evidence_requests"] * 4
    with pytest.raises(ValidationError, match="evidence_requests"):
        InvestigationResult.model_validate(answer)


def test_flattened_schema_has_no_refs():
    text = json.dumps(gemini_response_schema(flatten=True))
    assert "$ref" not in text
    assert "$defs" not in text


def test_raw_schema_uses_refs():
    # Guards the two-variant check: if Pydantic stops emitting $ref, flattening is moot.
    assert "$defs" in gemini_response_schema()


def test_flattened_schema_keeps_constraints_and_descriptions():
    hyps = gemini_response_schema(flatten=True)["properties"]["hypotheses"]
    assert (hyps["minItems"], hyps["maxItems"]) == (1, 3)
    assert "description" in hyps["items"]["properties"]["mechanism"]
    assert "payment" in hyps["items"]["properties"]["suspected_service"]["enum"]


def test_pack_evidence_ids_are_well_formed_and_unique(pack):
    ids = [item["id"] for item in pack["evidence"]]
    assert len(ids) == len(set(ids))
    assert all(re.fullmatch(r"E-[MLTKCV]-\d{3}", i) for i in ids)


def test_pack_has_no_banned_words(pack):
    text = json.dumps(pack).lower()
    assert [w for w in BANNED if w in text] == []


def test_pack_is_small(pack):
    # ~4 chars per token; keep the pack under ~2,000 tokens.
    assert len(json.dumps(pack)) / 4 < 2000
