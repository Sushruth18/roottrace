"""Login (RT_SESSION_SECRET).

POST /api/auth/login
    start a session. Builds: MS, date not given.

TODO(auth): Per-user HTTP API rate limiting (not yet implemented; deferred from Dec 7)
depends on real authentication here because `get_current_user()` is only a dev shim
and IP-based rate limiting is intentionally avoided. Intended design once login lands:
60 requests per 60 seconds per authenticated user via shared PostgreSQL atomic
counters, failing closed with HTTP 503 if storage is unavailable, applied to routes
with real authenticated user identity (`GET /api/health` and SSE remain exempt).
"""

from fastapi import APIRouter

router = APIRouter(tags=["auth"])
