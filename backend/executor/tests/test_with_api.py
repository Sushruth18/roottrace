"""An action approved through the API runs in the executor as it is: a real `actions`
row, MS's approve endpoint, the executor on the fake API server. Needs roottrace-pg.

The two steps nothing in the API does yet (store the dry run, hand the token to the
executor) are done by hand here.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.api.deps import get_current_user
from app.db.models import Action, AuditLog, User
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.main import create_app
from executor.audit import DbAuditSink
from executor.service import Executor
from executor.tests.fakes import SERVICES, FakeKube


@pytest.mark.parametrize("form", ["response", "row"])
def test_an_api_approval_executes(form, sessions, make_settings):
    settings = make_settings(auto_investigate=False)
    with sessions.begin() as session:
        user = User(username="approver-x", role="approver", is_active=True)
        session.add(user)
        seed_services(session)
        alert = AlertIn(
            name="HighErrorRate",
            service="payment",
            severity="critical",
            source="prometheus",
            starts_at=datetime.now(UTC),
        )
        incident = ingest_alert(session, alert, settings=settings).incident
        action = Action(
            incident_id=incident.id,
            action_id="rollback_deployment",
            target="payment",
            params={},
            risk="low",
        )
        session.add(action)
    kube = FakeKube()
    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr(settings.approval_hmac_key.get_secret_value()),
        services=SERVICES,
    )

    with sessions.begin() as session:
        row = session.get(Action, action.id)
        preview = executor.dry_run(row)
        assert preview.ok, preview.reason
        row.dry_run_diff = preview.ui_diff()
        row.status = "dry_run_done"

    app = create_app(settings)
    app.dependency_overrides[get_current_user] = lambda: user
    with TestClient(app) as client:
        response = client.post(
            f"/api/actions/{action.id}/approve", json={"typed_target": "payment"}
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["action"]["action_hash"] == preview.action_hash

    if form == "response":
        done = executor.execute(body["action"], body["approval_token"])
    else:
        with sessions() as session:
            row = session.get(Action, action.id)
        done = executor.execute(row, body["approval_token"])

    assert done.outcome == "succeeded", done.reason
    assert done.action_hash == body["action"]["action_hash"]
    assert len(kube.real_patches) == 1
    with sessions() as session:
        executed = session.scalars(
            select(AuditLog).where(AuditLog.event == "action.executed")
        ).one()
    assert executed.entity_id == str(action.id)
    assert executed.payload["approver"] == str(user.id)
