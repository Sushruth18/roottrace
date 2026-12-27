"""Phase C tests for Action.restart_sent_at ORM mapping and Alembic migration 0005."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import command
from alembic.script import ScriptDirectory
from conftest import alembic_config
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session

from app.db.models import Action


def test_action_model_declares_nullable_restart_sent_at_matching_patch_sent_at():
    assert hasattr(Action, "restart_sent_at")
    columns = Action.__table__.columns
    assert "patch_sent_at" in columns
    assert "restart_sent_at" in columns

    patch_col = columns["patch_sent_at"]
    restart_col = columns["restart_sent_at"]

    assert restart_col.nullable is True
    assert isinstance(restart_col.type, sa.DateTime)
    assert isinstance(patch_col.type, sa.DateTime)
    assert restart_col.type.timezone == patch_col.type.timezone
    assert restart_col.type.timezone is True
    assert restart_col.server_default is None
    assert restart_col.default is None


def test_alembic_upgrade_downgrade_reupgrade_preserves_actions_and_records(
    empty_database_url,
):
    config = alembic_config(empty_database_url)
    script = ScriptDirectory.from_config(config)
    assert script.get_current_head() == "0005"

    # 1) Upgrade cleanly to the previous revision (0004) and record schema + data.
    command.upgrade(config, "0004")

    rollback_id = uuid.uuid4()
    revert_id = uuid.uuid4()
    patch_ts = datetime(2026, 12, 27, 9, 30, 0, tzinfo=UTC)
    rollback_diff = {
        "namespace": "shop",
        "expected": {
            "from_revision": 2,
            "from_images": {"payment": "shoplite:payment-1.5.0"},
            "to_revision": 1,
            "to_images": {"payment": "shoplite:payment-1.4.0"},
        },
    }

    engine = create_engine(empty_database_url)
    try:
        cols_0004 = {
            col["name"]: col for col in inspect(engine).get_columns("actions")
        }
        assert "patch_sent_at" in cols_0004
        assert "restart_sent_at" not in cols_0004

        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO incidents (id, title) VALUES (:id, :title)"),
                {"id": "INC-9001", "title": "Pre-0005 incident"},
            )
            conn.execute(
                text(
                    "INSERT INTO actions "
                    "(id, incident_id, action_id, target, params, status, risk, "
                    "dry_run_diff, action_hash, lease_token, patch_sent_at) "
                    "VALUES (:id, :incident_id, :action_id, :target, "
                    "CAST(:params AS jsonb), :status, :risk, "
                    "CAST(:dry_run_diff AS jsonb), :action_hash, :lease_token, :patch_sent_at)"
                ),
                {
                    "id": rollback_id,
                    "incident_id": "INC-9001",
                    "action_id": "rollback_deployment",
                    "target": "payment",
                    "params": json.dumps({}),
                    "status": "executed",
                    "risk": "low",
                    "dry_run_diff": json.dumps(rollback_diff),
                    "action_hash": "a" * 64,
                    "lease_token": "lease-0004",
                    "patch_sent_at": patch_ts,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO actions "
                    "(id, incident_id, action_id, target, params, status, risk) "
                    "VALUES (:id, :incident_id, :action_id, :target, "
                    "CAST(:params AS jsonb), :status, :risk)"
                ),
                {
                    "id": revert_id,
                    "incident_id": "INC-9001",
                    "action_id": "revert_configmap",
                    "target": "order",
                    "params": json.dumps({}),
                    "status": "proposed",
                    "risk": "medium",
                },
            )

        # 2) Upgrade from 0004 -> head (0005) and verify column + existing records.
        command.upgrade(config, "head")

        with engine.connect() as conn:
            version = conn.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
        assert version == "0005"

        cols_0005 = {
            col["name"]: col for col in inspect(engine).get_columns("actions")
        }
        assert set(cols_0005) == set(cols_0004) | {"restart_sent_at"}
        restart_col = cols_0005["restart_sent_at"]
        patch_col = cols_0005["patch_sent_at"]
        assert restart_col["nullable"] is True
        assert isinstance(restart_col["type"], sa.DateTime)
        assert isinstance(patch_col["type"], sa.DateTime)
        assert restart_col["type"].timezone is True
        assert restart_col["type"].timezone == patch_col["type"].timezone

        with Session(engine) as session:
            existing_rollback = session.get(Action, rollback_id)
            existing_revert = session.get(Action, revert_id)
            assert existing_rollback is not None
            assert existing_revert is not None
            assert existing_rollback.patch_sent_at == patch_ts
            assert existing_rollback.restart_sent_at is None
            assert existing_rollback.lease_token == "lease-0004"
            assert existing_rollback.dry_run_diff == rollback_diff
            assert existing_revert.patch_sent_at is None
            assert existing_revert.restart_sent_at is None

            # Persist and retrieve both markers via ORM
            cm_patch_ts = datetime(2026, 12, 27, 9, 45, 0, tzinfo=UTC)
            cm_restart_ts = datetime(2026, 12, 27, 9, 45, 10, tzinfo=UTC)
            existing_revert.patch_sent_at = cm_patch_ts
            existing_revert.restart_sent_at = cm_restart_ts
            session.commit()

        with Session(engine) as session:
            refetched = session.scalar(select(Action).where(Action.id == revert_id))
            assert refetched is not None
            assert refetched.patch_sent_at == cm_patch_ts
            assert refetched.restart_sent_at == cm_restart_ts

        # 3) Downgrade 0005 -> 0004 removes only restart_sent_at and preserves data.
        command.downgrade(config, "0004")

        with engine.connect() as conn:
            version_down = conn.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
        assert version_down == "0004"

        cols_after_downgrade = {
            col["name"]: col for col in inspect(engine).get_columns("actions")
        }
        assert set(cols_after_downgrade) == set(cols_0004)
        assert "restart_sent_at" not in cols_after_downgrade
        assert "patch_sent_at" in cols_after_downgrade

        with engine.connect() as conn:
            rows = (
                conn.execute(
                    text(
                        "SELECT id, action_id, target, status, patch_sent_at, lease_token "
                        "FROM actions ORDER BY action_id"
                    )
                )
                .mappings()
                .all()
            )
        assert len(rows) == 2
        by_id = {row["id"]: row for row in rows}
        assert by_id[rollback_id]["action_id"] == "rollback_deployment"
        assert by_id[rollback_id]["target"] == "payment"
        assert by_id[rollback_id]["status"] == "executed"
        assert by_id[rollback_id]["patch_sent_at"] == patch_ts
        assert by_id[rollback_id]["lease_token"] == "lease-0004"
        assert by_id[revert_id]["patch_sent_at"] == cm_patch_ts

        # 4) Re-upgrade 0004 -> head succeeds cleanly and matches models with zero drift.
        command.upgrade(config, "head")
        command.check(config)

        with Session(engine) as session:
            reupgraded_rollback = session.get(Action, rollback_id)
            reupgraded_revert = session.get(Action, revert_id)
            assert reupgraded_rollback is not None
            assert reupgraded_revert is not None
            assert reupgraded_rollback.patch_sent_at == patch_ts
            assert reupgraded_rollback.restart_sent_at is None
            assert reupgraded_revert.patch_sent_at == cm_patch_ts
            assert reupgraded_revert.restart_sent_at is None
    finally:
        engine.dispose()
