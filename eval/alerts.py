"""The one alert list every system gets from a bundle.

Prometheus alerts come from the ALERTS history, not from the bundle's alerts[], which
holds only what was still active at capture: every (name, service) that reached firing,
dated when its condition first held (activeAt, the time RootTrace's own intake records).
To these are added the alerts a person filed (labels.source "manual" in alerts[]).

Only name, service, severity and first_fired_at come out. Labels and descriptions stay
behind: they can say how a run was made.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime

from app.ai.pack_inputs import AlertInfo
from app.telemetry.collect import RawTelemetry
from app.telemetry.errors import TelemetryMissing
from app.telemetry.models import SERVICES
from app.telemetry.source import TelemetrySource


@dataclass(frozen=True)
class DerivedAlerts:
    alerts: tuple[AlertInfo, ...]  # oldest first
    derivation: str  # "history" | "manual" | "history+manual" | "none"


def _key(labels: dict[str, str]) -> tuple[str, str] | None:
    name, service = labels.get("alertname"), labels.get("service_name")
    return (name, service) if name and service in SERVICES else None


def _from_history(raw: RawTelemetry) -> list[AlertInfo]:
    fired: dict[tuple[str, str], tuple[datetime, str]] = {}
    for series in raw.alert_series:
        key = _key(series.labels)
        if key is None or series.labels.get("alertstate") != "firing":
            continue
        if not series.points:
            continue
        at = min(p.at for p in series.points)
        if key not in fired or at < fired[key][0]:
            fired[key] = (at, series.labels.get("severity") or "warning")

    # ALERTS_FOR_STATE: at each sample, when the current activation began.
    active: dict[tuple[str, str], list[tuple[datetime, float]]] = defaultdict(list)
    for series in raw.alert_for_state:
        if (key := _key(series.labels)) is not None:
            active[key] += [(p.at, p.value) for p in series.points]

    out = []
    for (name, service), (fired_at, severity) in fired.items():
        before = [s for s in active[(name, service)] if s[0] <= fired_at]
        started = datetime.fromtimestamp(max(before)[1], UTC) if before else fired_at
        out.append(
            AlertInfo(
                name=name,
                service=service,
                severity=severity,
                first_fired_at=started,
            )
        )
    return out


def _filed_by_a_person(source: TelemetrySource) -> list[AlertInfo]:
    answer = source.prom_alerts()
    if isinstance(answer, TelemetryMissing):
        return []
    return [
        AlertInfo(
            name=a.name,
            service=a.labels["service_name"],
            severity=a.labels.get("severity") or "warning",
            first_fired_at=a.active_at,
        )
        for a in answer
        if a.labels.get("source") == "manual"
        and a.labels.get("service_name") in SERVICES
        and a.active_at is not None
    ]


def derive_alerts(source: TelemetrySource, raw: RawTelemetry) -> DerivedAlerts:
    found = {"history": _from_history(raw), "manual": _filed_by_a_person(source)}
    first: dict[tuple[str, str], AlertInfo] = {}
    for alert in sorted(
        (a for alerts in found.values() for a in alerts),
        key=lambda a: (a.first_fired_at, a.name, a.service),
    ):
        first.setdefault((alert.name, alert.service), alert)
    derivation = "+".join(name for name, alerts in found.items() if alerts) or "none"
    return DerivedAlerts(tuple(first.values()), derivation)
