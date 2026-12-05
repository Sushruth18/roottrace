"""Alert intake against Postgres: dedupe, incidents, events, jobs, concurrency."""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.db.models import Alert, Incident, Investigation, Job
from app.db.seed import seed_services
from app.ingest.alerts import (
    AlertIn,
    IngestResult,
    fingerprint,
    ingest_alert,
    resolve_alert,
)

T = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)


def at(seconds: float) -> datetime:
    return T + timedelta(seconds=seconds)


def alert_in(service: str = "order", **overrides) -> AlertIn:
    values = {
        "name": "HighErrorRate",
        "service": service,
        "severity": "warning",
        "source": "prometheus",
        "starts_at": T,
        "labels": {"service_name": service},
    }
    return AlertIn(**(values | overrides))


@pytest.fixture
def db(sessions):
    with sessions.begin() as session:
        seed_services(session)
    return sessions


@pytest.fixture
def ingest(db, make_settings):
    """Ingest one alert in its own committed transaction, received at T+seconds."""
    default = make_settings(auto_investigate=False)

    def run(item: AlertIn, seconds: float = 0, settings=default) -> IngestResult:
        with db.begin() as session:
            return ingest_alert(session, item, settings=settings, now=at(seconds))

    return run


def count(sessions, model) -> int:
    with sessions() as session:
        return session.scalar(select(func.count()).select_from(model))


# ---------------------------------------------------------------- AlertIn, fingerprint


def test_labels_are_filtered_to_the_allowlist():
    item = alert_in(labels={"service_name": "order", "team": "x", "instance": "a:1"})
    assert item.labels == {"service_name": "order", "instance": "a:1"}


def test_fingerprint_ignores_volatile_labels_and_order():
    base = alert_in(labels={"service_name": "order", "namespace": "shop"})
    noisy = alert_in(
        labels={
            "namespace": "shop",
            "service_name": "order",
            "instance": "a:1",
            "value": "0.4",
            "pod": "order-abc",
        },
        description="different text",
        severity="critical",
        starts_at=at(99),
    )
    assert fingerprint(base) == fingerprint(noisy)
    assert len(fingerprint(base)) == 64
    different = [
        alert_in(name="LatencyP95High", labels=base.labels),
        alert_in("payment", labels=base.labels),
        alert_in(labels={"service_name": "order", "namespace": "other"}),
    ]
    assert len({fingerprint(item) for item in [base, *different]}) == 4


@pytest.mark.parametrize(
    "overrides",
    [
        {"service": "checkout"},
        {"severity": "fatal"},
        {"name": "   "},
        {"name": "x" * 129},
        {"description": "x" * 2001},
        {"description": "a\x00b"},
        {"labels": {"namespace": "x" * 201}},
        {"source": "email"},
        {"starts_at": None},  # only manual alerts may leave it out
        {"starts_at": datetime(2026, 12, 3, 10, 0)},  # no time zone
        {"starts_at": datetime(1, 1, 1, tzinfo=UTC)},
    ],
)
def test_invalid_alerts_are_rejected(overrides):
    with pytest.raises(ValidationError):
        alert_in(**overrides)


# ---------------------------------------------------------------- intake


def test_new_incident(ingest):
    result = ingest(alert_in(starts_at=at(-30), description="5xx ratio 18%"))
    alert, incident = result.alert, result.incident
    assert (result.created_incident, result.duplicate) == (True, False)
    assert incident.id.startswith("INC-") and len(incident.id) == 8
    assert (incident.title, incident.status) == ("HighErrorRate on order", "open")
    assert (incident.severity, incident.services) == ("warning", ["order"])
    assert incident.window_start == at(-30) - timedelta(minutes=15)
    assert incident.window_end is None
    assert (alert.incident_id, alert.status) == (incident.id, "firing")
    assert (alert.starts_at, alert.received_at) == (at(-30), at(0))


def test_manual_alert_defaults_to_now(db, make_settings):
    item = alert_in(source="manual", starts_at=None, labels={})
    with db.begin() as session:
        alert = ingest_alert(session, item, settings=make_settings()).alert
    assert alert.starts_at == alert.received_at
    assert abs(datetime.now(UTC) - alert.starts_at) < timedelta(minutes=1)


@pytest.mark.parametrize("source", ["prometheus", "k8s"])
def test_firing_duplicate_is_not_inserted_again(ingest, db, source):
    # "info": a k8s warning alone is held, not opened (test_intake_held.py).
    first = ingest(alert_in(source=source, severity="info"))
    again = ingest(
        alert_in(source=source, starts_at=at(40), severity="critical"), seconds=40
    )
    assert again.duplicate and not again.created_incident
    assert (again.alert.id, again.incident.id) == (first.alert.id, first.incident.id)
    assert again.incident.severity == "info"  # nothing changed
    assert count(db, Alert) == 1


