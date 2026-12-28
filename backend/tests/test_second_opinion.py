"""The second opinion: every other suspect against the AI's answer, by the Challenge
rules. Pure on hand-made items, then the route on the throwaway database."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select
from test_challenge_api import COVERAGE, GAP, client, store  # noqa: F401
from test_challenge_rules import FULL, env_rollout, log, metric, request

from app.challenge.evidence import Evidence
from app.challenge.second_opinion import SecondOpinionOut, second_opinion, suspects
from app.core import domain
from app.db.models import Base

POOL = "database connection pool exhausted"
# A settings change, the errors after it and a log that names a setting.
BAD_SETTING = [
    env_rollout("order"),
    metric("order", "errors", 20, "20:00"),
    log("order", "invalid value for setting X_TIMEOUT_MS"),
]
# The same for the database: it fits "order" and "postgres" equally well.
LOST_DATABASE = [
    log("order", POOL),
    metric("order", "errors", 20, "20:00"),
    request(
        "error",
        ("order", "POST /orders", 500, 1.0, None),
        ("order", "SELECT shop", "error", 900.0, None),
    ),
]


def ask(answer, items):
    return second_opinion("inv", answer, Evidence(items, FULL))


def names(got):
    return [(r.service, r.category) for r in got.rivals]


def test_every_suspect_but_unknown_with_no_clear_fault_once():
    all_suspects = suspects()
    causes = len(domain.FAULT_CATEGORIES) - 2
    assert len(all_suspects) == len(set(all_suspects))
    assert len(all_suspects) == len(domain.SERVICES) * causes + 1
    assert [c for _, c in all_suspects].count("no_clear_fault") == 1
    assert "unknown" not in [c for _, c in all_suspects]


def test_a_rival_that_fits_better_disagrees():
    got = ask(("order", "cpu_saturation"), BAD_SETTING)
    assert got.status == "disagrees"
    assert names(got) == [("order", "config_error")]
    best = got.rivals[0]
    assert (best.found, best.total_signs) == (3, 4)
    assert "fits the evidence better" in best.text
    assert got.compared >= 1


def test_the_best_answer_agrees_and_shows_the_next_one():
    got = ask(("order", "config_error"), BAD_SETTING)
    assert got.status == "agrees"
    assert got.equal == 0
    assert got.rivals  # the best of the rest
    assert ("order", "config_error") not in names(got)


def test_a_tie_is_no_disagreement():
    got = ask(("order", "database_connectivity"), LOST_DATABASE)
    assert got.status == "agrees"
    assert ("postgres", "database_connectivity") in names(got)
    assert got.equal == len(got.rivals)


def test_all_rivals_that_tie_for_best_are_named():
    got = ask(("order", "cpu_saturation"), LOST_DATABASE)
    assert got.status == "disagrees"
    assert {
        ("order", "database_connectivity"),
        ("postgres", "database_connectivity"),
    } <= set(names(got))


def test_an_unknown_answer_cannot_be_compared():
    got = ask(("order", "unknown"), BAD_SETTING)
    assert (got.status, got.compared, got.equal, got.rivals) == (
        "cannot_compare",
        0,
        0,
        [],
    )


def test_without_evidence_nothing_can_be_compared():
    got = second_opinion("inv", ("order", "config_error"), Evidence([]))
    assert (got.status, got.compared, got.rivals) == ("cannot_compare", 0, [])


def test_no_clear_fault_has_no_service():
    services = ("gateway", "auth", "catalog", "order", "payment", "inventory")
    quiet = [
        metric(s, signal)
        for s in services
        for signal in ("errors", "latency", "traffic")
    ]
    got = ask(("order", "cpu_saturation"), quiet)
    assert names(got) == [(None, "no_clear_fault")]
    own = ask(("order", "no_clear_fault"), quiet)
    assert (None, "no_clear_fault") not in names(own)


def test_without_an_ai_answer_one_clear_suspect_is_named():
    got = ask(None, BAD_SETTING)
    assert got.status == "no_ai_answer"
    assert (got.compared, got.equal) == (0, 0)
    assert names(got) == [("order", "config_error")]
    assert "no AI answer" in got.rivals[0].text


@pytest.mark.parametrize(
    "items",
    [
        LOST_DATABASE,  # two on top
        [env_rollout("order"), metric("order", "errors", 20, "20:00")],  # 2 signs
        [],
    ],
)
def test_without_an_ai_answer_an_unclear_top_is_not_named(items):
    got = ask(None, items)
    assert (got.status, got.rivals) == ("no_ai_answer", [])


# ------------------------------------------------------------------ the route


def get(client, investigation_id):  # noqa: F811
    return client.get(f"/api/investigations/{investigation_id}/second-opinion")


ITEMS = [("E-M-001", "metric", "payment", GAP)]


def test_route_compares_the_stored_answer(client, sessions):  # noqa: F811
    inv = store(
        sessions,
        answer=("payment", "cpu_saturation"),
        items=ITEMS,
        coverage=COVERAGE,
    )
    got = get(client, inv)
    assert got.status_code == 200
    body = SecondOpinionOut.model_validate(got.json())
    assert body.investigation_id == inv
    assert body.status == "disagrees"
    assert ("payment", "network_latency") in names(body)


def test_route_reads_only(client, sessions):  # noqa: F811
    inv = store(sessions, items=ITEMS)

    def rows():
        with sessions() as session:
            return {
                t.name: session.scalar(select(func.count()).select_from(t))
                for t in Base.metadata.sorted_tables
            }

    before = rows()
    assert get(client, inv).status_code == 200
    assert rows() == before


@pytest.mark.parametrize("status", ["degraded", "failed"])
def test_route_without_an_ai_answer(client, sessions, status):  # noqa: F811
    inv = store(sessions, answer=None, status=status, items=ITEMS)
    got = get(client, inv)
    assert got.status_code == 200
    assert got.json()["status"] == "no_ai_answer"


def test_route_compares_an_answer_stored_before_the_run_failed(client, sessions):  # noqa: F811
    """The answer is committed before the run is marked done: a failure in between
    leaves a failed run whose answer the page still shows."""
    inv = store(
        sessions,
        answer=("payment", "cpu_saturation"),
        status="failed",
        items=ITEMS,
        coverage=COVERAGE,
    )
    assert get(client, inv).json()["status"] == "disagrees"


@pytest.mark.parametrize(
    "status", ["queued", "collecting", "scoring", "gemini", "verifying"]
)
def test_route_on_an_unfinished_investigation_is_409(client, sessions, status):  # noqa: F811
    got = get(client, store(sessions, answer=None, status=status))
    assert got.status_code == 409
    assert got.json()["error"]["code"] == "investigation_running"


@pytest.mark.parametrize("bad", ["nope", str(uuid.uuid4())])
def test_route_unknown_investigation_is_404(client, bad):  # noqa: F811
    got = get(client, bad)
    assert got.status_code == 404
    assert got.json() == {
        "error": {"code": "not_found", "message": "investigation not found"}
    }
