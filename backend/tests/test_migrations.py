"""The initial revision: reversible, and matching the models."""

from __future__ import annotations

import re

from alembic import command
from conftest import alembic_config
from sqlalchemy import CheckConstraint, create_engine, inspect, text

from app.db.models import Base

EXPECTED_TABLES = {
    "users",
    "services",
    "alerts",
    "incidents",
    "change_events",
    "investigations",
    "evidence_items",
    "hypotheses",
    "hypothesis_evidence",
    "considered_changes",
    "llm_calls",
    "reviews",
    "actions",
    "approvals",
    "audit_log",
    "jobs",
    "eval_runs",
    "eval_results",
}


def _tables(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_upgrade_downgrade_upgrade_and_no_drift(empty_database_url):
    config = alembic_config(empty_database_url)

    command.upgrade(config, "head")
    assert _tables(empty_database_url) == EXPECTED_TABLES | {"alembic_version"}

    command.downgrade(config, "base")
    assert _tables(empty_database_url) == {"alembic_version"}

    command.upgrade(config, "head")  # fails if downgrade left anything behind
    assert _tables(empty_database_url) == EXPECTED_TABLES | {"alembic_version"}

    command.check(config)  # raises if the models and the migrations differ


def test_models_declare_the_expected_tables():
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_check_constraints_match_the_models(database_url):
    """`alembic check` ignores CHECK constraints, so compare them here."""
    engine = create_engine(database_url)
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE contype = 'c' AND connamespace = 'public'::regnamespace"
            )
        ).all()
    engine.dispose()

    def literals(sql: str) -> set[str]:
        return set(re.findall(r"'([^']*)'", sql))

    in_database = {name: literals(definition) for name, definition in rows}
    in_models = {
        str(constraint.name): literals(str(constraint.sqltext))
        for table in Base.metadata.tables.values()
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert in_database == in_models
