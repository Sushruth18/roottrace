"""Shared FastAPI dependencies (session, current user, role guards)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException
from sqlalchemy import case, select
from sqlalchemy.orm import Session

from app.db.models import User
from app.db.session import get_session

SessionDep = Annotated[Session, Depends(get_session)]

_RESPONDER_OR_HIGHER = ("responder", "approver")


def get_current_user(session: SessionDep) -> User:
    """Return the active dev responder/approver user from the users table.

    TODO(auth): replace with the session cookie from POST /api/auth/login.
    """
    role_priority = case((User.role == "responder", 0), else_=1)
    user = session.scalars(
        select(User)
        .where(User.is_active.is_(True), User.role.in_(_RESPONDER_OR_HIGHER))
        .order_by(role_priority, User.created_at, User.id)
        .limit(1)
    ).first()
    if user is None:
        raise HTTPException(
            503,
            "no active responder user found in users table",
        )
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def require_role(*roles: str) -> Callable[[CurrentUserDep], User]:
    """Dependency factory enforcing one of ``roles`` (reused by Dec 6 approve)."""

    def _check(user: CurrentUserDep) -> User:
        if user.role not in roles:
            raise HTTPException(403, f"requires role in {', '.join(roles)}")
        return user

    return _check
