"""k8s warnings (ProbeFailing) may join an incident but never open or investigate one.

Seen live on 2026-12-04 (S7, bad payment release): a failing probe opened the incident
two minutes before the first error alert and started an investigation, and the probe
raised again when the rollback replaced the pods started a third one.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import pytest
from alert_replay import ReplaySource, load, polled_at
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.models import Alert, Incident, Investigation, Job
from app.db.seed import seed_services
from app.ingest.alert_poller import AlertPoller
from app.ingest.alerts import (
    HELD_MESSAGE,
    AlertIn,
    IngestResult,
    ingest_alert,
    resolve_alert,
)
from app.main import create_app

# The live sequence, from the first probe's starts_at (07:19:36).
START = datetime(2026, 12, 4, 7, 19, 36, tzinfo=UTC)


def at(seconds: float) -> datetime:
    return START + timedelta(seconds=seconds)


def probe(service: str = "payment", starts: float = 0) -> AlertIn:
    return AlertIn(
        name="ProbeFailing",
        service=service,
        severity="warning",
        source="k8s",
        starts_at=at(starts),
        labels={
            "alertname": "ProbeFailing",
            "service_name": service,
            "severity": "warning",
            "namespace": "shop",
            "kind": "Pod",
            "reason": "ProbeFailing",
            "container": service,
            "pod": f"{service}-7d9f8-x2k4p",
        },
    )


def errors(service: str, starts: float, severity: str = "critical") -> AlertIn:
    return AlertIn(
        name="HighErrorRate",
        service=service,
        severity=severity,
        source="prometheus",
        starts_at=at(starts),
        labels={"service_name": service, "severity": severity},
    )


@pytest.fixture
def db(sessions):
    with sessions.begin() as session:
        seed_services(session)
    return sessions


@pytest.fixture
def ingest(db, make_settings):
    """Ingest one alert in its own committed transaction, received at START+seconds."""
    on = make_settings(auto_investigate=True)

    def run(item: AlertIn, seconds: float) -> IngestResult:
        with db.begin() as session:
            return ingest_alert(session, item, settings=on, now=at(seconds))

    return run


def all_rows(sessions, model) -> list:
    with sessions() as session:
        return list(session.scalars(select(model)))


def alert_row(sessions, alert_id) -> Alert:
    with sessions() as session:
        return session.get(Alert, alert_id)


def finish_investigations(sessions) -> None:
    """What the worker does when it is done: a queued one would hide a new trigger."""
    with sessions.begin() as session:
        for job in session.scalars(select(Job)):
            job.status = "done"
        for inv in session.scalars(select(Investigation)):
            inv.status = "done"


# ---------------------------------------------------------------- held


def test_probe_alone_is_held(ingest, db, caplog):
    with caplog.at_level(logging.INFO, logger="app.ingest.alerts"):
        result = ingest(probe(), 10)
    assert (result.held, result.created_incident, result.incident) == (
        True,
        False,
        None,
    )
    stored = alert_row(db, result.alert.id)
    assert (stored.incident_id, stored.status) == (None, "firing")
    assert all_rows(db, Incident) == []
    assert all_rows(db, Investigation) == [] and all_rows(db, Job) == []
    held = [r.getMessage() for r in caplog.records if HELD_MESSAGE in r.getMessage()]
    assert len(held) == 1
    assert '"name": "ProbeFailing"' in held[0] and '"service": "payment"' in held[0]


def test_held_probe_reported_again_is_a_duplicate(ingest, db):
    first = ingest(probe(), 10)
    again = ingest(probe(), 20)
    assert again.duplicate and again.incident is None
    assert again.alert.id == first.alert.id
    assert len(all_rows(db, Alert)) == 1


def test_live_s7_sequence_is_one_incident_and_one_investigation(ingest, db):
    probe_1 = ingest(probe(starts=0), 10)  # 07:19:36, received 07:19:46
    assert probe_1.held and all_rows(db, Investigation) == []

    order = ingest(errors("order", 111), 111)  # 07:21:27
    assert order.created_incident
    incident_id = order.incident.id
    assert alert_row(db, probe_1.alert.id).incident_id == incident_id
    assert len(all_rows(db, Investigation)) == 1
    finish_investigations(db)  # as investigation #1 did live

    payment = ingest(errors("payment", 111), 111)
    gateway = ingest(errors("gateway", 131), 131)  # 07:21:47: only 20 s after #1
    assert len(all_rows(db, Investigation)) == 1

    # The watcher resolved the first probe before the rollback (the second probe has
    # the same fingerprint, so it could only be a new row once the first was gone).
    with db.begin() as session:
        resolve_alert(session, probe_1.alert.fingerprint, at(264))
    probe_2 = ingest(probe(starts=309), 319)  # 07:24:45: over 2 min after #1
    assert not probe_2.duplicate and not probe_2.held

    results = [order, payment, gateway, probe_2]
    assert {r.incident.id for r in results} == {incident_id}
    assert [r.created_incident for r in results] == [True, False, False, False]
    assert len(all_rows(db, Incident)) == 1

    alerts = all_rows(db, Alert)
    assert len(alerts) == 5 and {a.incident_id for a in alerts} == {incident_id}
    with db() as session:
        incident = session.get(Incident, incident_id)
    assert incident.title.startswith("HighErrorRate on ")
    assert incident.title == "HighErrorRate on order"  # the first to arrive
    assert min(a.starts_at for a in alerts) == START  # first_alert_at 07:19:36
    assert incident.window_start == START - timedelta(minutes=15)
    assert incident.severity == "critical"

    invs = all_rows(db, Investigation)
    assert [(i.trigger, i.created_at) for i in invs] == [("auto", at(111))]
    assert len(all_rows(db, Job)) == 1


def test_held_probe_older_than_the_window_is_not_attached(ingest, db):
    old = ingest(probe(starts=0), 10)
    opened = ingest(errors("order", 311), 311)  # 301 s after the probe was received
    assert opened.created_incident
    assert alert_row(db, old.alert.id).incident_id is None
    assert opened.incident.window_start == at(311) - timedelta(minutes=15)


def test_held_probe_more_than_two_hops_away_is_not_attached(ingest, db):
    far = ingest(probe("catalog"), 10)  # catalog-gateway-order-payment: 3 hops
    opened = ingest(errors("payment", 60), 60)
    assert opened.created_incident
    assert alert_row(db, far.alert.id).incident_id is None
    assert opened.incident.services == ["payment"]


def test_resolved_held_probe_within_the_window_is_attached(ingest, db):
    held = ingest(probe(), 10)
    with db.begin() as session:
        resolve_alert(session, held.alert.fingerprint, at(40))
    opened = ingest(errors("order", 100, severity="info"), 100)
    assert alert_row(db, held.alert.id).incident_id == opened.incident.id
    assert opened.incident.services == ["order", "payment"]
    assert opened.incident.severity == "warning"  # raised by the probe, as a join is
    assert opened.incident.title == "HighErrorRate on order"


def test_probe_joining_never_triggers_an_investigation(ingest, db):
    opened = ingest(errors("order", 0), 0)
    finish_investigations(db)
    joined = ingest(probe(starts=200), 200)  # past the 2-minute re-trigger
    assert joined.incident.id == opened.incident.id
    assert len(all_rows(db, Investigation)) == 1
    ingest(errors("payment", 210), 210)  # other alerts keep today's rule
    assert len(all_rows(db, Investigation)) == 2


@pytest.mark.parametrize("name", ["OOMKilled", "CrashLoopBackOff"])
def test_critical_k8s_alert_alone_opens_and_investigates(ingest, db, name):
    item = probe().model_copy(update={"name": name, "severity": "critical"})
    result = ingest(item, 10)
    assert result.created_incident and not result.held
    assert result.incident.title == f"{name} on payment"
    invs = all_rows(db, Investigation)
    assert [i.trigger for i in invs] == ["auto"] and len(all_rows(db, Job)) == 1


def test_held_alert_in_the_alerts_api_and_stats(db, make_settings):
    with db.begin() as session:
        ingest_alert(session, probe(), settings=make_settings())  # received now
    with TestClient(create_app(make_settings())) as client:
        alerts = client.get("/api/alerts").json()
        stats = client.get("/api/stats").json()
    assert [(a["name"], a["incident_id"]) for a in alerts] == [("ProbeFailing", None)]
    assert stats == {
        "alerts_last_hour": 1,
        "incidents_last_hour": 0,
        "open_incidents": 0,
        "noise_reduction": 1.0,
    }


# ---------------------------------------------------------------- recorded replay


def test_recorded_s7_with_an_early_probe_is_one_incident(db, make_settings):
    polls = load("s7_sequence_recorded_2026-12-04.json")
    first_firing = next(
        polled_at(p)
        for p in polls
        if any(a["state"] == "firing" for a in p["data"]["alerts"])
    )
    early = probe().model_copy(
        update={"starts_at": first_firing - timedelta(seconds=110)}
    )
    settings = make_settings(auto_investigate=False)
    with db.begin() as session:
        held = ingest_alert(
            session, early, settings=settings, now=first_firing - timedelta(seconds=100)
        )
    assert held.held

    source = ReplaySource()
    poller = AlertPoller(settings, lambda _: source)
    for poll in polls:
        poller.poll(db, received_at=source.advance(poll))

    (incident,) = all_rows(db, Incident)
    alerts = all_rows(db, Alert)
    assert len(alerts) == 4 and {a.incident_id for a in alerts} == {incident.id}
    assert incident.title == "HighErrorRate on order"
    assert incident.window_start == early.starts_at - timedelta(minutes=15)
