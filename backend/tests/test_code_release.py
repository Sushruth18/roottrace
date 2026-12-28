"""Which release: the latest rollout that is not a rollback."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from codefix_support import FILE, three_commit_repo

from app.codefix.gitread import Git
from app.codefix.release import Rollout, parse_annotation, pick_release

T = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def rollout(i, old, new, version="2.0.0"):
    return Rollout(
        at=T + timedelta(minutes=i),
        old=old,
        new=new,
        message=f"to {new[:7]}",
        version=version,
    )


def never(old, new):
    return None


def test_the_annotation_is_a_sha_then_a_message():
    assert parse_annotation("abc1234 inventory: release 1.7.0") == (
        "abc1234",
        "inventory: release 1.7.0",
    )
    assert parse_annotation("abc1234") == ("abc1234", None)
    assert parse_annotation("not-a-sha message") == (None, "message")
    assert parse_annotation("abc12 short") == (None, "short")
    assert parse_annotation(None) == (None, None)
    assert parse_annotation("   ") == (None, None)


def test_a_to_b_back_to_a_then_b_again_picks_the_last_and_it_is_not_a_rollback(
    tmp_path,
):
    _, c1, _, c3 = three_commit_repo(tmp_path / "clone")
    git = Git(tmp_path / "clone", {FILE})
    rolls = [rollout(1, c1, c3), rollout(2, c3, c1), rollout(3, c1, c3)]
    assert pick_release(rolls, git.is_rollback) is rolls[2]


def test_after_a_rollback_the_bad_release_is_still_the_one(tmp_path):
    _, c1, _, c3 = three_commit_repo(tmp_path / "clone")
    git = Git(tmp_path / "clone", {FILE})
    rolls = [rollout(1, c1, c3), rollout(2, c3, c1)]
    assert pick_release(rolls, git.is_rollback) is rolls[0]


def test_without_git_a_rollout_that_exactly_reverses_the_one_before_is_a_rollback():
    a, b = "a" * 7, "b" * 7
    rolls = [rollout(1, a, b), rollout(2, b, a), rollout(3, a, b)]
    assert pick_release(rolls[:2], never) is rolls[0]
    assert pick_release(rolls, never) is rolls[2]  # a rollback is not itself reversed


def test_without_git_only_the_window_is_used_not_older_history():
    a, b, c = "a" * 7, "b" * 7, "c" * 7
    rolls = [rollout(1, a, b), rollout(2, b, c)]  # a different release, not a reversal
    assert pick_release(rolls, never) is rolls[1]


def test_when_git_cannot_tell_for_one_rollout_the_window_rule_fills_in():
    a, b = "a" * 7, "b" * 7
    rolls = [rollout(1, a, b), rollout(2, b, a)]
    assert pick_release(rolls, lambda o, n: None) is rolls[0]


def test_the_same_commit_before_and_after_is_not_a_code_release():
    a, b = "a" * 7, "b" * 7
    rolls = [rollout(1, a, b), rollout(2, b, b)]  # a rollout that changed no code
    assert pick_release(rolls, never) is rolls[0]


def test_only_rollbacks_gives_none():
    a, b = "a" * 7, "b" * 7
    assert pick_release([rollout(1, b, a), rollout(2, a, b)], lambda o, n: True) is None
    assert pick_release([], never) is None


def test_rows_are_taken_in_time_order_whatever_the_input_order():
    a, b, c = "a" * 7, "b" * 7, "c" * 7
    rolls = [rollout(2, b, c), rollout(1, a, b)]
    assert pick_release(rolls, never) is rolls[0]
