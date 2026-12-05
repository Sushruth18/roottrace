"""Auto-close recurring job and close_stale_incidents service tests."""

from __future__ import annotations

import queue
from datetime import UTC, datetime, timedelta

import psycopg
from sqlalchemy.engine import make_url

from app.core import events
from app.db.models import Alert, Incident, Investigation, Job
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.investigations.service import (
    DEFAULT_AUTO_CLOSE_GRACE,
    close_stale_incidents,
    start_investigation,
)
from app.workers.handlers import register_handlers
from app.workers.jobs import enqueue
from app.workers.loop import claim_job, run_job

T0 = datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC)


def _seed_incident_with_alerts(
    session,
    *,
    incident_id: str,
    service: str,
    alert_specs: list[tuple[str, str, datetime | None]],
) -> Incident:
    inc = Incident(
        id=incident_id,
        title=f"{alert_specs[0][0]} on {service}",
        status="open",
        severity="critical",
        window_start=T0 - timedelta(minutes=30),
        window_end=T0 - timedelta(minutes=10),
    )
    session.add(inc)
    session.flush()
    for idx, (name, status, ends_at) in enumerate(alert_specs):
        session.add(
            Alert(
                incident_id=inc.id,
                name=name,
                service=service,
                severity="critical",
                status=status,
                source="prometheus",
                fingerprint=f"{inc.id}-{idx}",
                starts_at=T0 - timedelta(minutes=30),
                ends_at=ends_at,
                received_at=T0 - timedelta(minutes=30),
            )
        )
    session.flush()
    return inc


def test_close_stale_incidents_respects_grace_firing_active_inv_and_no_events(
    sessions, make_settings
):
    settings = make_settings(auto_investigate=False)
    grace = DEFAULT_AUTO_CLOSE_GRACE  # 10 minutes
    now = T0

    with sessions.begin() as session:
        seed_services(session)

        # 1. Eligible: resolved alert ended exactly 10 min ago -> should close
        inc_ready = _seed_incident_with_alerts(
            session,
            incident_id="INC-9001",
            service="payment",
            alert_specs=[("HighErrorRate", "resolved", now - grace)],
        )

        # 2. Too recent: resolved 9m59s ago -> stays open
        inc_recent = _seed_incident_with_alerts(
            session,
            incident_id="INC-9002",
            service="catalog",
            alert_specs=[
                ("HighErrorRate", "resolved", now - timedelta(minutes=15)),
                (
                    "HighLatency",
                    "resolved",
                    now - grace + timedelta(seconds=1),
                ),
            ],
        )

        # 3. Still has a firing alert even with old ends_at -> stays open
        inc_firing = _seed_incident_with_alerts(
            session,
            incident_id="INC-9003",
            service="order",
            alert_specs=[("PodCrashLoop", "firing", now - timedelta(minutes=20))],
        )

        # 4. All alerts resolved >= 10 min ago, but active investigation -> stays open
        inc_active_inv = _seed_incident_with_alerts(
            session,
            incident_id="INC-9004",
            service="inventory",
            alert_specs=[("HighErrorRate", "resolved", now - timedelta(minutes=12))],
        )
        start_investigation(session, inc_active_inv.id, settings=settings)

        # 5. All alerts resolved >= 10 min ago and terminal investigation -> closes
        inc_done_inv = _seed_incident_with_alerts(
            session,
            incident_id="INC-9005",
            service="gateway",
            alert_specs=[("HighErrorRate", "resolved", now - timedelta(minutes=15))],
        )
        inv_done, _ = start_investigation(session, inc_done_inv.id, settings=settings)
        session.get(Investigation, inv_done.id).status = "done"

        # 6. Already resolved incident -> resolved_at preserved
        existing_resolved_at = now - timedelta(hours=1)
        inc_already = _seed_incident_with_alerts(
            session,
            incident_id="INC-9006",
            service="auth",
            alert_specs=[("HighErrorRate", "resolved", now - timedelta(hours=2))],
        )
        inc_already.status = "resolved"
        inc_already.resolved_at = existing_resolved_at

        # 7. Zero alerts -> never auto-closed
        inc_empty = Incident(id="INC-9007", title="Empty", status="open")
        session.add(inc_empty)

        ids = {
            "ready": inc_ready.id,
            "recent": inc_recent.id,
            "firing": inc_firing.id,
            "active_inv": inc_active_inv.id,
            "done_inv": inc_done_inv.id,
            "already": inc_already.id,
            "empty": inc_empty.id,
        }

    # Verify auto-close publishes NO LISTEN/NOTIFY event
    url = make_url(settings.database_url.get_secret_value()).set(
        drivername="postgresql"
    )
    received: queue.Queue[str] = queue.Queue()
    conn = psycopg.connect(url.render_as_string(hide_password=False), autocommit=True)
    try:
        conn.execute(f"LISTEN {events.CHANNEL}")
        with sessions.begin() as session:
            closed_count = close_stale_incidents(session, now=now)

        assert closed_count == 2
        for notify in conn.notifies(timeout=0.15):
            received.put(notify.payload)
    finally:
        conn.close()
    assert received.empty()

    with sessions() as session:
        ready = session.get(Incident, ids["ready"])
        assert ready.status == "resolved"
        assert ready.resolved_at == now

        done_inv = session.get(Incident, ids["done_inv"])
        assert done_inv.status == "resolved"
        assert done_inv.resolved_at == now

        assert session.get(Incident, ids["recent"]).status == "open"
        assert session.get(Incident, ids["firing"]).status == "open"
        assert session.get(Incident, ids["active_inv"]).status == "open"
        assert session.get(Incident, ids["empty"]).status == "open"

        already = session.get(Incident, ids["already"])
        assert already.status == "resolved"
        assert already.resolved_at == existing_resolved_at


def test_close_incidents_worker_handler_executes_cleanly(sessions, make_settings):
    settings = make_settings(auto_investigate=False)
    old_now = datetime.now(UTC) - timedelta(minutes=20)
    with sessions.begin() as session:
        seed_services(session)
        res = ingest_alert(
            session,
            AlertIn(
                name="HighErrorRate",
                service="payment",
                severity="critical",
                source="prometheus",
                starts_at=old_now - timedelta(minutes=5),
            ),
            settings=settings,
            now=old_now,
        )
        res.alert.status = "resolved"
        res.alert.ends_at = old_now
        inc_id = res.incident.id
        enqueue(session, "close_incidents", {})

    registry = register_handlers(settings)
    claimed = claim_job(sessions, "test:w-close")
    run_job(sessions, claimed, settings, registry)

    with sessions() as session:
        row = session.get(Incident, inc_id)
        assert row.status == "resolved"
        assert row.resolved_at is not None
        job = session.get(Job, claimed.id)
        assert job.status == "done"
