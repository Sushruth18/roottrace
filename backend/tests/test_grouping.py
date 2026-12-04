"""Grouping as pure logic: the blueprint topology and times, no database."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.db.seed import SERVICE_DEPENDENCIES
from app.ingest.grouping import (
    IncidentState,
    build_graph,
    choose_incident,
    services_within,
)

GRAPH = build_graph(SERVICE_DEPENDENCIES)
T = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
WINDOW = timedelta(minutes=5)


def group(arrivals: list[tuple[str, float]]) -> list[list[str]]:
    """Feed (service, seconds after T) alerts in order; return the incidents."""
    states: list[IncidentState] = []
    incidents: dict[str, list[str]] = {}
    for service, seconds in arrivals:
        at = T + timedelta(seconds=seconds)
        chosen = (
            choose_incident(GRAPH, states, service, at, window=WINDOW, max_hops=2)
            or f"INC-{len(incidents) + 1:04d}"
        )
        incidents.setdefault(chosen, []).append(service)
        states = [s for s in states if s.id != chosen]
        states.append(IncidentState(chosen, frozenset(incidents[chosen]), at))
    return list(incidents.values())


def test_graph_is_undirected():
    assert "gateway" in GRAPH["order"] and "order" in GRAPH["gateway"]
    assert GRAPH["payment"] == {"order"}
    assert services_within(GRAPH, "payment", 0) == {"payment"}
    assert services_within(GRAPH, "payment", 1) == {"payment", "order"}


@pytest.mark.parametrize(
    "first, second",
    [
        ("payment", "payment"),  # same service
        ("order", "payment"),  # 1 hop
        ("payment", "order"),  # 1 hop, against the call direction
        ("gateway", "payment"),  # 2 hops via order
        ("catalog", "order"),  # 2 hops via gateway or postgres
    ],
)
def test_near_services_join(first, second):
    assert group([(first, 0), (second, 60)]) == [[first, second]]


@pytest.mark.parametrize(
    "first, second",
    [("catalog", "payment"), ("payment", "catalog"), ("auth", "postgres")],
)
def test_three_hops_do_not_join(first, second):
    assert group([(first, 0), (second, 1)]) == [[first], [second]]


def test_any_service_in_the_incident_counts():
    # postgres is 3 hops from auth but 1 from order.
    assert group([("auth", 0), ("order", 1), ("postgres", 2)]) == [
        ["auth", "order", "postgres"]
    ]


def test_window():
    assert group([("order", 0), ("order", 300)]) == [["order", "order"]]
    assert group([("order", 0), ("order", 301)]) == [["order"], ["order"]]
    # Measured from the newest alert, so a steady storm stays one incident.
    assert len(group([("order", 0), ("order", 250), ("order", 500)])) == 1


def test_s7_cascade_is_one_incident():
    assert group([("gateway", 0), ("order", 15), ("payment", 45)]) == [
        ["gateway", "order", "payment"]
    ]


def test_payment_and_catalog_are_two_incidents():
    assert group([("payment", 0), ("catalog", 10)]) == [["payment"], ["catalog"]]


def _state(id: str, seconds: float, service: str = "order") -> IncidentState:
    return IncidentState(id, frozenset({service}), T + timedelta(seconds=seconds))


@pytest.mark.parametrize(
    "candidates, expected",
    [
        # most recent alert wins, whatever the id
        ([_state("INC-0001", 0), _state("INC-0002", 10)], "INC-0002"),
        # then the lowest id
        ([_state("INC-0007", 10), _state("INC-0003", 10)], "INC-0003"),
        # lowest by number, not by spelling
        ([_state("INC-10000", 10), _state("INC-9999", 10)], "INC-9999"),
        # a newer incident that is too far away does not compete
        ([_state("INC-0001", 0), _state("INC-0002", 10, "auth")], "INC-0001"),
        ([], None),
    ],
)
def test_tie_break(candidates, expected):
    chosen = choose_incident(
        GRAPH,
        candidates,
        "payment",
        T + timedelta(seconds=20),
        window=WINDOW,
        max_hops=2,
    )
    assert chosen == expected
