"""Human review of a hypothesis.

    POST /api/hypotheses/{id}/review
        confirm, correct or reject. Role: responder. Builds: MS, Dec 5.

Event: hypothesis.reviewed.
"""

from fastapi import APIRouter

router = APIRouter(tags=["reviews"])
