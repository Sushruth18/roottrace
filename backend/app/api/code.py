"""Code behind an investigation (read only).

GET /api/investigations/{id}/code   -> app.codefix.schemas.CodeResponse
Routes are added here; the format lives in app/codefix/schemas.py.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["code"])
