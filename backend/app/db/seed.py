"""Seed reference data: `uv run python -m app.db.seed` (from backend/). Safe to rerun.

Services, plus one passwordless dev responder and dev approver so that reviews and
approvals work before login exists. Real accounts come with authentication.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import Service, User
from app.db.session import make_engine, make_session_factory

# Who calls whom (blueprint topology; matches apps/shoplite/README.md).
# Payment has no database.
SERVICE_DEPENDENCIES: dict[str, list[str]] = {
    "gateway": ["auth", "catalog", "order"],
    "auth": [],
    "catalog": ["postgres"],
    "order": ["inventory", "payment", "postgres"],
    "payment": [],
    "inventory": ["postgres"],
    "postgres": [],
}


def seed_services(session: Session) -> int:
    """Insert or update the seven services. Does not commit."""
    statement = insert(Service).values(
        [
            {"name": name, "depends_on": depends_on}
            for name, depends_on in SERVICE_DEPENDENCIES.items()
        ]
    )
    session.execute(
        statement.on_conflict_do_update(
            index_elements=[Service.name],
            set_={"depends_on": statement.excluded.depends_on},
        )
    )
    return len(SERVICE_DEPENDENCIES)


DEV_RESPONDER = "dev-responder"


def seed_dev_responder(session: Session) -> bool:
    """Add or reactivate dev-responder only when no responder is active (the review
    endpoint needs one). True if it did. No password hash. Does not commit.
    """
    active = session.scalar(
        select(User.id)
        .where(User.role == "responder", User.is_active.is_(True))
        .limit(1)
    )
    if active is not None:
        return False
    statement = insert(User).values(
        username=DEV_RESPONDER,
        role="responder",
        display_name="Dev responder",
        password_hash=None,
        is_active=True,
    )
    session.execute(
        statement.on_conflict_do_update(
            index_elements=[User.username],
            set_={
                "role": statement.excluded.role,
                "display_name": statement.excluded.display_name,
                "is_active": statement.excluded.is_active,
            },
        )
    )
    return True


DEV_APPROVER = "dev-approver"


def seed_dev_approver(session: Session) -> bool:
    """Add dev-approver only when no approver is active (approve and execute need one).
    Never changes an existing row, not even its own. True if it added one. No password
    hash. Does not commit.
    """
    active = session.scalar(
        select(User.id)
        .where(User.role == "approver", User.is_active.is_(True))
        .limit(1)
    )
    if active is not None:
        return False
    added = session.scalar(
        insert(User)
        .values(
            username=DEV_APPROVER,
            role="approver",
            display_name="Dev approver",
            password_hash=None,
            is_active=True,
        )
        .on_conflict_do_nothing(index_elements=[User.username])
        .returning(User.id)
    )
    return added is not None


def main() -> None:
    engine = make_engine()
    with make_session_factory(engine).begin() as session:
        count = seed_services(session)
        added_responder = seed_dev_responder(session)
        added_approver = seed_dev_approver(session)
    engine.dispose()
    print(f"seeded {count} services")
    print(
        f"added user {DEV_RESPONDER}"
        if added_responder
        else "an active responder exists: no responder added"
    )
    print(
        f"added user {DEV_APPROVER}"
        if added_approver
        else f"no approver added (one is active, or an inactive {DEV_APPROVER} exists)"
    )


if __name__ == "__main__":
    main()
