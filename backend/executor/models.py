"""What goes into the executor and what comes out."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

ACTION_TYPE = "rollback_deployment"  # the entry of app.actions.catalog
NAMESPACE = "shop"
KIND = "Deployment"
# actions.id as app.actions writes it: a lower-case hyphenated UUID.
ID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"


class Expected(BaseModel):
    """The state the approver saw in the dry run. Execution refuses anything else."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    from_revision: int
    from_images: dict[str, str]  # container name -> image
    to_revision: int
    to_images: dict[str, str]


class ActionSpec(BaseModel):
    """The fields of an `actions` row that app.actions.hashing covers; the row's other
    columns are ignored. `action_id` is the catalog entry, `id` the action itself.
    `dry_run_diff` is empty before the dry run; to execute it needs `expected`."""

    model_config = ConfigDict(extra="ignore", strict=True, frozen=True)

    id: str = Field(pattern=ID_PATTERN)
    incident_id: str
    action_id: str
    target: str
    params: dict[str, Any]
    dry_run_diff: dict[str, Any] | None = None


class Refused(Exception):
    """The executor will not do this. `code` is stable, `reason` is for people."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


@dataclass
class DryRunResult:
    ok: bool
    action_id: str
    code: str | None = None  # why it was refused
    reason: str | None = None
    action: dict[str, Any] | None = None  # with dry_run_diff: what gets approved
    action_hash: str | None = None  # compute_action_hash(action)
    expected: dict[str, Any] | None = None
    from_revision: int | None = None
    to_revision: int | None = None
    images: dict[str, dict[str, str | None]] = field(default_factory=dict)
    env: list[dict[str, Any]] = field(default_factory=list)
    template_annotations: list[dict[str, Any]] = field(default_factory=list)
    replicas: dict[str, int] = field(default_factory=dict)
    other_changes: list[dict[str, Any]] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)  # "- old" / "+ new" lines
    warnings: list[str] = field(default_factory=list)
    revision_history_limit: int | None = None
    audited: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def ui_diff(self) -> dict[str, Any]:
        """What the API stores in actions.dry_run_diff, unchanged (the UI renders
        `changes`). `expected` lives here, so the action hash covers it."""
        if not self.ok or self.action is None:
            return {"refused": self.code, "reason": self.reason}
        return {
            "resource": f"{KIND}/{self.action['target']}",
            "namespace": NAMESPACE,
            "from_revision": self.from_revision,
            "to_revision": self.to_revision,
            "replicas": self.replicas.get("to"),
            "dry_run_server_side": "passed",
            "changes": self.changes,
            "warnings": self.warnings,
            "expected": self.expected,
        }


@dataclass
class ExecuteResult:
    """outcome: succeeded, timeout, failed, superseded, in_progress, indeterminate or
    refused. `refused`: no patch was sent. `indeterminate`: the patch may have been sent
    and nobody knows (no answer, or the fence could not record it): the worker hands it
    to reconcile_action, which calls observe_action. Everything else: the patch was
    applied (once)."""

    outcome: str
    action_id: str
    code: str | None = None
    reason: str | None = None
    action_hash: str | None = None
    from_revision: int | None = None
    to_revision: int | None = None  # whose template was restored
    new_revision: int | None = None  # the revision the rollback created
    new_replicaset: str | None = None
    duration_s: float | None = None
    replayed: bool = False  # this action id had run before; nothing was changed now
    audited: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
