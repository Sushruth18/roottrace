"""One poll of Prometheus alerts into the intake (app/ingest/alerts.py).

Alerts are read only through SK's TelemetrySource (`prom_alerts()`), so the same code
runs live and on a frozen bundle. Only `state == "firing"` is ingested. A prometheus
alert that is firing here but missing from the answer is resolved. No answer
(TelemetryMissing) changes nothing: "unknown" is not "resolved".

The worker runs this as the recurring "poll_alerts" job (app/workers/handlers.py).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, text

from app.config import Settings
from app.core import domain
from app.db.models import Alert
from app.db.session import SessionFactory
from app.ingest.alerts import (
    MAX_DESCRIPTION_CHARS,
    MAX_LABEL_VALUE_CHARS,
    AlertIn,
    fingerprint,
    ingest_alert,
    resolve_alert,
)
from app.telemetry import TelemetryMissing, TelemetrySource, get_telemetry_source
from app.telemetry.models import Alert as PromAlert

logger = logging.getLogger(__name__)

_LOCK_KEY = 0x52545F504F4C4C53  # "RT_POLLS": one poll at a time, across workers


@dataclass(frozen=True)
class PollResult:
    firing: int = 0  # firing alerts in the answer
    pending: int = 0  # ignored
    new: int = 0
    duplicates: int = 0
    resolved: int = 0
    skipped: int = 0  # firing, but not usable (unknown service, ...)
    unavailable: str | None = None  # why there was no answer


def to_alert_in(alert: PromAlert, default_severity: str) -> AlertIn:
    """Map one Prometheus alert. Raises ValueError if it cannot be taken."""
    service = alert.labels.get("service_name")
    if service not in domain.SERVICES:
        raise ValueError(f"service_name {service!r} is not a RootTrace service")
    severity = alert.labels.get("severity", "").lower()
    if severity not in domain.ALERT_SEVERITIES:
        severity = default_severity
    summary = alert.annotations.get("summary") or alert.annotations.get("description")
    return AlertIn(
        name=alert.name,
        service=service,
        severity=severity,
        description=(summary or "").replace("\x00", "")[:MAX_DESCRIPTION_CHARS],
        # AlertIn keeps the allowed keys only.
        labels={k: v[:MAX_LABEL_VALUE_CHARS] for k, v in alert.labels.items()},
        source="prometheus",
        starts_at=alert.active_at,
    )


class AlertPoller:
    """Keeps the telemetry source and what has already been logged between polls."""

    def __init__(
        self,
        settings: Settings,
        source_factory: Callable[[Settings], TelemetrySource] = get_telemetry_source,
    ) -> None:
        self.settings = settings
        self._source_factory = source_factory
        self._source: TelemetrySource | None = None
        self._unavailable = False
        self._skipped: set[tuple[str, str]] = set()

    @property
    def source(self) -> TelemetrySource:
        if self._source is None:  # built on first use: a bundle is read once
            self._source = self._source_factory(self.settings)
        return self._source

    def poll(
        self, sessions: SessionFactory, *, received_at: datetime | None = None
    ) -> PollResult | None:
        """Poll once. None if another poll is running (nothing was done).

        `received_at` replays recorded arrival times; by default the database clock.
        """
        with sessions.begin() as guard:  # holds the lock until the poll is over
            locked = guard.scalar(
                text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": _LOCK_KEY}
            )
            if not locked:
                logger.info("poll_alerts: another poll is running; skipped")
                return None
            return self._poll(sessions, received_at)

    def _poll(
        self, sessions: SessionFactory, received_at: datetime | None
    ) -> PollResult:
        source = self.source
        answer = source.prom_alerts()
        if isinstance(answer, TelemetryMissing):
            if not self._unavailable:  # once per outage, not every poll
                logger.warning(
                    "poll_alerts: no alerts from Prometheus (%s); nothing is resolved "
                    "and manual alerts still work. Not repeated until it answers.",
                    answer.reason,
                )
                self._unavailable = True
            return PollResult(unavailable=answer.reason)
        if self._unavailable:
            logger.info("poll_alerts: Prometheus answers again")
            self._unavailable = False

        firing = [alert for alert in answer if alert.state == "firing"]
        items = self._map(firing)
        # Oldest first: it names the incident and sets its window.
        items.sort(key=lambda item: (item.starts_at, item.service, item.name))
        resolved = self._resolve_gone(
            sessions, {fingerprint(item) for item in items}, source.now()
        )

        new = duplicates = 0
        for item in items:
            # One transaction each: intake holds a lock until the commit.
            with sessions.begin() as session:
                result = ingest_alert(
                    session, item, settings=self.settings, now=received_at
                )
            if result.duplicate:
                duplicates += 1
            else:
                new += 1

        summary = PollResult(
            firing=len(firing),
            pending=sum(alert.state == "pending" for alert in answer),
            new=new,
            duplicates=duplicates,
            resolved=resolved,
            skipped=len(firing) - len(items),
        )
        logger.info(
            "poll_alerts: firing=%d pending=%d new=%d duplicates=%d resolved=%d "
            "skipped=%d",
            summary.firing,
            summary.pending,
            summary.new,
            summary.duplicates,
            summary.resolved,
            summary.skipped,
        )
        return summary

    def _map(self, firing: list[PromAlert]) -> list[AlertIn]:
        items: list[AlertIn] = []
        skipped: set[tuple[str, str]] = set()
        for alert in firing:
            try:
                items.append(to_alert_in(alert, self.settings.alert_default_severity))
            except ValueError as exc:  # includes pydantic's ValidationError
                key = (alert.name, alert.labels.get("service_name", ""))
                skipped.add(key)
                if key not in self._skipped:  # once while it keeps firing
                    reason = " ".join(str(exc).split())[:300]
                    logger.warning(
                        "poll_alerts: skipping alert %r: %s", alert.name, reason
                    )
        self._skipped = skipped
        return items

    def _resolve_gone(
        self, sessions: SessionFactory, present: set[str], at: datetime
    ) -> int:
        with sessions() as session:
            firing = set(
                session.scalars(
                    select(Alert.fingerprint).where(
                        Alert.source == "prometheus", Alert.status == "firing"
                    )
                )
            )
        resolved = 0
        for print_ in sorted(firing - present):
            with sessions.begin() as session:
                alert = resolve_alert(session, print_, at)
            if alert is not None:
                resolved += 1
                logger.info(
                    "poll_alerts: resolved %r on %s (%s)",
                    alert.name,
                    alert.service,
                    alert.incident_id,
                )
        return resolved
