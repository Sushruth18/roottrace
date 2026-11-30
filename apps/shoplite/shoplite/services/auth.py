"""Auth: sign-in and token checks."""

import contextlib
import logging
import secrets
from collections import OrderedDict

from fastapi import APIRouter, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

logger = logging.getLogger("shoplite.auth")
router = APIRouter()

# Seeded accounts: username -> user_id.
USERS = {
    name: f"u-{1001 + index}"
    for index, name in enumerate(
        ("alice", "bob", "carol", "dave", "erin", "frank", "grace", "heidi", "ivan", "judy")
    )
}
# Sessions live in memory. The oldest are dropped beyond this, so memory stays flat.
MAX_SESSIONS = 10_000


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.sessions = OrderedDict()  # token -> user_id
    yield


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)


class LoginResponse(BaseModel):
    token: str


class VerifyRequest(BaseModel):
    token: str = Field(min_length=1, max_length=128)


class VerifyResponse(BaseModel):
    user_id: str


@router.post("/login")
async def login(body: LoginRequest, request: Request) -> LoginResponse:
    user_id = USERS.get(body.username)
    if user_id is None:
        logger.warning("login rejected: unknown username", extra={"username": body.username})
        raise HTTPException(401, "invalid credentials")

    sessions = request.app.state.sessions
    token = secrets.token_urlsafe(32)
    sessions[token] = user_id
    while len(sessions) > MAX_SESSIONS:
        sessions.popitem(last=False)
    return LoginResponse(token=token)


@router.post("/verify")
async def verify(body: VerifyRequest, request: Request) -> VerifyResponse:
    user_id = request.app.state.sessions.get(body.token)
    if user_id is None:
        raise HTTPException(401, "invalid token")
    return VerifyResponse(user_id=user_id)
