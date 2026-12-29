"""Code fix for an investigation. Owned by the code-fix teammate from here on.

POST /api/investigations/{id}/code-fix/approve       ApproveCodeFixRequest
POST /api/investigations/{id}/code-fix/reject        RejectCodeFixRequest
POST /api/investigations/{id}/code-fix/pull-request  CreatePullRequestRequest
POST and GET /api/investigations/{id}/code-fix live in code.py.
The format lives in app/codefix/schemas.py; one fix is stored by app/codefix/store.py.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.redaction import redact
from app.api.code import get_code_sources
from app.api.deps import SessionDep, require_role
from app.codefix import apply, store
from app.codefix.draft import draft_hash
from app.codefix.gitread import Git, GitError
from app.codefix.release import pick_release, rollout_from_row
from app.codefix.schemas import (
    ApproveCodeFixRequest,
    CodeFixResponse,
    RejectCodeFixRequest,
)
from app.codefix.service import rollout_rows
from app.codefix.sources import CodeSources
from app.core import audit
from app.db.models import ConsideredChange, Hypothesis, Investigation, Review, User
from app.reviews.newer_runs import is_reviewable

router = APIRouter(tags=["code-fix"])
DraftHasher = Callable[[str, CodeFixResponse], str]
# The same development identity as rollback approval (app/api/deps.py), not a login.
Approver = Annotated[User, Depends(require_role("approver"))]


def _dev_approval_enabled(request: Request) -> None:
    """There is no login yet, so both decisions stay closed unless switched on."""
    if not request.app.state.settings.code_fix_dev_approval:
        raise HTTPException(
            401,
            "Code-fix decisions are off: there is no real login. For a local demo "
            "only, set RT_CODE_FIX_DEV_APPROVAL=true and restart the API; the "
            "development approver is then recorded.",
        )


DevApproval = Depends(_dev_approval_enabled)


def draft_hasher() -> DraftHasher:
    """The drafter's digest of this content on a full release SHA."""

    def digest(commit: str, fix: CodeFixResponse) -> str:
        if not (fix.before and fix.after and fix.test_name and fix.test_code):
            raise HTTPException(409, "The draft cannot be applied")
        return draft_hash(
            commit, fix.path, fix.before, fix.after, fix.test_name, fix.test_code
        )

    return digest


def _draft(fix: CodeFixResponse | None) -> CodeFixResponse:
    if fix is None:
        raise HTTPException(404, "No code fix for this investigation")
    if (
        fix.status != "drafted"
        or fix.approved_by is not None
        or fix.branch is not None
        or fix.pull_request is not None
        or any(fix.runs.model_dump().values())
    ):
        raise HTTPException(409, "This fix is no longer awaiting approval")
    return fix


def _release(
    session: Session, investigation_id: UUID, target: str, sources: CodeSources
) -> tuple[str, str, Path]:
    """The incident, the full release SHA and the clone that holds it."""
    investigation = session.get(Investigation, investigation_id)
    if investigation is None:
        raise HTTPException(404, "Investigation not found")
    hypothesis = session.scalar(
        select(Hypothesis)
        .where(Hypothesis.investigation_id == investigation_id, Hypothesis.rank == 1)
        .with_for_update()
    )
    if (
        not hypothesis
        or investigation.status != "done"
        or hypothesis.status
        not in ("evidence_verified", "human_confirmed", "confirmed_by_remediation")
        or not is_reviewable(session, investigation)
    ):
        raise HTTPException(409, "The diagnosis is unsupported or no longer current")
    # A verified rollback can move a corrected diagnosis on; the correction stands.
    corrected = select(Review.id).where(
        Review.hypothesis_id == hypothesis.id, Review.verdict == "correct"
    )
    if session.scalar(corrected.limit(1)) is not None:
        raise HTTPException(409, "A person corrected this diagnosis")
    if target != hypothesis.service:
        raise HTTPException(422, "Type the diagnosed service name exactly")

    # The release the code reader picks for this diagnosis, never the clone's HEAD.
    entry = sources.get(hypothesis.service)
    start, end = investigation.window_start, investigation.window_end
    no_release = HTTPException(409, "No release commit for this diagnosis")
    if entry is None or start is None or end is None:
        raise no_release
    rows = rollout_rows(session, hypothesis.service, start, end)
    git = Git(entry.clone, entry.readable)
    rollouts = [r for r in map(rollout_from_row, rows) if r is not None]
    release = pick_release(rollouts, git.is_rollback)
    if release is None:
        raise no_release
    try:
        commit = git.resolve(release.new)
    except GitError:  # its text may name folders of this machine
        raise no_release from None

    causal = set(
        session.scalars(
            select(ConsideredChange.change_event_id).where(
                ConsideredChange.investigation_id == investigation_id,
                ConsideredChange.verdict == "likely_causal",
            )
        )
    )
    marked = (rollout_from_row(row) for row in rows if row.id in causal)
    if not any(r and commit.startswith(r.new.lower()) for r in marked):
        raise HTTPException(409, "The diagnosis does not point at the latest release")
    return investigation.incident_id, commit, entry.clone


@router.post(
    "/investigations/{investigation_id}/code-fix/approve",
    status_code=202,
    dependencies=[DevApproval],
)
def approve(
    investigation_id: UUID,
    body: ApproveCodeFixRequest,
    session: SessionDep,
    user: Approver,
    digest: Annotated[DraftHasher, Depends(draft_hasher)],
    sources: Annotated[CodeSources, Depends(get_code_sources)],
    background: BackgroundTasks,
) -> CodeFixResponse:
    key = str(investigation_id)
    incident, release, clone = _release(
        session, investigation_id, body.typed_target, sources
    )

    def decide(current: CodeFixResponse | None) -> CodeFixResponse:
        fix = _draft(current)
        if (
            not fix.draft_hash
            or fix.draft_hash != body.draft_hash
            or digest(release, fix.model_copy(deep=True)) != fix.draft_hash
        ):
            raise HTTPException(409, "Draft hash mismatch")
        try:
            apply.validate_draft(fix, body.typed_target)
        except ValueError:
            raise HTTPException(409, "The draft cannot be applied") from None
        audit.record(
            session,
            actor="user",
            actor_user_id=user.id,
            event="code_fix.approved",
            entity="code_fix",
            entity_id=key,
            payload={
                "draft_hash": fix.draft_hash,
                "service": body.typed_target,
                "release": release,
                "incident": incident,
            },
        )
        return fix.model_copy(
            update={"status": "testing", "approved_by": user.username, "reason": None}
        )

    approved = store.update_fix(key, decide)
    session.commit()
    background.add_task(apply.prove, key, incident, clone, release, approved)
    return approved


@router.post(
    "/investigations/{investigation_id}/code-fix/reject",
    dependencies=[DevApproval],
)
def reject(
    investigation_id: UUID,
    body: RejectCodeFixRequest,
    session: SessionDep,
    user: Approver,
) -> CodeFixResponse:
    key = str(investigation_id)
    reason = redact(body.reason.strip()).text
    if not reason:
        raise HTTPException(422, "A rejection reason is required")
    if session.get(Investigation, investigation_id) is None:
        raise HTTPException(404, "Investigation not found")

    def decide(current: CodeFixResponse | None) -> CodeFixResponse:
        fix = _draft(current)
        audit.record(
            session,
            actor="user",
            actor_user_id=user.id,
            event="code_fix.rejected",
            entity="code_fix",
            entity_id=key,
            payload={"reason_provided": True},
        )
        return fix.model_copy(update={"status": "rejected", "reason": reason})

    rejected = store.update_fix(key, decide)
    session.commit()
    return rejected
