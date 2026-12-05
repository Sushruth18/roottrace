"""Alert intake: the ONE code path for all three sources.

    prometheus   the poller (workers/handlers.py, not built yet)
    manual       POST /api/alerts
    k8s          platform alerts from the change watcher (platform_alerts.py)

`ingest_alert` stores the alert, puts it in an incident and, if RT_AUTO_INVESTIGATE
is on, enqueues "investigate". A k8s warning (ProbeFailing) may join an incident but
never opens one or starts an investigation: with nothing to join it is held
(incident_id NULL), and the next other alert that opens an incident near it in time
and in the service graph takes it in. Like `enqueue()`, it does NOT commit: the caller does,
and should do so at once, because intake holds a transaction-wide advisory lock that
makes every other intake wait. The lock is what stops two alerts that arrive together
from creating two incidents. It relies on READ COMMITTED (the Postgres default).

Never calls Kubernetes or Gemini.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from sqlalchemy import event, func, or_, select, text
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core import domain
from app.db.models import (
    INCIDENT_ID_DEFAULT,
    Alert,
    Incident,
    Investigation,
    Service,
)
from app.ingest.grouping import (
    IncidentState,
    build_graph,
    choose_incident,
    services_within,
)
from app.investigations.service import start_investigation

logger = logging.getLogger(__name__)

MAX_NAME_CHARS = 128  # alerts.name
MAX_DESCRIPTION_CHARS = 2000
MAX_LABEL_VALUE_CHARS = 200
# Labels that are stored. Any other label is dropped.
ALLOWED_LABELS = frozenset(
    {
        "alertname",
        "service_name",
        "severity",
        "namespace",
        "deployment",
        "container",
        "reason",
        "kind",
        "pod",
        "instance",
        "value",
    }
)
# Stored, but left out of the fingerprint: they change while the problem stays the same.
VOLATILE_LABELS = frozenset({"pod", "instance", "value"})

INVESTIGATION_WINDOW = timedelta(minutes=15)  # window_start = first alert minus this
REINVESTIGATE_AFTER = timedelta(minutes=2)
# A k8s alert with this severity may join an incident but not open one.
HELD_SOURCE, HELD_SEVERITY = "k8s", "warning"
HELD_MESSAGE = "held: k8s warning cannot open an incident"
_LOCK_KEY = 0x52545F494E474553  # "RT_INGES": any fixed bigint nobody else uses
_PENDING_EVENTS = "rt_pending_events"  # key in Session.info

Severity = Literal[domain.ALERT_SEVERITIES]
ServiceName = Literal[domain.SERVICES]
Source = Literal[domain.ALERT_SOURCES]


def _storable(value: str) -> str:
    """Postgres text cannot hold NUL or unpaired surrogates."""
    if "\x00" in value or any("\ud800" <= char <= "\udfff" for char in value):
        raise ValueError("contains characters that cannot be stored")
    return value


def _utc_in_range(value: datetime) -> datetime:
    # Far-off years would overflow the window arithmetic.
    if not 2000 <= value.year < 2100:
        raise ValueError("must be between the years 2000 and 2099")
    return value.astimezone(UTC)


AlertName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=MAX_NAME_CHARS, strict=True
    ),
    AfterValidator(_storable),
]
Description = Annotated[
    str,
    StringConstraints(max_length=MAX_DESCRIPTION_CHARS),
    AfterValidator(_storable),
]
StartsAt = Annotated[AwareDatetime, AfterValidator(_utc_in_range)]


class AlertIn(BaseModel):
    """One alert as a source reports it."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    name: AlertName
    service: ServiceName
    severity: Severity
    description: Description = ""
    labels: dict[str, str] = Field(default_factory=dict)
    source: Source
    starts_at: StartsAt | None = None  # required unless source is "manual"

    @field_validator("labels", mode="before")
    @classmethod
    def _keep_allowed_labels(cls, value: Any) -> Any:
        # Dropped before type checks: sources send many labels we never look at.
        if isinstance(value, dict):
            return {k: v for k, v in value.items() if k in ALLOWED_LABELS}
        return value

    @field_validator("labels")
    @classmethod
    def _check_label_values(cls, value: dict[str, str]) -> dict[str, str]:
        for key, item in value.items():
            if len(item) > MAX_LABEL_VALUE_CHARS:
                raise ValueError(
                    f"label {key} is longer than {MAX_LABEL_VALUE_CHARS} characters"
                )
            _storable(item)
        return value

    @model_validator(mode="after")
    def _require_starts_at(self) -> AlertIn:
        if self.starts_at is None and self.source != "manual":
            raise ValueError(f"starts_at is required for source {self.source}")
        return self


@dataclass(frozen=True)
class IngestResult:
    alert: Alert
    incident: Incident | None  # None for a held alert (or a duplicate of one)
    created_incident: bool = False
    duplicate: bool = False
    held: bool = False  # a k8s warning with no incident to join: incident_id NULL


