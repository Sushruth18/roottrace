"""scripts/second_opinion_replay.py: what is counted. No recording is opened here."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import second_opinion_replay as replay

from app.core import domain

RIGHT = ("order", "config_error")


def stored(run_id, service=None, category=None):
    hypotheses = []
    if service:
        hypotheses = [SimpleNamespace(rank=1, service=service, category=category)]
    return SimpleNamespace(run_id=run_id, hypotheses=hypotheses)


def test_wrong_pairs_leave_out_no_clear_fault_and_the_accepted_ones():
    pairs = replay.wrong_pairs({RIGHT})
    every = len(domain.SERVICES) * (len(domain.FAULT_CATEGORIES) - 1)
    assert len(pairs) == every - 1
    assert RIGHT not in pairs
    assert "no_clear_fault" not in {c for _, c in pairs}


def test_only_answers_that_name_a_cause_are_counted():
    accepted = {"a": {RIGHT}, "b": {RIGHT}}
    answers = [
        stored("a", *RIGHT),
        stored("a", "payment", "pod_failure"),
        stored("b", "order", "unknown"),
        stored("b", "order", "no_clear_fault"),
        stored("b"),  # degraded: no hypothesis
    ]
    got = replay.tally(answers, accepted, lambda run, suspect: suspect != RIGHT)
    assert got == replay.Tally(right=1, right_flagged=0, wrong=1, wrong_flagged=1)


def test_the_report_says_what_the_numbers_are_not():
    empty = replay.Tally(0, 0, 0, 0)
    text = replay.render(
        {name: {"RT": empty, "B1": empty} for name in ("core", "v2")},
        {name: replay.Pairs(0, 0, 0, 0, 0, 0) for name in ("core", "v2")},
    )
    said = " ".join(text.split())  # the report wraps its lines
    assert "written after seeing the recordings" in said
    assert "held-out part only for the original rules" in said
