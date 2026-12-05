"""The alert poller, fed hand-made Prometheus replies. No network."""

from __future__ import annotations

import logging
import re

import pytest
from alert_replay import ReplaySource, load, polled_at
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.config import REPO_ROOT
from app.db.models import Alert, Incident, Job
from app.db.seed import seed_services
from app.ingest import alert_poller
from app.ingest.alert_poller import AlertPoller
from app.ingest.alerts import AlertIn, ingest_alert
from app.main import create_app
from app.telemetry import Bundle, BundleTelemetrySource
from app.telemetry.bundle import BundleWindow
from app.workers.handlers import Registry, register_handlers
from app.workers.loop import claim_job, ensure_recurring, run_job

SEQUENCE = load("s7_sequence_handmade.json")
LOGGER = "app.ingest.alert_poller"


@pytest.fixture
def db(sessions):
    with sessions.begin() as session:
        seed_services(session)
    return sessions


@pytest.fixture
def settings(make_settings):
    return make_settings(auto_investigate=False, poll_alerts_enabled=True)


@pytest.fixture
def source() -> ReplaySource:
    return ReplaySource()


@pytest.fixture
def poll(db, settings, source):
    """Poll once on a given reply, arriving at its polled_at."""
    poller = AlertPoller(settings, lambda _: source)

    def run(reply: dict):
        return poller.poll(db, received_at=source.advance(reply))

    return run


def reply(*alerts: dict, n: int = 0) -> dict:
    return {
        "polled_at": f"2026-12-04T10:05:{n:02d}Z",
        "status": "success",
        "data": {"alerts": list(alerts)},
    }


def prom(service: str | None = "order", state: str = "firing", **labels) -> dict:
    labels = {"alertname": "HighErrorRate", "severity": "critical"} | labels
    if service is not None:
        labels["service_name"] = service
    return {
        "labels": labels,
        "annotations": {"summary": "5xx ratio high"},
        "state": state,
        "activeAt": "2026-12-04T10:04:00.123456789Z",
        "value": "2e-01",
    }


def alerts(sessions) -> dict[str, Alert]:
    with sessions() as session:
        rows = session.scalars(select(Alert).order_by(Alert.received_at)).all()
    assert len({row.service for row in rows}) == len(rows)  # no duplicates
    return {row.service: row for row in rows}


def incidents(sessions) -> list[Incident]:
    with sessions() as session:
        return list(session.scalars(select(Incident)))


def test_fixture_labels_match_the_alert_rules():
    rules = (
        REPO_ROOT / "deploy/observability/prometheus/rules/standard.yaml"
    ).read_text()
    assert re.findall(r"- alert: (\w+)", rules) == ["HighErrorRate", "LatencyP95High"]
    assert re.findall(r"severity: (\w+)", rules) == ["critical", "warning"]
    assert "by (service_name)" in rules
    for item in [a for p in SEQUENCE for a in p["data"]["alerts"]]:
        assert set(item["labels"]) == {"alertname", "service_name", "severity"}
        assert set(item) == {"labels", "annotations", "state", "activeAt", "value"}


