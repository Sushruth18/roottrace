"""Real Prometheus replies, recorded on 2026-12-04, replayed through the poller.

67 polls, 10 s apart, covering recovery. Only HighErrorRate appears: order and payment
go pending, then gateway; order and payment fire first, gateway 20 s later; gateway
stops first. LatencyP95High never fired.
"""

from __future__ import annotations

import re

import pytest
from alert_replay import FIXTURES, ReplaySource, load, polled_at
from sqlalchemy import select

from app.db.models import Alert, Incident, Job
from app.db.seed import seed_services
from app.ingest.alert_poller import AlertPoller

RECORDED = "s7_sequence_recorded_2026-12-04.json"
SERVICES = {"gateway", "order", "payment"}


def firing(poll: dict) -> set[tuple[str, str]]:
    return {
        (a["labels"]["alertname"], a["labels"]["service_name"])
        for a in poll["data"]["alerts"]
        if a["state"] == "firing"
    }


def test_what_was_recorded():
    polls = load(RECORDED)
    assert len(polls) == 67 and all(poll["status"] == "success" for poll in polls)
    assert set().union(*map(firing, polls)) == {
        ("HighErrorRate", service) for service in SERVICES
    }
    assert firing(polls[0]) == set() and firing(polls[-1]) == set()  # covers recovery


def test_replay(sessions, make_settings):
    polls = load(RECORDED)
    with sessions.begin() as session:
        seed_services(session)
    source = ReplaySource()
    poller = AlertPoller(make_settings(auto_investigate=False), lambda _: source)
    results = [
        poller.poll(sessions, received_at=source.advance(poll)) for poll in polls
    ]

    with sessions() as session:
        incidents = session.scalars(select(Incident)).all()
        alerts = session.scalars(select(Alert)).all()
        assert session.scalars(select(Job)).all() == []
    assert len(incidents) == 1

    # One row per alert that fired, however many polls repeated it.
    fired = set().union(*map(firing, polls))
    assert sorted((a.name, a.service) for a in alerts) == sorted(fired)
    assert {a.incident_id for a in alerts} == {incidents[0].id}
    assert sum(r.new for r in results) == len(fired) == 3
    seen = sum(len(firing(poll)) for poll in polls)
    assert sum(r.duplicates for r in results) == seen - len(fired)
    assert sum(r.skipped for r in results) == 0

    assert all(a.status == "resolved" and a.source == "prometheus" for a in alerts)
    assert sum(r.resolved for r in results) == len(fired)
    for alert in alerts:
        key = (alert.name, alert.service)
        present = [n for n, poll in enumerate(polls) if key in firing(poll)]
        assert present == list(range(present[0], present[-1] + 1))  # no flapping
        assert alert.received_at == polled_at(polls[present[0]])
        assert alert.ends_at == polled_at(polls[present[-1] + 1])

    (incident,) = incidents
    assert incident.title == "HighErrorRate on order"  # not the last to fire
    assert (incident.severity, incident.status) == ("critical", "open")
    assert sorted(incident.services) == sorted(SERVICES)


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.json")), ids=lambda p: p.name)
def test_fixtures_give_nothing_away(path):
    content = path.read_text()
    words = r"(?<![A-Za-z])(fault|chaos|scenario|inject|canary|ground[ _-]?truth)"
    assert re.findall(words, content, re.IGNORECASE) == []
    assert re.findall(r"\br-\d{8}-\d{3}\b", content) == []
