"""Which incident does a new alert belong to? Pure logic: a graph and times, no I/O.

An incident qualifies if it received an alert within the window AND the new alert's
service is within `max_hops` of ANY service already in it, in the UNDIRECTED
dependency graph. Of several, the one with the most recent alert wins, then the
lowest id. The caller passes only unresolved incidents.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

Graph = Mapping[str, frozenset[str]]


@dataclass(frozen=True)
class IncidentState:
    """What grouping needs to know about an unresolved incident."""

    id: str
    services: frozenset[str]
    last_alert_at: datetime  # when its newest alert was received


def build_graph(depends_on: Mapping[str, Iterable[str]]) -> dict[str, frozenset[str]]:
    """Undirected adjacency from `service -> services it calls`."""
    neighbours: dict[str, set[str]] = {}
    for service, dependencies in depends_on.items():
        neighbours.setdefault(service, set())
        for dependency in dependencies:
            neighbours[service].add(dependency)
            neighbours.setdefault(dependency, set()).add(service)
    return {service: frozenset(others) for service, others in neighbours.items()}


def services_within(graph: Graph, service: str, max_hops: int) -> frozenset[str]:
    """`service` itself and every service at most `max_hops` edges away."""
    seen = {service}
    frontier = {service}
    for _ in range(max_hops):
        frontier = {n for s in frontier for n in graph.get(s, ())} - seen
        if not frontier:
            break
        seen |= frontier
    return frozenset(seen)


def incident_number(incident_id: str) -> tuple[int, str]:
    """Sort key by number: "INC-9999" comes before "INC-10000"."""
    return len(incident_id), incident_id


def choose_incident(
    graph: Graph,
    candidates: Iterable[IncidentState],
    service: str,
    at: datetime,
    *,
    window: timedelta,
    max_hops: int,
) -> str | None:
    """The id of the incident an alert on `service` received at `at` joins, or None."""
    near = services_within(graph, service, max_hops)
    qualifying = [
        c for c in candidates if at - c.last_alert_at <= window and c.services & near
    ]
    if not qualifying:
        return None
    newest = max(c.last_alert_at for c in qualifying)
    return min(
        (c.id for c in qualifying if c.last_alert_at == newest), key=incident_number
    )
