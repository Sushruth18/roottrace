"""app/ai/prompting.py. Offline."""

from app.ai import prompting
from app.ai.canaries import CANARIES
from app.ai.scripts import investigate_live


def test_prompt_file_matches_version_and_comment_is_stripped():
    assert prompting.PROMPT.name == f"{prompting.PROMPT_VERSION}.md"
    assert prompting.PROMPT_VERSION == "investigate_v0"
    text = prompting.load_prompt()
    assert text.startswith("You are an incident investigator")
    assert "<!--" not in text and "-->" not in text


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