def test_identical_manual_alerts_are_both_inserted(ingest, db):
    item = alert_in(source="manual", labels={})
    first, second = ingest(item), ingest(item)
    assert not second.duplicate
    assert first.alert.fingerprint != second.alert.fingerprint
    assert first.incident.id == second.incident.id
    assert count(db, Alert) == 2


def test_resolve_then_fire_again(ingest, db):
    first = ingest(alert_in())
    print_ = first.alert.fingerprint
    with db.begin() as session:
        resolved = resolve_alert(session, print_, at(60))
    assert (resolved.status, resolved.ends_at) == ("resolved", at(60))
    with db.begin() as session:
        assert resolve_alert(session, print_, at(70)) is None

    second = ingest(alert_in(starts_at=at(90)), seconds=90)
    assert not second.duplicate and second.alert.id != first.alert.id
    assert second.incident.id == first.incident.id
    assert count(db, Alert) == 2


def test_same_firing_reported_after_resolve_is_reopened(ingest, db):
    first = ingest(alert_in())
    with db.begin() as session:
        resolve_alert(session, first.alert.fingerprint, at(10))
    again = ingest(alert_in(), seconds=20)  # same starts_at
    assert again.duplicate and again.alert.id == first.alert.id
    assert (again.alert.status, again.alert.ends_at) == ("firing", None)
    assert count(db, Alert) == 1


def test_s7_cascade_is_one_incident(ingest, db):
    results = [
        ingest(alert_in("gateway"), 0),
        ingest(alert_in("order"), 15),
        ingest(alert_in("payment"), 45),
    ]
    assert len({r.incident.id for r in results}) == 1
    assert [r.created_incident for r in results] == [True, False, False]
    assert results[-1].incident.services == ["gateway", "order", "payment"]
    assert count(db, Alert) == 3
    # catalog is 3 hops from payment but 1 from gateway, and ANY service counts.
    catalog = ingest(alert_in("catalog", name="LatencyP95High"), 50)
    assert catalog.incident.id == results[0].incident.id


def test_payment_and_catalog_open_two_incidents(ingest, db):
    first = ingest(alert_in("payment"))
    second = ingest(alert_in("catalog"), 5)
    assert first.incident.id != second.incident.id
    assert count(db, Incident) == 2


def test_gap_over_the_window_opens_a_new_incident(ingest):
    first = ingest(alert_in(name="A"))
    assert ingest(alert_in(name="B"), 300).incident.id == first.incident.id
    assert ingest(alert_in(name="C"), 601).incident.id != first.incident.id


def test_group_settings_are_used(ingest, make_settings):
    settings = make_settings(group_window_s=10, group_max_hops=0)
    first = ingest(alert_in("order"), settings=settings)
    assert ingest(alert_in("payment"), 1, settings).incident.id != first.incident.id
    assert ingest(alert_in("order", name="B"), 11, settings).created_incident


def test_resolved_incidents_take_no_new_alerts(ingest, db):
    first = ingest(alert_in(name="A"))
    with db.begin() as session:
        session.get(Incident, first.incident.id).status = "resolved"
    assert ingest(alert_in(name="B"), 5).created_incident


def test_incident_under_investigation_still_takes_alerts(ingest, db):
    first = ingest(alert_in(name="A"))
    with db.begin() as session:
        session.get(Incident, first.incident.id).status = "investigating"
    assert ingest(alert_in(name="B"), 5).incident.id == first.incident.id


def test_severity_is_raised_but_never_lowered(ingest):
    first = ingest(alert_in("order", severity="info"))
    raised = ingest(alert_in("payment", severity="critical", name="B"), 5)
    lower = ingest(alert_in("gateway", severity="warning", name="C"), 10)
    assert raised.incident.id == first.incident.id
    assert (raised.incident.severity, lower.incident.severity) == ("critical",) * 2
    assert lower.incident.title == "HighErrorRate on order"  # title is kept


def number(incident_id: str) -> int:
    return int(incident_id.removeprefix("INC-"))


def test_numbering_continues_after_existing_incidents(ingest, db):
    with db.begin() as session:
        existing = Incident(title="from the sequence")
        session.add(existing)
        session.flush()
        # And one whose id was written by hand, just where the sequence goes next.
        taken = f"INC-{number(existing.id) + 1:04d}"
        session.add(Incident(id=taken, title="by hand"))
    created = ingest(alert_in()).incident.id
    assert number(created) == number(existing.id) + 2


