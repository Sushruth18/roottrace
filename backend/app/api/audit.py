"""Audit log (read only).

GET  /api/audit?entity=&since=
    Builds: MS, Dec 7, with the hash-chained audit log.
"""

from fastapi import APIRouter

router = APIRouter(tags=["audit"])
