"""Code fix for an investigation. Owned by the code-fix teammate from here on.

POST /api/investigations/{id}/code-fix/approve       ApproveCodeFixRequest
POST /api/investigations/{id}/code-fix/reject        RejectCodeFixRequest
POST /api/investigations/{id}/code-fix/pull-request  CreatePullRequestRequest
POST and GET /api/investigations/{id}/code-fix live in code.py.
The format lives in app/codefix/schemas.py; one fix is stored by app/codefix/store.py.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["code-fix"])