def test_events_are_logged_after_commit_only(db, make_settings, caplog):
    settings = make_settings()
    with caplog.at_level(logging.INFO, logger="app.ingest.alerts"):
        with db() as session:
            ingest_alert(session, alert_in(), settings=settings)
            session.rollback()
        assert "alert.received" not in caplog.text

        with db() as session:
            result = ingest_alert(
                session, alert_in(description="keep me out"), settings=settings
            )
            assert "alert.received" not in caplog.text
            session.commit()
    messages = [record.getMessage() for record in caplog.records]
    assert [m.split(" ")[0] for m in messages] == [
        "alert.received",
        "incident.created",
    ]
    assert result.incident.id in messages[1]
    assert "keep me out" not in caplog.text


# ---------------------------------------------------------------- investigation trigger


def investigate_jobs(sessions) -> list[Job]:
    with sessions() as session:
        return list(
            session.scalars(
                select(Job).where(Job.kind == "investigate").order_by(Job.id)
            )
        )


def test_auto_investigate_off_enqueues_nothing(ingest, db):
    ingest(alert_in("order"))
    ingest(alert_in("payment"), 5)
    assert investigate_jobs(db) == []


def test_auto_investigate_enqueues_one_job_per_incident(ingest, db, make_settings):
    on = make_settings(auto_investigate=True)
    first = ingest(alert_in("order"), 0, on)
    ingest(alert_in("payment"), 5, on)
    ingest(alert_in("gateway"), 10, on)
    ingest(alert_in("order"), 15, on)  # duplicate
    other = ingest(alert_in("auth", name="B"), 400, on)
    jobs = investigate_jobs(db)
    with db() as session:
        invs = {
            row.incident_id: str(row.id)
            for row in session.scalars(select(Investigation))
        }
    assert [(j.dedupe_key, j.payload) for j in jobs] == [
        (
            f"investigate:{r.incident.id}",
            {"incident_id": r.incident.id, "investigation_id": invs[r.incident.id]},
        )
        for r in (first, other)
    ]


def test_join_reinvestigates_only_after_two_minutes(ingest, db, make_settings):
    on = make_settings(auto_investigate=True)
    first = ingest(alert_in("order"), 0, on)
    with db.begin() as session:
        job = session.scalars(select(Job)).one()
        job.status = "done"
        inv = session.scalars(
            select(Investigation).where(Investigation.incident_id == first.incident.id)
        ).one()
        inv.status = "done"
    ingest(alert_in("payment"), 120, on)
    assert len(investigate_jobs(db)) == 1
    ingest(alert_in("gateway"), 121, on)
    assert [j.status for j in investigate_jobs(db)] == ["done", "queued"]


# ---------------------------------------------------------------- concurrency

THREADS = 8
# Every pair of these is at most 2 hops apart, so any arrival order gives one incident.
CONNECTED = ("gateway", "order", "payment", "inventory", "postgres")


def ingest_at_once(sessions, settings, items: list[AlertIn]) -> list[IngestResult]:
    start = threading.Barrier(THREADS)

    def worker(batch: list[AlertIn]) -> list[IngestResult]:
        start.wait(timeout=10)
        results = []
        for item in batch:
            with sessions.begin() as session:
                results.append(ingest_alert(session, item, settings=settings))
        return results

    with ThreadPoolExecutor(THREADS) as pool:
        batches = [items[n::THREADS] for n in range(THREADS)]
        return [r for results in pool.map(worker, batches) for r in results]


def test_concurrent_alerts_make_one_incident(db, make_settings):
    items = [
        alert_in(CONNECTED[n % len(CONNECTED)], name=f"Alert{n:02d}") for n in range(20)
    ]
    results = ingest_at_once(db, make_settings(auto_investigate=True), items)
    assert len(results) == 20 and sum(r.created_incident for r in results) == 1
    with db() as session:
        incidents = session.scalars(select(Incident)).all()
        alerts = session.scalars(select(Alert)).all()
    assert len(incidents) == 1 and len(alerts) == 20
    assert {a.incident_id for a in alerts} == {incidents[0].id}
    assert sorted(incidents[0].services) == sorted(CONNECTED)
    assert len(investigate_jobs(db)) == 1


def test_concurrent_unrelated_incidents_get_distinct_ids(db, make_settings):
    # With 0 hops each service gets its own incident: five ids handed out at once.
    items = [
        alert_in(CONNECTED[n % len(CONNECTED)], name=f"Alert{n:02d}") for n in range(20)
    ]
    results = ingest_at_once(db, make_settings(group_max_hops=0), items)
    created = [r.incident.id for r in results if r.created_incident]
    assert len(created) == len(set(created)) == len(CONNECTED)
    assert count(db, Incident) == len(CONNECTED)


def test_concurrent_duplicates_insert_one_alert(db, make_settings):
    results = ingest_at_once(db, make_settings(), [alert_in()] * 16)
    assert sum(not r.duplicate for r in results) == 1
    assert (count(db, Alert), count(db, Incident)) == (1, 1)