def fingerprint(alert_in: AlertIn, *, nonce: str | None = None) -> str:
    """sha256 over alert name, service and the sorted non-volatile labels.

    Manual alerts also get a nonce, so each submission is a new alert: a person may
    submit the same thing twice on purpose. Pass `nonce` only to reproduce one.
    """
    parts: list[Any] = [
        alert_in.name,
        alert_in.service,
        sorted((k, v) for k, v in alert_in.labels.items() if k not in VOLATILE_LABELS),
    ]
    if alert_in.source == "manual":
        parts.append(nonce or uuid.uuid4().hex)
    encoded = json.dumps(parts, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


# ------------------------------------------------------------------ events
# Internal events (core/domain.EVENT_NAMES) are log lines for now; SSE comes later.
# They, and intake's other log lines, are written only once the transaction commits.


def _emit_later(session: Session, event_name: str, /, **fields: Any) -> None:
    session.info.setdefault(_PENDING_EVENTS, []).append((event_name, fields))


@event.listens_for(Session, "after_commit")
def _emit_pending(session: Session) -> None:
    for event_name, fields in session.info.pop(_PENDING_EVENTS, ()):
        # JSON keeps names from outside from breaking or forging log lines.
        logger.info("%s %s", event_name, json.dumps(fields, sort_keys=True))


@event.listens_for(Session, "after_rollback")
def _drop_pending(session: Session) -> None:
    session.info.pop(_PENDING_EVENTS, None)


# ------------------------------------------------------------------ intake


def _lock(session: Session) -> None:
    """Serialize intake until the caller commits or rolls back."""
    session.execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_KEY}
    ).close()


def _firing_alert(session: Session, print_: str) -> Alert | None:
    return session.scalars(
        select(Alert)
        .where(Alert.fingerprint == print_, Alert.status == "firing")
        .order_by(Alert.starts_at.desc())
        .limit(1)
    ).first()


def _log_received(session: Session, alert: Alert) -> None:
    _emit_later(
        session,
        "alert.received",
        alert_id=str(alert.id),
        incident_id=alert.incident_id,
        name=alert.name,
        service=alert.service,
        severity=alert.severity,
        source=alert.source,
    )


