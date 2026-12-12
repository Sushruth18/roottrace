"""`make rt-seed` (app/db/seed.py), against the throwaway test database only."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.db import seed
from app.db.models import Service, User
from app.db.session import make_engine


@pytest.fixture
def run_seed(settings, sessions, monkeypatch):
    """main() as make runs it, pointed at the test database, never at .env's."""
    monkeypatch.setattr(seed, "make_engine", lambda: make_engine(settings))
    return seed.main


def users(sessions) -> list[tuple]:
    with sessions() as session:
        return [
            (u.username, u.role, u.display_name, u.is_active, u.password_hash)
            for u in session.scalars(select(User).order_by(User.username))
        ]


DEV = ("dev-responder", "responder", "Dev responder", True, None)
DEV_APPROVER = ("dev-approver", "approver", "Dev approver", True, None)


def add_user(sessions, username, role="responder", is_active=True) -> None:
    with sessions.begin() as session:
        session.add(User(username=username, role=role, is_active=is_active))


def test_seed_adds_the_dev_users_once(run_seed, sessions):
    run_seed()
    run_seed()
    assert users(sessions) == [DEV_APPROVER, DEV]
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Service)) == 7


def test_seed_leaves_an_existing_active_responder_alone(run_seed, sessions):
    add_user(sessions, "sk-dev")
    run_seed()
    assert users(sessions) == [DEV_APPROVER, ("sk-dev", "responder", None, True, None)]


def test_an_inactive_responder_or_an_approver_does_not_count(run_seed, sessions):
    add_user(sessions, "gone", is_active=False)
    add_user(sessions, "boss", role="approver")
    run_seed()
    assert users(sessions) == [
        ("boss", "approver", None, True, None),
        DEV,
        ("gone", "responder", None, False, None),
    ]


def test_seed_reactivates_its_own_inactive_row(run_seed, sessions):
    add_user(sessions, "dev-responder", role="viewer", is_active=False)
    run_seed()
    assert users(sessions) == [DEV_APPROVER, DEV]


def test_seed_leaves_an_existing_active_approver_alone(run_seed, sessions):
    add_user(sessions, "sk-dev", role="approver")
    run_seed()
    run_seed()
    assert users(sessions) == [DEV, ("sk-dev", "approver", None, True, None)]


def test_seed_never_changes_an_inactive_dev_approver(run_seed, sessions):
    add_user(sessions, "dev-approver", role="viewer", is_active=False)
    run_seed()
    assert users(sessions) == [("dev-approver", "viewer", None, False, None), DEV]
