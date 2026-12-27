"""The alert list of a recorded run, for devrun.

A bundle's own alerts[] holds only what was still active at capture. The Prometheus
alerts are therefore read from the ALERTS history: every (name, service) that reached
firing, dated when its condition first held. Alerts a person filed are added.

The rule is the evaluation's (eval/alerts.py), so that devrun builds the pack the
evaluation builds. Backend code never imports from eval/, hence a second copy;
eval/tests/test_alert_lists.py compares the two on every practice run.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime

from app.ai.pack_inputs import AlertInfo
from app.telemetry.collect import RawTelemetry
from app.telemetry.errors import TelemetryMissing
from app.telemetry.models import SERVICES
from app.telemetry.source import TelemetrySource

_Key = tuple[str, str]  # (alert name, service)


def _key(labels: dict[str, str]) -> _Key | None:
    name, service = labels.get("alertname"), labels.get("service_name")
    return (name, service) if name and service in SERVICES else None


def _from_history(raw: RawTelemetry) -> list[AlertInfo]:
    fired: dict[_Key, tuple[datetime, str]] = {}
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
    active: dict[_Key, list[tuple[datetime, float]]] = defaultdict(list)
    for series in raw.alert_for_state:
        if (key := _key(series.labels)) is not None:
            active[key] += [(p.at, p.value) for p in series.points]

    out = []
    for (name, service), (fired_at, severity) in fired.items():
        before = [s for s in active[(name, service)] if s[0] <= fired_at]
        started = datetime.fromtimestamp(max(before)[1], UTC) if before else fired_at
        out.append(
            AlertInfo(
                name=name, service=service, severity=severity, first_fired_at=started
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


def alerts_of(source: TelemetrySource, raw: RawTelemetry) -> list[AlertInfo]:
    """Once per (name, service), at its first firing; oldest first."""
    first: dict[_Key, AlertInfo] = {}
    for alert in sorted(
        [*_from_history(raw), *_filed_by_a_person(source)],
        key=lambda a: (a.first_fired_at, a.name, a.service),
    ):
        first.setdefault((alert.name, alert.service), alert)
    return list(first.values())
