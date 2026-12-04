"""Service topology: Jaeger's dependency graph for the window, else the static file."""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from app.telemetry.errors import TelemetryMissing
from app.telemetry.models import SERVICES, Dependency, Edge, Topology, utc

if TYPE_CHECKING:
    from app.telemetry.source import TelemetrySource

STATIC_FILE = Path(__file__).with_name("topology.yaml")


@lru_cache
def static_edges() -> tuple[Edge, ...]:
    doc = yaml.safe_load(STATIC_FILE.read_text(encoding="utf-8"))
    edges = [
        Edge(caller=caller, callee=callee)
        for caller, callees in (doc.get("edges") or {}).items()
        for callee in callees or []
    ]
    for e in edges:
        if e.caller not in SERVICES or e.callee not in SERVICES:
            raise ValueError(
                f"topology.yaml: unknown service in {e.caller} -> {e.callee}"
            )
    return tuple(sorted(edges, key=lambda e: (e.caller, e.callee)))


def get_topology(source: TelemetrySource, start: datetime, end: datetime) -> Topology:
    """Jaeger's dependencies for [start, end] when it has any (edges between known
    services only), else the static topology. `source` says which was used."""
    return topology_from(source.jaeger_dependencies(end, utc(end) - utc(start)))


def topology_from(deps: list[Dependency] | TelemetryMissing) -> Topology:
    """The same rule for dependencies already asked for."""
    if not isinstance(deps, TelemetryMissing):
        edges = sorted(
            {
                Edge(caller=d.parent, callee=d.child)
                for d in deps
                if d.parent in SERVICES and d.child in SERVICES and d.parent != d.child
            },
            key=lambda e: (e.caller, e.callee),
        )
        if edges:
            return Topology(
                edges=edges,
                source="jaeger",
                note="Jaeger dependency graph for the window (HTTP calls only; "
                "no database edges)",
            )
        reason = "Jaeger returned no dependencies for the window"
    else:
        reason = f"Jaeger dependencies missing ({deps.reason})"
    return Topology(
        edges=list(static_edges()), source="static", note=f"static topology: {reason}"
    )
