"""Which release an investigation is about: the latest rollout that is not a rollback."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.codefix.gitread import SHA_RE
from app.telemetry.changes import version_of
from app.telemetry.k8s import COMMIT_ANNOTATION

# Whether new is a rollback of old, or None when git cannot tell.
RollbackCheck = Callable[[str, str], "bool | None"]


@dataclass(frozen=True)
class Rollout:
    at: datetime
    old: str | None  # SHA the service ran before; None when it was not recorded
    new: str  # SHA of this release
    message: str | None  # the rest of the annotation
    version: str | None  # the image tag's version: what the service's logs carry


def parse_annotation(value: object) -> tuple[str | None, str | None]:
    """ "<sha> <message>" -> (sha, message). The SHA is the first word."""
    if not isinstance(value, str) or not value.strip():
        return None, None
    first, _, rest = value.strip().partition(" ")
    rest = rest.strip() or None
    if SHA_RE.fullmatch(first):
        return first, rest
    return None, rest


def _same(a: str, b: str) -> bool:
    a, b = a.lower(), b.lower()
    return a.startswith(b) or b.startswith(a)


def _image(state: dict[str, Any], service: str) -> str | None:
    images = state.get("images") or {}
    if service in images:
        return images[service]
    return images[min(images)] if images else None


def rollout_from_row(row: Any) -> Rollout | None:
    """A change_events row (kind rollout) -> a Rollout, or None when its new commit
    is missing or not a SHA: that rollout is not a code release we can look at."""
    new_state, old_state = row.new or {}, row.old or {}
    new_text = (new_state.get("annotations") or {}).get(COMMIT_ANNOTATION) or row.commit
    old_text = (old_state.get("annotations") or {}).get(COMMIT_ANNOTATION)
    new_sha, message = parse_annotation(new_text)
    old_sha, _ = parse_annotation(old_text)
    if new_sha is None:
        return None
    return Rollout(
        at=row.at,
        old=old_sha,
        new=new_sha,
        message=message,
        version=version_of(_image(new_state, row.service), row.service),
    )


def pick_release(
    rollouts: Sequence[Rollout], is_rollback: RollbackCheck
) -> Rollout | None:
    """The latest rollout that is not a rollback.

    A rollout is a rollback when git says its new commit is an ancestor of its old one
    and the two differ. Where git cannot tell, only these rollouts are used: one that
    exactly reverses the one before it (and that one was not itself a rollback) is a
    rollback. A rollout whose old and new commit are the same changed no code (an env
    or scale rollout); it is not a release to look at.
    """
    chosen = None
    previous: Rollout | None = None
    previous_was_rollback = False
    for roll in sorted(rollouts, key=lambda r: r.at):
        if roll.old is not None and _same(roll.old, roll.new):
            continue
        verdict = is_rollback(roll.old, roll.new) if roll.old is not None else None
        if verdict is None:
            verdict = bool(
                previous is not None
                and not previous_was_rollback
                and roll.old is not None
                and previous.old is not None
                and _same(roll.old, previous.new)
                and _same(roll.new, previous.old)
            )
        if not verdict:
            chosen = roll
        previous, previous_was_rollback = roll, verdict
    return chosen
