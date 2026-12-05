"""Human review of a hypothesis.

POST /api/hypotheses/{hypothesis_id}/review
    confirm, correct or reject. Role: responder.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app.api.deps import CurrentUserDep, SessionDep
from app.api.errors import error_response
from app.investigations.schemas import HypothesisOut
from app.investigations.service import serialize_hypothesis
from app.reviews.service import (
    HypothesisNotFoundError,
    InvalidReviewTransitionError,
    InvestigationNotFinishedError,
    ReviewValidationError,
    StaleInvestigationError,
    review_hypothesis,
)

router = APIRouter(tags=["reviews"])


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: str
    corrected_service: str | None = None
    corrected_category: str | None = None
    note: str | None = None


class ReviewResponse(BaseModel):
    hypothesis: HypothesisOut


# TODO(auth): enforce responder role via require_role("responder", "approver") once login exists.
@router.post(
    "/hypotheses/{hypothesis_id}/review",
    response_model=ReviewResponse,
)
def post_hypothesis_review(
    hypothesis_id: str,
    body: ReviewRequest,
    session: SessionDep,
    user: CurrentUserDep,
) -> ReviewResponse | JSONResponse:
    try:
        hypothesis, _ = review_hypothesis(
            session,
            hypothesis_id,
            verdict=body.verdict,
            corrected_service=body.corrected_service,
            corrected_category=body.corrected_category,
            note=body.note,
            user=user,
        )
    except HypothesisNotFoundError as exc:
        session.rollback()
        return error_response(404, "not_found", str(exc))
    except ReviewValidationError as exc:
        session.rollback()
        return error_response(422, "validation_error", str(exc))
    except InvestigationNotFinishedError as exc:
        session.rollback()
        return error_response(409, "investigation_not_finished", str(exc))
    except StaleInvestigationError as exc:
        session.rollback()
        return error_response(409, "stale_investigation", str(exc))
    except InvalidReviewTransitionError as exc:
        session.rollback()
        return error_response(
            409,
            "invalid_transition",
            str(exc),
            allowed_verdicts=exc.allowed_verdicts,
        )

    session.commit()
    out = serialize_hypothesis(session, hypothesis.id)
    assert out is not None
    return ReviewResponse(hypothesis=out)