def ingest_alert(
    session: Session,
    alert_in: AlertIn,
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> IngestResult:
    """Store an alert and group it into an incident. Does NOT commit.

    A prometheus or k8s alert whose fingerprint is already firing is not inserted
    again (duplicate=True, nothing changes). `now` is the time the alert was
    received; it defaults to the database clock and exists for tests.
    """
    settings = settings or get_settings()
    _lock(session)
    # Read after the lock, so that arrival times are in the order intake happens.
    now = now or session.scalar(select(func.clock_timestamp()))
    starts_at = alert_in.starts_at or now
    print_ = fingerprint(alert_in)

    if alert_in.source != "manual":
        existing = _firing_alert(session, print_)
        if existing is None:
            # (fingerprint, starts_at) is unique. The same firing reported again after
            # we resolved it means the resolve was early: reopen the row.
            existing = session.scalars(
                select(Alert).where(
                    Alert.fingerprint == print_, Alert.starts_at == starts_at
                )
            ).one_or_none()
            if existing is not None:
                existing.status = "firing"
                existing.ends_at = None
                session.flush()
                _log_received(session, existing)
        if existing is not None:
            return IngestResult(existing, existing.incident, duplicate=True)

    incident = _find_incident(session, alert_in.service, now, settings)
    created = held = False
    attached: list[Alert] = []
    if incident is not None:
        _join(incident, alert_in, now)
    elif can_open_incident(alert_in):
        attached = _held_alerts(session, alert_in.service, now, settings)
        incident = _new_incident(session, alert_in, starts_at, now, attached)
        created = True
    else:
        held = True

    alert = Alert(
        fingerprint=print_,
        name=alert_in.name,
        service=alert_in.service,
        severity=alert_in.severity,
        description=alert_in.description,
        labels=dict(alert_in.labels),
        source=alert_in.source,
        starts_at=starts_at,
        received_at=now,
        status="firing",
        incident=incident,
    )
    session.add(alert)
    session.flush()

    _log_received(session, alert)
    if held:
        _emit_later(session, HELD_MESSAGE, name=alert.name, service=alert.service)
    if created:
        _emit_later(
            session,
            "incident.created",
            incident_id=incident.id,
            severity=incident.severity,
            title=incident.title,
        )
    if attached:
        _emit_later(
            session,
            "held alerts attached",
            incident_id=incident.id,
            alert_ids=[str(a.id) for a in attached],
        )
    if (
        settings.auto_investigate
        and incident is not None
        and can_open_incident(alert_in)
    ):
        _maybe_investigate(session, incident.id, created, now, settings)
    return IngestResult(alert, incident, created_incident=created, held=held)


def can_open_incident(alert_in: AlertIn) -> bool:
    """False for a k8s warning: it may join an incident, never open or investigate one.

    A failing probe alone is too weak a signal (in S7 it came two minutes before the
    first error alert, and again when the rollback replaced the pods).
    """
    return (alert_in.source, alert_in.severity) != (HELD_SOURCE, HELD_SEVERITY)


def resolve_alert(session: Session, fingerprint: str, at: datetime) -> Alert | None:
    """Mark the firing alert with this fingerprint resolved. Does NOT commit.

    Returns it, or None if nothing with this fingerprint is firing. The incident is
    left as it is: closing incidents is a separate decision.
    """
    _lock(session)
    alert = _firing_alert(session, fingerprint)
    if alert is not None:
        alert.status = "resolved"
        alert.ends_at = at
        session.flush()
    return alert


# ------------------------------------------------------------------ incidents


def _find_incident(
    session: Session, service: str, now: datetime, settings: Settings
) -> Incident | None:
    window = timedelta(seconds=settings.group_window_s)
    recent = (
        select(Alert.incident_id)
        .join(Incident, Incident.id == Alert.incident_id)
        .where(Incident.status != "resolved", Alert.received_at >= now - window)
    )
    rows = session.execute(
        select(Alert.incident_id, Alert.service, func.max(Alert.received_at))
        .where(Alert.incident_id.in_(recent))
        .group_by(Alert.incident_id, Alert.service)
    ).all()
    if not rows:
        return None

    services: dict[str, set[str]] = {}
    last_alert: dict[str, datetime] = {}
    for incident_id, name, received_at in rows:
        services.setdefault(incident_id, set()).add(name)
        last_alert[incident_id] = max(
            received_at, last_alert.get(incident_id, received_at)
        )

    chosen = choose_incident(
        _service_graph(session),
        [
            IncidentState(incident_id, frozenset(names), last_alert[incident_id])
            for incident_id, names in services.items()
        ],
        service,
        now,
        window=window,
        max_hops=settings.group_max_hops,
    )
    if chosen is None:
        return None
    return session.get(Incident, chosen, populate_existing=True)


def _service_graph(session: Session) -> dict[str, frozenset[str]]:
    depends_on = {
        name: deps
        for name, deps in session.execute(select(Service.name, Service.depends_on))
    }
    if not depends_on:
        logger.warning(
            "the services table is empty, so only same-service alerts group "
            "(run `make rt-seed`)"
        )
    return build_graph(depends_on)


def _held_alerts(
    session: Session, service: str, now: datetime, settings: Settings
) -> list[Alert]:
    """Held k8s warnings an incident opened now by an alert on `service` takes in.

    Same rule as joining: received within the window, on a service within
    `group_max_hops`; still firing, or resolved within the window.
    """
    since = now - timedelta(seconds=settings.group_window_s)
    near = services_within(_service_graph(session), service, settings.group_max_hops)
    return list(
        session.scalars(
            select(Alert)
            .where(
                Alert.incident_id.is_(None),
                Alert.source == HELD_SOURCE,
                Alert.severity == HELD_SEVERITY,
                Alert.received_at >= since,
                Alert.received_at <= now,
                Alert.service.in_(near),
                or_(Alert.status == "firing", Alert.ends_at >= since),
            )
            .order_by(Alert.received_at, Alert.id)
        )
    )


def _next_incident_id(session: Session) -> str:
    """The next "INC-0001" from the sequence, skipping ids that were set by hand."""
    while True:
        candidate = session.scalar(text(f"SELECT {INCIDENT_ID_DEFAULT}"))
        if session.get(Incident, candidate) is None:
            return candidate


def _new_incident(
    session: Session,
    alert_in: AlertIn,
    starts_at: datetime,
    now: datetime,
    held: list[Alert],
) -> Incident:
    """The opening alert names it; held alerts it takes in widen its window back."""
    first = min([starts_at, *(alert.starts_at for alert in held)])
    services = list(dict.fromkeys([alert_in.service, *(a.service for a in held)]))
    incident = Incident(
        id=_next_incident_id(session),
        title=f"{alert_in.name} on {alert_in.service}",
        status="open",
        severity=max([alert_in.severity, *(a.severity for a in held)], key=_rank),
        window_start=first - INVESTIGATION_WINDOW,
        window_end=None,
        services=[service for service in services if service],
        opened_at=now,
        created_at=now,
        updated_at=now,
    )
    session.add(incident)
    session.flush()
    for alert in held:
        alert.incident = incident
    session.flush()
    return incident


def _rank(severity: str | None) -> int:
    if severity in domain.ALERT_SEVERITIES:
        return domain.ALERT_SEVERITIES.index(severity)
    return -1


def _join(incident: Incident, alert_in: AlertIn, now: datetime) -> None:
    if _rank(alert_in.severity) > _rank(incident.severity):
        incident.severity = alert_in.severity
    if alert_in.service not in incident.services:
        incident.services = [*incident.services, alert_in.service]
    incident.updated_at = now


def _maybe_investigate(
    session: Session,
    incident_id: str,
    created: bool,
    now: datetime,
    settings: Settings,
) -> None:
    if not created:
        last = session.scalar(
            select(func.max(Investigation.created_at)).where(
                Investigation.incident_id == incident_id
            )
        )
        if last is not None and now - last <= REINVESTIGATE_AFTER:
            return
    start_investigation(
        session,
        incident_id,
        reason=None,
        trigger="auto",
        settings=settings,
        now=now,
    )
