"""GET /api/incidents, /api/incidents/{id} and /api/stats."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.db.models import Hypothesis, Incident, Investigation
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, IngestResult, ingest_alert
from app.main import create_app

SUMMARY_FIELDS = {
    "id", "title", "status", "severity", "window_start", "window_end",
    "alert_count", "services", "first_alert_at", "last_alert_at",
}  # fmt: skip


@pytest.fixture
def settings(make_settings):
    return make_settings(auto_investigate=False)


@pytest.fixture
def client(settings, sessions) -> Iterator[TestClient]:
    with sessions.begin() as session:
        seed_services(session)
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def ingest(client, sessions, settings):
    """Ingest an alert that arrived `ago` minutes ago."""
    now = datetime.now(UTC).replace(microsecond=0)

    def run(service: str, ago: float = 0, **overrides) -> IngestResult:
        at = now - timedelta(minutes=ago)
        values = {
            "name": "HighErrorRate",
            "service": service,
            "severity": "warning",
            "source": "prometheus",
            "starts_at": at,
        }
        with sessions.begin() as session:
            return ingest_alert(
                session, AlertIn(**(values | overrides)), settings=settings, now=at
            )

    return run


def get(client, path: str):
    response = client.get(path)
    assert response.status_code == 200, response.text
    return response.json()


def iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def test_empty(client):
    assert get(client, "/api/incidents") == []
    assert get(client, "/api/stats") == {
        "alerts_last_hour": 0,
        "incidents_last_hour": 0,
        "open_incidents": 0,
        "noise_reduction": None,
    }


def test_list_after_grouping(client, ingest):
    first = ingest("gateway", ago=10)
    ingest("order", ago=9, severity="critical")
    ingest("order", ago=8, name="LatencyP95High")
    last = ingest("payment", ago=7)
    other = ingest("auth", ago=1)  # more than 5 minutes later

    newest, older = get(client, "/api/incidents")
    assert set(newest) == set(older) == SUMMARY_FIELDS
    assert (newest["id"], older["id"]) == (other.incident.id, first.incident.id)
    assert older["title"] == "HighErrorRate on gateway"
    assert (older["status"], older["severity"]) == ("open", "critical")
    assert older["alert_count"] == 4
    assert older["services"] == ["gateway", "order", "payment"]
    assert older["first_alert_at"] == iso(first.alert.starts_at)
    assert older["last_alert_at"] == iso(last.alert.starts_at)
    assert older["window_start"] == iso(first.alert.starts_at - timedelta(minutes=15))
    assert older["window_end"] is None
    assert (newest["alert_count"], newest["services"]) == (1, ["auth"])


def test_status_filter_and_limit(client, ingest, sessions):
    first = ingest("order", ago=30)
    second = ingest("order", ago=1, name="B")
    with sessions.begin() as session:
        session.get(Incident, first.incident.id).status = "resolved"

    def ids(query: str) -> list[str]:
        return [row["id"] for row in get(client, f"/api/incidents{query}")]

    assert ids("") == [second.incident.id, first.incident.id]
    assert ids("?status=resolved") == [first.incident.id]
    assert ids("?status=open") == [second.incident.id]
    assert ids("?status=diagnosed") == []
    assert ids("?limit=1") == [second.incident.id]
    assert get(client, "/api/stats")["open_incidents"] == 1


@pytest.mark.parametrize("query", ["status=closed", "limit=0", "limit=501"])
def test_list_rejects_invalid_parameters(client, query):
    response = client.get(f"/api/incidents?{query}")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_detail(client, ingest):
    gateway = ingest("gateway", ago=3)
    # Arrives second but started first, as a slower rule can.
    ingest("order", ago=2, starts_at=gateway.alert.starts_at - timedelta(minutes=1))
    ingest("catalog", ago=1)

    detail = get(client, f"/api/incidents/{gateway.incident.id}")
    assert set(detail) == {"incident", "alerts", "latest_investigation"}
    assert detail["latest_investigation"] is None
    assert set(detail["incident"]) == SUMMARY_FIELDS
    assert detail["incident"]["alert_count"] == 3
    assert detail["incident"]["services"] == ["gateway", "order", "catalog"]
    assert detail["incident"] == get(client, "/api/incidents")[0]
    assert [a["service"] for a in detail["alerts"]] == ["order", "gateway", "catalog"]
    assert detail["alerts"] == list(
        reversed(get(client, f"/api/alerts?incident_id={gateway.incident.id}"))
    )


@pytest.mark.parametrize("incident_id", ["INC-9999", "abc", "INC-1x", "%00"])
def test_unknown_incident(client, incident_id):
    response = client.get(f"/api/incidents/{incident_id}")
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "incident not found"}
    }


def test_stats(client, ingest):
    ingest("order", ago=90, name="Old")  # outside the hour, still open
    ingest("auth", ago=20)  # in arrival order, as live intake always is
    for service in ("gateway", "order", "payment"):
        ingest(service, ago=2)
    assert get(client, "/api/stats") == {
        "alerts_last_hour": 4,
        "incidents_last_hour": 2,
        "open_incidents": 3,
        "noise_reduction": 0.5,
    }


# ------------------------------------------------------------------ topology

EDGES = {
    ("gateway", "auth"),
    ("gateway", "catalog"),
    ("gateway", "order"),
    ("catalog", "postgres"),
    ("order", "inventory"),
    ("order", "payment"),
    ("order", "postgres"),
    ("inventory", "postgres"),
}


def test_topology_without_an_investigation_is_all_healthy(client, ingest):
    incident_id = ingest("order", severity="critical").incident.id
    body = get(client, f"/api/incidents/{incident_id}/topology")

    assert [node["service"] for node in body["nodes"]] == [
        "gateway", "auth", "catalog", "order", "payment", "inventory", "postgres",
    ]  # fmt: skip
    assert {node["role"] for node in body["nodes"]} == {"healthy"}
    assert {n["service"]: n["anomaly"] for n in body["nodes"]}["order"] == "critical"
    assert {(edge["from"], edge["to"]) for edge in body["edges"]} == EDGES
    assert all(set(e) == {"from", "to", "error_rate", "p95"} for e in body["edges"])
    assert all(e["error_rate"] is None and e["p95"] is None for e in body["edges"])


def test_topology_roles_come_from_the_latest_investigation(client, ingest, sessions):
    incident_id = ingest("order", severity="critical").incident.id
    ingest("gateway")
    now = datetime.now(UTC)
    with sessions.begin() as session:
        for age, origin, symptoms in (
            (10, "auth", ["catalog"]),  # superseded
            (1, "payment", ["gateway", "order", "payment"]),
        ):
            inv = Investigation(
                incident_id=incident_id,
                status="done",
                symptom_services=symptoms,
                created_at=now - timedelta(minutes=age),
            )
            session.add(inv)
            session.flush()
            session.add_all(
                Hypothesis(
                    investigation_id=inv.id,
                    rank=rank,
                    service=service,
                    category="deployment_regression",
                    mechanism="m",
                    status="proposed",
                )
                for rank, service in ((1, origin), (2, "inventory"))
            )

    nodes = get(client, f"/api/incidents/{incident_id}/topology")["nodes"]
    assert {n["service"]: (n["role"], n["anomaly"]) for n in nodes} == {
        "gateway": ("symptom", "warning"),
        "auth": ("healthy", "none"),
        "catalog": ("healthy", "none"),
        "order": ("symptom", "critical"),
        "payment": ("origin", "none"),  # origin wins over symptom
        "inventory": ("healthy", "none"),  # rank 2 is not the origin
        "postgres": ("healthy", "none"),
    }


@pytest.mark.parametrize("incident_id", ["INC-9999", "nonsense"])
def test_topology_of_an_unknown_incident_is_404(client, incident_id):
    assert client.get(f"/api/incidents/{incident_id}/topology").status_code == 404
