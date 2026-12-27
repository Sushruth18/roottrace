"""app/ai/prompting.py. Offline."""

import re

from app.ai import prompting
from app.ai.canaries import CANARIES
from app.ai.scripts import investigate_live
from app.core import domain
from app.telemetry.models import SERVICES


def test_prompt_file_matches_version_and_comment_is_stripped():
    assert prompting.PROMPT.name == f"{prompting.PROMPT_VERSION}.md"
    assert prompting.PROMPT_VERSION == "investigate_v4"
    text = prompting.load_prompt()
    assert text.startswith("You are an incident investigator")
    assert "<!--" not in text and "-->" not in text


def test_v4_guides_revert_configmap_vs_rollback_safely():
    text = prompting.load_prompt()
    lines = text.splitlines()
    (rule7,) = [x for x in lines if x.startswith("7. ")]
    assert "rollback_deployment" in rule7
    assert "revert_configmap" in rule7
    assert "ConfigMap" in rule7
    assert "human approval" in rule7
    assert prompting.payload_problems(text, prompting.CONTENTS_PREFIX + "{}") == []
    for word in SERVICES:
        assert not re.search(rf"\b{word}\b", rule7, re.IGNORECASE), word


def categories_block(text: str) -> str:
    return next(p for p in text.split("\n\n") if p.startswith("What each fault_"))


def test_the_prompt_says_what_each_category_means():
    block = categories_block(prompting.load_prompt())
    lines = block.splitlines()[1:]
    assert [re.match(r"- (\w+): \S", x)[1] for x in lines] == list(
        domain.FAULT_CATEGORIES
    )
    # General meanings: no service, version, number or test-setup word.
    for word in SERVICES:
        assert not re.search(rf"\b{word}\b", block, re.IGNORECASE), word
    assert not re.search(r"\d", block)
    assert prompting.payload_problems(block, "") == []
    # "a change item for that service", and which end of a slow connection to name.
    meaning = dict(x[2:].split(": ", 1) for x in lines)
    assert "needs a change item for that service" in meaning["deployment_regression"]
    assert "reached over the slow connection" in meaning["network_latency"]


def test_v3_is_v1_plus_three_neutral_rules_and_the_categories():
    v1 = prompting.load_prompt(prompting.PROMPT.with_name("investigate_v1.md"))
    v3 = prompting.load_prompt(prompting.PROMPT.with_name("investigate_v3.md"))
    v3 = v3.replace(categories_block(v3) + "\n\n", "")
    old = v1.splitlines()
    added = [line for line in v3.splitlines() if line not in old]
    assert [line for line in v3.splitlines() if line not in added] == old
    assert [line.split(".")[0] for line in added] == ["17", "18", "19"]
    text = " ".join(added).lower()
    for word in (*SERVICES, *domain.FAULT_CATEGORIES, "network", "memory", "latency"):
        assert not re.search(rf"\b{word}\b", text), word
    assert not re.search(r"\d+\.\d+", text)  # no version


def test_the_prompt_asks_for_a_second_hypothesis_only_when_one_is_due():
    lines = prompting.load_prompt().splitlines()
    (text,) = [x for x in lines if x.startswith("19. ")]
    for part in (
        "another service",
        "clear anomaly",
        "supporting_evidence",
        "contradicting_evidence",
        "only one hypothesis",
    ):
        assert part in text


def test_load_prompt_strips_only_the_first_comment(tmp_path):
    path = tmp_path / "p.md"
    path.write_text("<!-- a -->\nbody <!-- b -->\n", encoding="utf-8")
    assert prompting.load_prompt(path) == "body <!-- b -->"


def test_prompt_with_contents_prefix_is_clean():
    assert (
        prompting.payload_problems(
            prompting.load_prompt(), prompting.CONTENTS_PREFIX + "{}"
        )
        == []
    )


def test_payload_problems_reports_each_kind():
    secret = min(CANARIES.values())
    problems = prompting.payload_problems("a scenario", f"{secret} r-20260101-001")
    assert any(p.startswith("canary ") for p in problems)
    assert "leak word 'scenario'" in problems
    assert "run ID 'r-20260101-001'" in problems


def test_live_script_uses_the_library():
    assert investigate_live.load_prompt is prompting.load_prompt
    assert investigate_live.payload_problems is prompting.payload_problems
    assert investigate_live.CONTENTS_PREFIX is prompting.CONTENTS_PREFIX
