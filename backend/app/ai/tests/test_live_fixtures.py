"""The live S7 fixtures (built by scripts/build_fixture_from_live.py) and that tool's
offline helpers. No network: the fixtures are files, the helpers get synthetic data."""

import importlib.util
import json
import re
from pathlib import Path

import pytest

from app.ai.canaries import CANARIES, scan_for_canaries
from app.ai.evidence_pack import build_pack, canonical_json
from app.ai.pack_inputs import PackInputs
from app.ai.redaction import TAG_RE
from app.ai.scripts.build_fixture_from_live import _span_path, template_of
from app.ai.scripts.investigate_live import CONTRACT_WORDS

REPO_ROOT = Path(__file__).resolve().parents[4]
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
STARTUP_NOTICES = REPO_ROOT / "apps" / "shoplite" / "shoplite" / "startup_notices.py"
INPUTS = FIXTURES / "s7_live_inputs_2026-12-02.json"
PACK = FIXTURES / "s7_live_pack_2026-12-02.json"

LEAK_RE = re.compile(
    r"(?<![a-z])(fault|chaos|scenario|inject|canary|ground truth)", re.IGNORECASE
)
RUN_ID_RE = re.compile(r"r-20\d{6}")
ID_RE = re.compile(r"^E-[MLTKCV]-\d{3}$")


def _startup_secrets() -> list[str]:
    spec = importlib.util.spec_from_file_location("_startup_notices", STARTUP_NOTICES)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return list(module.STARTUP_SECRETS)


@pytest.mark.parametrize("path", [INPUTS, PACK], ids=["inputs", "pack"])
def test_live_fixture_has_no_leak_words_run_ids_or_secrets(path):
    text = path.read_text(encoding="utf-8")
    assert LEAK_RE.findall(text) == []
    assert RUN_ID_RE.findall(text) == []
    assert scan_for_canaries(text) == []
    assert not [c for c in CANARIES.values() if c in text]
    pg_url, jwt, api_key = _startup_secrets()
    password = pg_url.split("://", 1)[1].split("@", 1)[0].split(":", 1)[1]
    for raw in (password, jwt, api_key):
        assert raw not in text


def test_live_pack_is_the_builder_output_of_live_inputs():
    inputs = PackInputs.model_validate_json(INPUTS.read_text(encoding="utf-8"))
    saved = json.loads(PACK.read_text(encoding="utf-8"))
    assert canonical_json(build_pack(inputs).pack) == canonical_json(saved)


def test_live_pack_shape():
    pack = json.loads(PACK.read_text(encoding="utf-8"))
    assert all(ID_RE.match(i["id"]) for i in pack["evidence"])
    assert "placeholder" in pack["candidates"]["label"]
    assert any("fixture approximation" in n for n in pack["notes"])
    types = {i["type"] for i in pack["evidence"]}
    assert {"change", "metric", "log_cluster", "version_split"} <= types
    # The start-up notices went through the redactor.
    assert TAG_RE.search(json.dumps(pack))
    # Nothing invented for stores that had nothing for the window.
    for kind, letter in (("traces", "T"), ("events", "K")):
        if all(c[kind] == "missing" for c in pack["coverage"].values()):
            assert not [i for i in pack["evidence"] if i["id"][2] == letter]


def test_template_masks_numbers_hex_uuids_but_not_tags():
    msg = (
        "payment returned HTTP 500 for order 88213 trace 4bf92f3577b34da6a3ce929d0e0e4736 "
        "req 123e4567-e89b-12d3-a456-426614174000 api_key="
        + "AIza"
        + "FAKE" * 8
        + "123"
    )
    out = template_of(msg)
    assert out.startswith("payment returned HTTP <*> for order <*> trace <*> req <*>")
    (tag,) = TAG_RE.findall(out)  # the tag's hex digest is not masked
    assert out.endswith(tag)
    assert template_of("Charge failed: rounding error for currency USD") == (
        "Charge failed: rounding error for currency USD"
    )


def _otlp(spans: list[tuple]) -> dict:
    """spans: (service, version, span_id, parent_id, name, kind, start_ms, end_ms, http, err)"""
    by_service: dict[tuple, list] = {}
    for svc, ver, sid, parent, name, kind, start, end, code, err in spans:
        attrs = []
        if code is not None:
            attrs.append(
                {"key": "http.response.status_code", "value": {"intValue": code}}
            )
        by_service.setdefault((svc, ver), []).append(
            {
                "spanId": sid,
                "parentSpanId": parent or "",
                "name": name,
                "kind": kind,
                "startTimeUnixNano": str(start * 1_000_000),
                "endTimeUnixNano": str(end * 1_000_000),
                "attributes": attrs,
                "status": {"code": 2} if err else {},
            }
        )
    return {
        "result": {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": svc}},
                            {"key": "service.version", "value": {"stringValue": ver}},
                        ]
                    },
                    "scopeSpans": [{"spans": sp}],
                }
                for (svc, ver), sp in by_service.items()
            ]
        }
    }


TRACE = _otlp(
    [
        ("gateway", "3.1.0", "a1", None, "POST /checkout", 2, 0, 200, 502, True),
        ("gateway", "3.1.0", "a2", "a1", "POST", 3, 5, 190, 500, True),
        ("order", "2.0.1", "b1", "a2", "POST /orders", 2, 10, 185, 500, True),
        ("order", "2.0.1", "b2", "b1", "SELECT", 3, 12, 20, None, False),
        ("order", "2.0.1", "b3", "b1", "POST", 3, 25, 180, 500, True),
        ("payment", "1.5.0", "c1", "b3", "POST /charge", 2, 30, 175, 500, True),
    ]
)


def test_span_path_error_follows_deepest_error_and_skips_client_hops():
    steps = _span_path(TRACE, "error")
    assert [(s.service, s.operation, s.status) for s in steps] == [
        ("gateway", "POST /checkout", 502),
        ("order", "POST /orders", 500),
        ("payment", "POST /charge", 500),
    ]
    # self = duration - children: order 175 - (8 + 155) = 12
    assert [s.self_ms for s in steps] == [15.0, 12.0, 145.0]
    assert steps[-1].version == "1.5.0"


def test_span_path_slow_follows_longest_child():
    steps = _span_path(TRACE, "slow")
    assert [s.service for s in steps][-1] == "payment"


def test_live_answers_validate_and_cite_only_pack_ids():
    from app.ai.schemas import InvestigationResult, cited_evidence_ids

    pack = json.loads(PACK.read_text(encoding="utf-8"))
    pack_ids = {i["id"] for i in pack["evidence"]}
    answers = sorted(FIXTURES.glob("s7_live_answer_*_2026-12-02.json"))
    assert answers
    for path in answers:
        text = path.read_text(encoding="utf-8")
        result = InvestigationResult.model_validate_json(text)
        assert cited_evidence_ids(result) <= pack_ids
        assert scan_for_canaries(text) == []
        for word in CONTRACT_WORDS:  # the schema's own identifiers
            text = text.replace(word, "")
        assert LEAK_RE.findall(text) == []
