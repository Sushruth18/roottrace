"""B1: rendering, redaction, cap and trimming, and what may not be sent."""

import re

import pytest
from helpers import ANSWER, T0, entry
from systems import Context, Job
from systems import b1_rawlog as b1

from app.ai import redaction
from app.ai.canaries import (
    CANARIES,
    FAKE_BEARER_JWT,
    FAKE_GOOGLE_API_KEY,
    FAKE_PASSWORD_PAIR,
    FAKE_PG_URL,
)
from app.ai.evidence_pack import estimate_tokens
from app.ai.llm_calls import InMemorySink
from app.ai.pack_inputs import AlertInfo
from app.ai.prompting import payload_problems
from app.ai.schemas import InvestigationResult

ALERT = AlertInfo(
    name="HighErrorRate", service="order", severity="critical", first_fired_at=T0
)


def lines_of(prompt):
    return [x for x in prompt.contents.splitlines() if x.startswith("[B-")]


def test_a_line_has_its_fields_and_missing_ones_are_left_out():
    full = entry(
        1,
        "call failed",
        error="ReadTimeout",
        status=502,
        upstream="payment",
        duration_ms=12.5,
        version="1.5.0",
        operation="POST /orders",
        trace_id="0123456789abcdef0123456789abcdef",
        pod="order-1",
    )
    text = b1.render_line("order", full)
    assert text.endswith(
        "order ERROR call failed error=ReadTimeout status=502 upstream=payment "
        "duration_ms=12.5 version=1.5.0 operation=POST /orders trace=01234567"
    )
    assert "pod" not in text
    bare = b1.render_line("order", entry(1, "two\nlines   here", status=None))
    assert bare.endswith("order ERROR two lines here")


def test_a_line_that_is_not_json_is_kept_as_text():
    raw = entry(1, "x").model_copy(update={"line": "panic: boom"})
    assert b1.render_line("order", raw).endswith("order panic: boom")


def test_alerts_first_then_all_services_by_time_newest_last():
    logs = {
        "order": [entry(30, "third"), entry(10, "first")],
        "payment": [entry(20, "second")],
        "auth": [],
    }
    prompt = b1.build_prompt(logs, [ALERT])
    assert prompt.contents.index("- HighErrorRate order critical") < (
        prompt.contents.index("[B-1]")
    )
    assert [x.split()[-1] for x in lines_of(prompt)] == ["first", "second", "third"]
    assert [x.split()[0] for x in lines_of(prompt)] == ["[B-1]", "[B-2]", "[B-3]"]
    assert prompt.ids == {"B-1", "B-2", "B-3"}
    assert prompt.omitted == {} and "omitted" not in prompt.contents


def test_no_lines():
    prompt = b1.build_prompt({}, [ALERT])
    assert prompt.contents.endswith("(no lines)\n") and prompt.lines_total == 0


def test_the_instruction_is_generic_and_clean():
    system = b1.build_prompt({}, [ALERT]).system
    assert payload_problems(system, "") == []
    assert "b1_rawlog_v1" not in system  # the comment is stripped
    assert not re.search(r"\d\.\d\.\d|E-[MLTKCV]-", system)


PLANTED = (
    FAKE_PG_URL,
    f"Bearer {FAKE_BEARER_JWT}",
    FAKE_GOOGLE_API_KEY,
    FAKE_PASSWORD_PAIR,
)


def test_planted_secrets_are_redacted():
    # In the forms the shop writes them, in the message and in a field of the line.
    logs = {"order": [entry(i, f"starting with {s}") for i, s in enumerate(PLANTED)]}
    logs["order"].append(entry(9, "login", error=f"bad {FAKE_PASSWORD_PAIR}"))
    prompt = b1.build_prompt(logs, [ALERT])
    assert not prompt.refused()
    assert prompt.contents.count("[REDACTED:") == 5
    for value in CANARIES.values():
        assert value not in prompt.contents


def test_over_the_cap_each_service_loses_its_oldest_lines():
    logs = {
        "order": [entry(i, f"order-{i:04} " + "x" * 80) for i in range(300)],
        "payment": [entry(i, f"payment-{i:04} " + "y" * 80) for i in range(300)],
        "auth": [entry(5, "auth-only")],  # needs far less than its share
    }
    cap = 6_000
    prompt = b1.build_prompt(logs, [ALERT], cap=cap)
    assert estimate_tokens(prompt.contents) <= cap
    assert prompt.lines_total == 601 and prompt.lines_sent < 601
    assert set(prompt.omitted) == {"order", "payment"}
    assert prompt.lines_sent + sum(prompt.omitted.values()) == 601
    # Equal shares, with what auth left unused split between the other two.
    kept = {s: 300 - n for s, n in prompt.omitted.items()}
    assert abs(kept["order"] - kept["payment"]) <= 3
    assert "auth-only" in prompt.contents
    assert "order-0299" in prompt.contents and "order-0000" not in prompt.contents
    total = sum(prompt.omitted.values())
    assert (
        f"{total} older lines omitted (per service: order {prompt.omitted['order']}, "
        f"payment {prompt.omitted['payment']})"
    ) in prompt.contents


def context(sent):
    class Client:
        def generate(self, **kwargs):
            sent.append(kwargs)
            raise AssertionError("must not be sent")

    return Context(
        settings=type("S", (), {"model_for": lambda self, role: "m"})(),
        role="light",
        client=Client(),
        records=InMemorySink(),
        attempts=1,
        before_send=lambda tokens: sent.append(tokens),
    )


def test_a_planted_secret_that_survives_redaction_blocks_the_send(monkeypatch):
    # Redaction removes every planted secret, so it is switched off to show that the
    # scan of the final prompt is a second, independent stop.
    monkeypatch.setattr(b1, "redact", redaction.RedactionResult)
    sent = []
    raw = type("R", (), {"error_logs": {"order": [entry(1, FAKE_PASSWORD_PAIR)]}})()
    derived = type("D", (), {"alerts": (ALERT,), "derivation": "history"})()
    outcome = b1.B1().answer(
        Job("r-20990101-001", "B1", 1), None, raw, derived, context(sent)
    )
    assert sent == []
    assert outcome.answer.status == "failed"
    assert outcome.answer.failures == ["redaction check failed"]


@pytest.mark.parametrize(
    ("cited", "exists"),
    [("B-1", True), ("[B-1]", True), (" B-2 ", False), ("E-L-001", False)],
)
def test_citations_are_unverified_and_flagged_when_the_line_is_not_there(cited, exists):
    body = {**ANSWER}
    body["hypotheses"] = [
        {
            **ANSWER["hypotheses"][0],
            "confidence": "medium",
            "supporting_evidence": [{"evidence_id": cited, "claim": "c"}],
            "contradicting_evidence": [],
        }
    ]
    fields = b1.answered_fields(
        InvestigationResult.model_validate(body), {"B-1": "order ERROR boom"}
    )
    (citation,) = fields["citations"]
    assert (citation.verification, citation.exists) == ("unverified", exists)
    assert citation.claim == "c"
    assert citation.item == ("order ERROR boom" if exists else None)
    (hypothesis,) = fields["hypotheses"]
    assert hypothesis.status == "not_verified"
    assert hypothesis.confidence.score == 0.6
    assert hypothesis.confidence.source == "model label, not computed"
