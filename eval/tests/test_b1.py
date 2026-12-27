"""B1: rendering, redaction, cap and trimming, and what may not be sent."""

import re

import pytest
import score
import synthetic as syn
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
from app.ai.prompting import PROMPT, load_prompt, payload_problems
from app.ai.schemas import InvestigationResult
from helpers import ANSWER, T0, entry
from systems import Context, Job
from systems import b1_rawlog as b1

ALERT = AlertInfo(
    name="HighErrorRate", service="order", severity="critical", first_fired_at=T0
)


def categories_block(text):
    return next(p for p in text.split("\n\n") if p.startswith("What each fault_"))


def second_rule(text):
    (rule,) = [x for x in text.splitlines() if "add a second hypothesis" in x]
    return rule


# Every difference allowed in the text that both prompts share (the rule about a second
# hypothesis and the category block): (start of the line in RT's, RT's words, B1's words).
ALLOWED_DIFFERENCES = [
    ("19. If another service", "19. ", "14. "),  # its number in each list of rules
    ("19. If another service", "own items", "own log lines"),  # what each one reads
    # B1 is given no change history, so it must not be told to look for a change.
    (
        "- deployment_regression:",
        " It needs a change item for that service.",
        "",
    ),
]


def shared_text(prompt):
    return [second_rule(prompt), *categories_block(prompt).splitlines()]


def test_the_shared_text_differs_only_where_allowed():
    rt, raw = (shared_text(load_prompt(p)) for p in (PROMPT, b1.PROMPT_PATH))
    expected = list(rt)
    for start, rt_words, b1_words in ALLOWED_DIFFERENCES:
        (n,) = [i for i, line in enumerate(rt) if line.startswith(start)]
        assert expected[n].count(rt_words) == 1
        expected[n] = expected[n].replace(rt_words, b1_words)
    assert raw == expected


def test_no_category_line_asks_b1_for_evidence_it_is_not_given():
    block = categories_block(load_prompt(b1.PROMPT_PATH))
    assert not re.search(r"\b(items?|pod_status|traces?|metrics?)\b", block)


def test_nothing_else_differs_from_the_prompt_that_eval_v1_used():
    assert b1.PROMPT_VERSION == "b1_rawlog_v2"
    text = load_prompt(b1.PROMPT_PATH)
    v1 = load_prompt(b1.PROMPT_PATH.with_name("b1_rawlog_v1.md"))
    rest = text.replace(categories_block(text) + "\n\n", "")
    assert rest.replace(second_rule(text) + "\n", "") == v1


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
    assert b1.PROMPT_VERSION not in system  # the comment is stripped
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


def test_two_hypotheses_are_recorded_and_scored(tmp_path):
    def said(rank, service, category, against):
        return {
            **ANSWER["hypotheses"][0],
            "rank": rank,
            "suspected_service": service,
            "fault_category": category,
            "supporting_evidence": [{"evidence_id": "B-1", "claim": "for"}],
            "contradicting_evidence": [
                {"evidence_id": i, "claim": "no"} for i in against
            ],
        }

    body = {
        **ANSWER,
        "hypotheses": [  # the right answer is the second one
            said(2, "payment", "network_latency", ["B-2"]),
            said(1, "order", "cpu_saturation", []),
        ],
    }
    fields = b1.answered_fields(
        InvestigationResult.model_validate(body), {"B-1": "one", "B-2": "two"}
    )
    assert [(h.rank, h.service) for h in fields["hypotheses"]] == [
        (1, "order"),
        (2, "payment"),
    ]
    assert [(c.hypothesis_rank, c.id, c.role) for c in fields["citations"]] == [
        (1, "B-1", "supports"),
        (2, "B-1", "supports"),
        (2, "B-2", "contradicts"),
    ]

    # Through an answer file and the scorer.
    answers = [
        a
        for a in syn.default_answers()
        if (a.run_id, a.system) != (syn.S4_SECOND, "B1")
    ]
    answers.append(syn.answer(syn.S4_SECOND, "B1", **fields))
    world = syn.build(tmp_path, answers=answers)
    scores = score.score_all(world.answers, world.truth, **world.kwargs())
    (row,) = [r for r in scores.rows if (r.run_id, r.system) == (syn.S4_SECOND, "B1")]
    assert row.answer["service"] == "order"  # rank 1 decides M1
    assert (row.correct_top1, row.correct_service, row.in_top3) == (False, False, True)
