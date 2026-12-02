"""Gemini call log (read only).

GET  /api/llm-calls?investigation_id=
    Builds: MS, date not given.
"""

from fastapi import APIRouter

router = APIRouter(tags=["llm-calls"])
