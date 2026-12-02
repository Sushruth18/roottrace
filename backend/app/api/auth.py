"""Login (RT_SESSION_SECRET).

POST /api/auth/login
    start a session. Builds: MS, date not given.
"""

from fastapi import APIRouter

router = APIRouter(tags=["auth"])
