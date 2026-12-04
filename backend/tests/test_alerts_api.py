"""POST and GET /api/alerts."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import Settings
from app.db.models import Alert, Incident, Job
from app.db.seed import seed_services
from app.main import create_app

FIELDS = {
    "id", "incident_id", "name", "service", "severity", "status", "source",
    "description", "labels", "fingerprint", "starts_at", "received_at", "ends_at",
}  # fmt: skip


@pytest.fixture
def make_client(
    make_settings: Callable[..., Settings], sessions
) -> Iterator[Callable[..., TestClient]]:
    with sessions.begin() as session:
        seed_services(session)
    clients: list[TestClient] = []

    def make(**overrides: object) -> TestClient:
        overrides.setdefault("auto_investigate", False)
        clients.append(TestClient(create_app(make_settings(**overrides))))
        return clients[-1].__enter__()

    yield make
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client) -> TestClient:
    return make_client()


def body(**overrides) -> dict:
    values = {
        "name": "HighErrorRate",
        "service": "payment",
        "severity": "critical",
        "description": "checkout is failing",
    }
    return values | overrides


def post(client: TestClient, **overrides) -> dict:
    response = client.post("/api/alerts", json=body(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


def test_post_returns_the_alert_and_its_incident(client):
    answer = post(client, starts_at="2026-12-03T15:30:00+05:30")
    assert set(answer) == {"alert", "incident_id"}
    alert = answer["alert"]
    assert set(alert) == FIELDS
    assert alert["incident_id"] == answer["incident_id"]
    assert answer["incident_id"].startswith("INC-")
    assert (alert["source"], alert["status"]) == ("manual", "firing")
    assert alert["description"] == "checkout is failing"
    assert alert["starts_at"] == "2026-12-03T10:00:00Z"  # converted to UTC
    assert alert["ends_at"] is None


def test_post_without_starts_at_and_with_an_empty_description(client):
    alert = post(client, description="")["alert"]
    assert alert["starts_at"] == alert["received_at"]


def test_post_accepts_a_2000_character_description(client):
    post(client, description="x" * 2000)


@pytest.mark.parametrize(
    "payload",
    [
        body(service="checkout"),
        body(severity="fatal"),
        body(description="x" * 2001),
        body(name=""),
        body(name="x" * 129),
        body(starts_at="2026-12-03T10:00:00"),  # no time zone
        body(starts_at="yesterday"),
        body(source="prometheus"),  # the client cannot choose the source
        body(labels={"namespace": "shop"}),
        {"name": "HighErrorRate", "service": "payment", "severity": "critical"},
        [],
    ],
)
def test_post_rejects_invalid_bodies(client, sessions, payload):
    response = client.post("/api/alerts", json=payload)
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "validation_error" and error["message"]
    assert "x" * 50 not in response.text  # submitted values are not echoed
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Alert)) == 0
        assert session.scalar(select(func.count()).select_from(Incident)) == 0


@pytest.mark.parametrize("auto, jobs", [(True, 1), (False, 0)])
def test_post_auto_investigate_setting(make_client, sessions, auto, jobs):
    client = make_client(auto_investigate=auto)
    post(client, service="order")
    post(client, service="payment")
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Job)) == jobs


def test_get_filters_and_order(client, sessions):
    older = post(client, service="payment", name="older",
                 starts_at="2026-12-03T10:00:00Z")  # fmt: skip
    newer = post(client, service="payment", name="newer",
                 starts_at="2026-12-03T10:05:00Z")  # fmt: skip
    # 3 hops from payment: its own incident.
    other = post(client, service="catalog", name="middle",
                 starts_at="2026-12-03T10:02:00Z")  # fmt: skip
    assert older["incident_id"] == newer["incident_id"] != other["incident_id"]
    with sessions.begin() as session:
        resolved = session.get(Alert, older["alert"]["id"])
        resolved.status = "resolved"

    def get(**params) -> list[str]:
        response = client.get("/api/alerts", params=params)
        assert response.status_code == 200, response.text
        return [alert["name"] for alert in response.json()]

    assert get() == ["newer", "middle", "older"]  # newest first
    assert get(since="2026-12-03T10:02:00Z") == ["newer", "middle"]  # inclusive
    assert get(status="resolved") == ["older"]
    assert get(status="firing") == ["newer", "middle"]
    assert get(incident_id=older["incident_id"]) == ["newer", "older"]
    assert get(incident_id=older["incident_id"], status="firing") == ["newer"]
    assert get(incident_id="INC-999999") == []
    assert get(limit=1) == ["newer"]
    assert get(limit=500) == ["newer", "middle", "older"]


def test_get_default_limit_is_100(client, sessions):
    with sessions.begin() as session:
        session.add_all(
            Alert(fingerprint=str(n), name="A", starts_at=func.now())
            for n in range(101)
        )
    assert len(client.get("/api/alerts").json()) == 100
    assert len(client.get("/api/alerts?limit=500").json()) == 101


@pytest.mark.parametrize(
    "query",
    ["limit=0", "limit=501", "status=closed", "since=today", "incident_id=1"],
)
def test_get_rejects_invalid_parameters(client, query):
    response = client.get(f"/api/alerts?{query}")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
