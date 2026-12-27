"""What goes into the executor and what comes out."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.actions.catalog import CONFIGMAP_ALLOWED_TARGETS, resolve_configmap_name
from app.actions.configmap import (
    ConfigMapResolutionError,
    validate_configmap_key_change,
)

ACTION_TYPE = "rollback_deployment"  # the entry of app.actions.catalog
CONFIGMAP_ACTION_TYPE = "revert_configmap"
NAMESPACE = "shop"
KIND = "Deployment"
CONFIGMAP_KIND = "ConfigMap"
# actions.id as app.actions writes it: a lower-case hyphenated UUID.
ID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"


class Expected(BaseModel):
    """The state the approver saw in the dry run. Execution refuses anything else."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    from_revision: int
    from_images: dict[str, str]  # container name -> image
    to_revision: int
    to_images: dict[str, str]


class ExpectedConfigMapKeyChange(BaseModel):
    """One approved key replacement inside an ExpectedConfigMap plan."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    key: str
    from_value: str
    to_value: str


class ExpectedConfigMap(BaseModel):
    """Strict ConfigMap restoration contract approved at dry-run time."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    service: str
    configmap: str
    namespace: str
    change_event_id: str
    configmap_uid: str
    configmap_resource_version: str
    changes: list[ExpectedConfigMapKeyChange]
    deployment: str
    deployment_uid: str
    deployment_generation: int
    deployment_revision: int
    restart_required: bool

    @model_validator(mode="after")
    def _validate_contract(self) -> ExpectedConfigMap:
        if self.service not in CONFIGMAP_ALLOWED_TARGETS:
            raise ValueError(f"service {self.service!r} is not an allowed target")
        expected_cm = resolve_configmap_name(self.service)
        if expected_cm is None or self.configmap != expected_cm:
            raise ValueError(
                f"configmap {self.configmap!r} does not match service {self.service!r}"
            )
        if self.deployment != self.service:
            raise ValueError(
                f"deployment {self.deployment!r} does not match service {self.service!r}"
            )
        if self.namespace != NAMESPACE:
            raise ValueError(f"namespace must be {NAMESPACE!r}")
        try:
            uuid.UUID(self.change_event_id)
        except ValueError as err:
            raise ValueError("change_event_id must be a valid UUID") from err
        for attr in ("configmap_uid", "configmap_resource_version", "deployment_uid"):
            if not getattr(self, attr):
                raise ValueError(f"{attr} must be non-empty")
        if self.deployment_generation < 1:
            raise ValueError("deployment_generation must be >= 1")
        if self.deployment_revision < 1:
            raise ValueError("deployment_revision must be >= 1")
        if self.restart_required is not True:
            raise ValueError("restart_required must be true")
        if not self.changes:
            raise ValueError("changes must not be empty")
        seen_keys: set[str] = set()
        for item in self.changes:
            if item.key in seen_keys:
                raise ValueError(f"duplicate key {item.key!r} in changes")
            seen_keys.add(item.key)
            try:
                validate_configmap_key_change(
                    item.key,
                    item.to_value,
                    item.from_value,
                    configmap_name=self.configmap,
                )
            except ConfigMapResolutionError as err:
                raise ValueError(err.message) from err
        return self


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
class DryRunConfigMapResult:
    """Dry-run result and approval preview payload for ``revert_configmap``."""

    ok: bool
    action_id: str
    code: str | None = None
    reason: str | None = None
    action: dict[str, Any] | None = None
    action_hash: str | None = None
    service: str | None = None
    configmap: str | None = None
    deployment: str | None = None
    namespace: str = NAMESPACE
    change_event_id: str | None = None
    key_changes: list[dict[str, str]] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    expected: dict[str, Any] | None = None
    restart_required: bool = True
    audited: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def ui_diff(self) -> dict[str, Any]:
        """Structured diff saved to actions.dry_run_diff for approval and Part 2c UI."""
        if not self.ok or self.action is None:
            return {"refused": self.code, "reason": self.reason}
        return {
            "action_type": CONFIGMAP_ACTION_TYPE,
            "resource": f"{CONFIGMAP_KIND}/{self.configmap}",
            "namespace": self.namespace,
            "service": self.service,
            "configmap": self.configmap,
            "deployment": self.deployment,
            "change_event_id": self.change_event_id,
            "restart_required": self.restart_required,
            "dry_run_server_side": "passed",
            "key_changes": self.key_changes,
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
    configmap_restored: bool | None = None
    restart_confirmed: bool | None = None
    post_patch_rv: str | None = None
    restarted_at: str | None = None
    images: dict[str, str] = field(default_factory=dict)
    needs_inspection: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