def test_handmade_sequence(db, poll):
    assert len(SEQUENCE) == 8
    assert {(b - a).total_seconds() for a, b in zip(
        map(polled_at, SEQUENCE), map(polled_at, SEQUENCE[1:]))} == {10}  # fmt: skip
    results, firing = [], []
    for step in SEQUENCE:
        results.append(poll(step))
        firing.append(sorted(a.service for a in alerts(db).values()
                             if a.status == "firing"))  # fmt: skip

    assert [r.new for r in results] == [0, 0, 1, 1, 1, 0, 0, 0]
    assert [r.duplicates for r in results] == [0, 0, 0, 1, 2, 3, 1, 0]
    assert [r.resolved for r in results] == [0, 0, 0, 0, 0, 0, 2, 1]
    assert results[1].pending == 1  # ignored
    everyone = ["gateway", "order", "payment"]
    assert firing == [[], [], ["gateway"], ["gateway", "order"], everyone, everyone,
                      ["payment"], []]  # fmt: skip

    stored = alerts(db)
    assert sorted(stored) == everyone
    (incident,) = incidents(db)
    assert incident.title == "HighErrorRate on gateway"
    assert {a.incident_id for a in stored.values()} == {incident.id}
    assert [a.status for a in stored.values()] == ["resolved"] * 3
    gateway = stored["gateway"]
    assert (gateway.source, gateway.severity) == ("prometheus", "critical")
    assert gateway.starts_at.isoformat() == "2026-12-04T10:00:07.253861+00:00"
    assert gateway.received_at == polled_at(SEQUENCE[2])
    assert gateway.ends_at == stored["order"].ends_at == polled_at(SEQUENCE[6])
    assert stored["payment"].ends_at == polled_at(SEQUENCE[7])
    assert gateway.description == "gateway 5xx ratio 7.9% > 5% for 1m"
    assert gateway.labels == {
        "alertname": "HighErrorRate",
        "service_name": "gateway",
        "severity": "critical",
    }


@pytest.mark.parametrize(
    "label, stored", [("critical", "critical"), ("Warning", "warning"),
                      ("info", "info"), ("page", "info"), (None, "info")],
)  # fmt: skip
def test_severity_mapping(db, make_settings, source, label, stored):
    settings = make_settings(alert_default_severity="info")
    item = prom()
    if label is None:
        del item["labels"]["severity"]
    else:
        item["labels"]["severity"] = label
    source.advance(reply(item))
    AlertPoller(settings, lambda _: source).poll(db)
    assert alerts(db)["order"].severity == stored


def test_only_allowed_labels_are_stored(db, poll):
    poll(reply(prom(team="shop", instance="x:1", container="c" * 300)))
    labels = alerts(db)["order"].labels
    assert "team" not in labels and labels["instance"] == "x:1"
    assert len(labels["container"]) == 200


def test_unusable_alerts_are_skipped_and_logged_once(db, poll, caplog):
    bad = [prom("checkout"), prom(None, alertname="Watchdog")]
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        first = poll(reply(*bad, prom("order")))
        second = poll(reply(*bad, prom("order"), n=10))
    assert (first.firing, first.new, first.skipped) == (3, 1, 2)
    assert (second.duplicates, second.skipped) == (1, 2)
    assert list(alerts(db)) == ["order"]
    skips = [r.getMessage() for r in caplog.records if "skipping" in r.getMessage()]
    assert len(skips) == 2
    assert any("'checkout' is not a RootTrace service" in line for line in skips)


def test_unreachable_prometheus(db, poll, settings, caplog):
    down = {"polled_at": "2026-12-04T10:06:00Z", "error": "ConnectError"}
    poll(reply(prom("order")))
    with caplog.at_level(logging.INFO, logger=LOGGER):
        results = [poll(down) for _ in range(5)]
        assert [r.unavailable for r in results] == [
            "ConnectError on GET /api/v1/alerts"
        ] * 5
        assert len(caplog.records) == 1  # once per outage
        assert caplog.records[0].levelno == logging.WARNING
        assert alerts(db)["order"].status == "firing"  # nothing resolved

        # Manual alerts keep working.
        with db.begin() as session:
            manual = AlertIn(
                name="Manual", service="payment", severity="info", source="manual"
            )
            ingest_alert(session, manual, settings=settings)

        poll(reply(prom("order"), n=20))
        assert any("answers again" in r.getMessage() for r in caplog.records)
        caplog.clear()
        poll(down)
        poll(down)
    assert len(caplog.records) == 1  # a second outage is reported again
    assert alerts(db)["payment"].status == "firing"  # the poller leaves manual alone


def test_only_prometheus_alerts_are_resolved(db, poll, settings):
    with db.begin() as session:
        for source_name, service in (("manual", "payment"), ("k8s", "inventory")):
            ingest_alert(
                session,
                AlertIn(
                    name="Other",
                    service=service,
                    severity="info",
                    source=source_name,
                    starts_at="2026-12-04T10:00:00Z",
                ),
                settings=settings,
            )
    assert poll(reply()).resolved == 0
    assert {a.status for a in alerts(db).values()} == {"firing"}


