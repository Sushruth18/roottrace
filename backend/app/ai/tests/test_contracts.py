"""Offline tests: committed contracts match the code and the fixtures. No network."""

import json
import re
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from app.ai.scripts.export_contracts import OUTPUT_PATH, render

REPO_ROOT = Path(__file__).resolve().parents[4]
SCHEMAS = REPO_ROOT / "contracts" / "schemas"
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

# ID letter -> evidence type (CLAUDE.md). Cross-checked against the schema below.
LETTER_TO_TYPE = {
    "M": "metric",
    "L": "log_cluster",
    "T": "trace",
    "K": "k8s_event",
    "C": "change",
    "V": "version_split",
}


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def evidence_schema() -> dict:
    schema = _load(SCHEMAS / "evidence_item.schema.json")
    Draft202012Validator.check_schema(schema)
    return schema


@pytest.fixture(scope="module")
def pack_items() -> list[dict]:
    return _load(FIXTURES / "s7_minimal_pack.json")["evidence"]


def test_committed_schema_matches_fresh_export():
    committed = OUTPUT_PATH.read_text(encoding="utf-8") if OUTPUT_PATH.exists() else ""
    assert committed == render(), (
        "contracts/schemas/investigation_result.schema.json is stale: "
        "run (from backend/) uv run python -m app.ai.scripts.export_contracts"
    )


def test_example_answer_validates_against_committed_schema():
    schema = _load(OUTPUT_PATH)
    Draft202012Validator.check_schema(schema)
    answer = _load(FIXTURES / "s7_example_answer.json")
    errors = [e.message for e in Draft202012Validator(schema).iter_errors(answer)]
    assert errors == []


def test_letter_map_matches_evidence_schema(evidence_schema):
    props = evidence_schema["properties"]
    letters = re.search(r"\[([A-Z]+)\]", props["id"]["pattern"]).group(1)
    assert set(letters) == set(LETTER_TO_TYPE)
    assert set(props["type"]["enum"]) == set(LETTER_TO_TYPE.values())


def test_pack_items_use_evidence_vocabulary(evidence_schema, pack_items):
    """Pack items are a projection of EvidenceItem; their ID, type and service must match its vocabulary."""
    props = evidence_schema["properties"]
    id_pattern = re.compile(props["id"]["pattern"])
    types = set(props["type"]["enum"])
    services = set(props["service"]["enum"])
    problems = []
    for item in pack_items:
        item_id, item_type = item["id"], item["type"]
        if not id_pattern.search(item_id):
            problems.append(f"{item_id}: id does not match {id_pattern.pattern}")
            continue
        if item_type not in types:
            problems.append(f"{item_id}: unknown type {item_type!r}")
        if LETTER_TO_TYPE.get(item_id[2]) != item_type:
            problems.append(
                f"{item_id}: letter {item_id[2]} does not match type {item_type!r}"
            )
        if item["service"] not in services:
            problems.append(f"{item_id}: unknown service {item['service']!r}")
    assert problems == []
