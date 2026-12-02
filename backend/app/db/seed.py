"""Seed reference data: `uv run python -m app.db.seed` (from backend/). Safe to rerun.

Only services for now; users come with authentication.
"""

from __future__ import annotations

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import Service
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


def main() -> None:
    engine = make_engine()
    with make_session_factory(engine).begin() as session:
        count = seed_services(session)
    engine.dispose()
    print(f"seeded {count} services")


if __name__ == "__main__":
    main()