def parsed(*items: dict):
    source = ReplaySource()
    source.advance(reply(*items))
    return source.prom_alerts()


def test_bundle_replay_source(db, settings):
    """The same code on a frozen bundle, through SK's BundleTelemetrySource."""
    bundle = Bundle.empty("shop")
    bundle.window = BundleWindow(
        start="2026-12-04T09:50:00Z", end="2026-12-04T10:05:00Z"
    )
    bundle.alerts = parsed(prom("order"), prom("payment", "pending"))
    poller = AlertPoller(settings, lambda _: BundleTelemetrySource(bundle))
    assert (poller.poll(db).new, poller.poll(db).duplicates) == (1, 1)
    bundle.alerts = []
    assert poller.poll(db).resolved == 1
    assert alerts(db)["order"].ends_at == bundle.window.end
    bundle.alerts = None  # never recorded
    assert poller.poll(db).unavailable is not None


def test_a_second_poll_does_not_run_at_the_same_time(db, settings, source):
    source.advance(reply(prom()))
    poller = AlertPoller(settings, lambda _: source)
    with db.begin() as other:  # another worker's poll is in progress
        other.execute(
            text("SELECT pg_advisory_xact_lock(:key)"),
            {"key": alert_poller._LOCK_KEY},
        )
        assert poller.poll(db) is None
    assert source.calls == 0
    assert poller.poll(db).new == 1


# ---------------------------------------------------------------- the job


def jobs(sessions) -> list[Job]:
    with sessions() as session:
        return list(session.scalars(select(Job).order_by(Job.id)))


def health(settings) -> str:
    with TestClient(create_app(settings)) as client:
        return client.get("/api/health").json()["prometheus"]


@pytest.mark.parametrize(
    "step, seen",
    [(reply(prom()), "ok"), ({"polled_at": "2026-12-04T10:00:00Z"}, "unreachable")],
)
def test_recurring_job_and_health(db, settings, source, monkeypatch, step, seen):
    source.advance(step)
    monkeypatch.setattr(
        alert_poller.AlertPoller, "source", property(lambda self: source)
    )
    full_registry = register_handlers(settings)
    assert "poll_alerts" in full_registry.recurring
    registry = Registry()
    registry.add(
        "poll_alerts",
        full_registry.handlers["poll_alerts"],
        every_s=full_registry.recurring["poll_alerts"],
    )
    assert health(settings) == "unchecked"

    # Two workers starting: still one job.
    ensure_recurring(db, registry, settings)
    ensure_recurring(db, registry, settings)
    (job,) = jobs(db)
    assert (job.kind, job.dedupe_key) == ("poll_alerts", "recurring:poll_alerts")

    claimed = claim_job(db, "test:w1")
    ensure_recurring(db, registry, settings)  # while it runs: still no second one
    assert claim_job(db, "test:w2") is None and len(jobs(db)) == 1
    run_job(db, claimed, settings, registry)

    done, queued = jobs(db)
    assert (done.status, done.error, done.payload) == (
        "done",
        None,
        {"prometheus": seen},
    )
    assert (queued.status, queued.dedupe_key) == ("queued", "recurring:poll_alerts")
    assert (queued.run_after - done.finished_at).total_seconds() == pytest.approx(
        settings.poll_alerts_every_s, abs=1
    )
    assert health(settings) == seen


def test_disabled_polling_does_nothing(db, make_settings, source, monkeypatch):
    settings = make_settings(poll_alerts_enabled=False)
    monkeypatch.setattr(
        alert_poller.AlertPoller, "source", property(lambda self: source)
    )
    registry = register_handlers(settings)
    assert "poll_alerts" not in registry.recurring
    ensure_recurring(db, registry, settings)
    assert [j for j in jobs(db) if j.kind == "poll_alerts"] == []
    registry.handlers["poll_alerts"](None)  # a left-over job returns at once
    assert source.calls == 0
