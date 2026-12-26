"""Changes to the shop: the typed `Change`, the read-only store, and adapters.

The change watcher (app/ingest/change_watcher.py) writes the change_events table; this
module only reads it. `TelemetrySource.changes(start, end)` is what collectors call.

`old` and `new` by kind:

    rollout, restart, scale   the Deployment's state before and after:
                              {images{container: image}, annotations{} (pod template,
                              without restartedAt), template_hash, restarted_at,
                              replicas, env{container: {name: value}}}. A valueFrom
                              env has value null; rows written before env was
                              recorded have no env. `new` also has generation,
                              observed_generation, uid and, once known, replicaset and
                              replicaset_created.
    configmap                 old {data{}}, new {data{}, changed_keys[], uid,
                              resource_version}

`new["catch_up"]` is true for a change the watcher found by comparing states (made
while it was not watching): `at` is then when it was noticed, not when it happened.

Only the standard library, pydantic and models.py are imported at module level: the
database (app.db) and the adapter targets (app.rca, app.ai) are imported when used, so
that importing app.telemetry stays light and free of import cycles.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

from pydantic import AwareDatetime, Field, ValidationError, field_validator

from app.telemetry.errors import TelemetryUnavailable
from app.telemetry.models import SERVICES, _UTCModel, utc

if TYPE_CHECKING:
    from app.ai.pack_inputs import ChangeCandidate
    from app.config import Settings
    from app.db.session import SessionFactory
    from app.rca.types import ChangeRecord

logger = logging.getLogger(__name__)

_FROM_REFERENCE = "(from a reference)"  # a valueFrom env: its value is not recorded

ChangeKind = Literal["rollout", "configmap", "scale", "restart"]


def env_changes(
    old: dict[str, Any], new: dict[str, Any]
) -> list[tuple[str, str | None, str | None]]:
    """(key, old value, new value) of every env added, removed or changed between two
    Deployment states, None being "not set". The key is "env.NAME", or
    "env.CONTAINER.NAME" when there are several containers. A state without env
    (an older row) says nothing."""
    before, after = old.get("env"), new.get("env")
    if before is None or after is None:
        return []
    containers = sorted({*before, *after})
    out = []
    for container in containers:
        was, now = before.get(container) or {}, after.get(container) or {}
        prefix = "env." if len(containers) == 1 else f"env.{container}."
        for name in sorted({*was, *now}):
            a, b = (
                (side[name] if side[name] is not None else _FROM_REFERENCE)
                if name in side
                else None
                for side in (was, now)
            )
            if a != b:
                out.append((prefix + name, a, b))
    return out


class Change(_UTCModel):
    """One rollout, ConfigMap edit, scale or restart seen in the cluster."""

    id: str  # the change_events row (a UUID)
    service: str  # one of the seven
    kind: ChangeKind
    at: AwareDatetime  # when the watcher observed it
    object_kind: str  # Deployment | ConfigMap
    object_name: str
    revision: int | None = None  # rollout and restart, once the ReplicaSet is known
    commit: str | None = None  # rollout: the new roottrace.io/commit annotation
    old: dict[str, Any] = Field(default_factory=dict)
    new: dict[str, Any] = Field(default_factory=dict)

    @field_validator("service")
    @classmethod
    def _known_service(cls, value: str) -> str:
        if value not in SERVICES:
            raise ValueError(f"unknown service {value!r}")
        return value

    @property
    def catch_up(self) -> bool:
        return bool(self.new.get("catch_up"))

    def changed_keys(self) -> list[str]:
        """What differs, sorted. ConfigMap: the data keys. Deployment: any of
        "image", "replicas", "restartedAt", template annotation names, "env.NAME",
        and "template" when only another part of the pod template changed."""
        if self.kind == "configmap":
            keys = self.new.get("changed_keys")
            if keys is None:
                before, after = self.old.get("data") or {}, self.new.get("data") or {}
                keys = [k for k in {*before, *after} if before.get(k) != after.get(k)]
            return sorted(keys)
        old, new = self.old, self.new
        keys = []
        if old.get("images") != new.get("images"):
            keys.append("image")
        if old.get("replicas") != new.get("replicas"):
            keys.append("replicas")
        if old.get("restarted_at") != new.get("restarted_at"):
            keys.append("restartedAt")
        before, after = old.get("annotations") or {}, new.get("annotations") or {}
        keys += [k for k in {*before, *after} if before.get(k) != after.get(k)]
        keys += [key for key, _, _ in env_changes(old, new)]
        if not keys and old.get("template_hash") != new.get("template_hash"):
            keys.append("template")
        return sorted(keys)

    def image(self, side: Literal["old", "new"]) -> str | None:
        """The service's container image on one side (the only or first container
        when none is named after the service)."""
        images = (self.old if side == "old" else self.new).get("images") or {}
        if self.service in images:
            return images[self.service]
        return images[min(images)] if images else None


def version_of(image: str | None, service: str) -> str | None:
    """ "shoplite:payment-1.5.0" -> "1.5.0", the value of service.version on traces.
    An image tagged another way gives its tag; no tag gives None."""
    if not image:
        return None
    last = image.split("@", 1)[0].rsplit("/", 1)[-1]
    if ":" not in last:
        return None
    return last.split(":", 1)[1].removeprefix(f"{service}-")


# ------------------------------------------------------------------ adapters


def to_change_record(change: Change) -> ChangeRecord:
    """For TG's scorer (app/rca). Versions are given for rollouts only, so that a
    scale or restart never hints at a "new version". A change seen by the watcher is
    never a first deploy (initial_deploy False): the object existed before."""
    from app.rca.types import ChangeRecord

    rollout = change.kind == "rollout"
    return ChangeRecord(
        service=change.service,
        kind=change.kind,
        at=change.at,
        old_version=version_of(change.image("old"), change.service)
        if rollout
        else None,
        new_version=version_of(change.image("new"), change.service)
        if rollout
        else None,
        revision=change.revision,
        commit=change.commit,
        initial_deploy=False,
    )


def to_pack_change(
    change: Change,
    rank_score: float = 0.0,
    *,
    source_url: str | None = None,
) -> ChangeCandidate:
    """For the evidence pack (app/ai/pack_inputs.ChangeCandidate). Redaction of
    values happens in the pack builder, not here."""
    from app.ai.pack_inputs import ChangeCandidate, ChangedKey

    def text(value: Any) -> str | None:
        return None if value is None else str(value)

    keys: list[ChangedKey] = []
    old_image = new_image = None
    if change.kind == "configmap":
        before, after = change.old.get("data") or {}, change.new.get("data") or {}
        keys = [
            ChangedKey(key=k, old=text(before.get(k)), new=text(after.get(k)))
            for k in change.changed_keys()
        ]
    else:
        if change.kind == "rollout":
            old_image, new_image = change.image("old"), change.image("new")
            keys += [
                ChangedKey(key=k, old=a, new=b)
                for k, a, b in env_changes(change.old, change.new)
            ]
            if not keys and change.old.get("images") == change.new.get("images"):
                # Same image: say that something else in the pod template changed.
                keys.append(ChangedKey(key="template"))
        if change.old.get("replicas") != change.new.get("replicas"):
            keys.append(
                ChangedKey(
                    key="spec.replicas",
                    old=text(change.old.get("replicas")),
                    new=text(change.new.get("replicas")),
                )
            )
        if change.kind == "restart":
            keys.append(
                ChangedKey(
                    key="restartedAt",
                    old=text(change.old.get("restarted_at")),
                    new=text(change.new.get("restarted_at")),
                )
            )
    return ChangeCandidate(
        service=change.service,
        kind=change.kind,
        at=change.at,
        object=f"{change.object_kind}/{change.object_name}",
        old_image=old_image,
        new_image=new_image,
        changed_keys=keys,
        revision=change.revision,
        commit=change.commit,
        rank_score=rank_score,
        query=(
            f"change_events: {change.object_kind}/{change.object_name} "
            f"{change.kind} (change watcher)"
        ),
        source_url=source_url,
    )


# ------------------------------------------------------------------ store


def sort_changes(changes: list[Change]) -> list[Change]:
    return sorted(changes, key=lambda c: (c.at, c.service, c.kind, c.id))


class ChangeStore:
    """Reads change_events. SELECT only; the watcher is the writer."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        sessions: SessionFactory | None = None,
    ) -> None:
        self._settings = settings
        self._sessions = sessions
        self._engine = None

    def _factory(self) -> SessionFactory:
        if self._sessions is None:  # no connection until the first query
            from app.db.session import make_engine, make_session_factory

            self._engine = make_engine(self._settings, pool_size=2)
            self._sessions = make_session_factory(self._engine)
        return self._sessions

    def changes(self, start: datetime, end: datetime, namespace: str) -> list[Change]:
        """Changes with start <= at <= end, oldest first. Raises
        TelemetryUnavailable if the database cannot answer."""
        from sqlalchemy import select
        from sqlalchemy.exc import SQLAlchemyError

        from app.db.models import ChangeEvent

        query = select(ChangeEvent).where(
            ChangeEvent.namespace == namespace,
            ChangeEvent.at >= utc(start),
            ChangeEvent.at <= utc(end),
        )
        try:
            with self._factory()() as session:
                rows = session.scalars(query).all()
        except SQLAlchemyError as exc:
            # The type only: driver messages can carry the host and user.
            raise TelemetryUnavailable(
                "changes", f"database unavailable ({type(exc).__name__})"
            ) from None
        changes = []
        for row in rows:
            try:
                changes.append(from_row(row))
            except ValidationError:
                logger.warning(
                    "change_events %s is not a usable change; skipped", row.id
                )
        return sort_changes(changes)

    def close(self) -> None:
        if self._engine is not None:
            self._engine.dispose()


def from_row(row: Any) -> Change:
    """A ChangeEvent row as a Change."""
    object_kind = row.object_kind or (
        "ConfigMap" if row.kind == "configmap" else "Deployment"
    )
    return Change(
        id=str(row.id),
        service=row.service or "",
        kind=row.kind,
        at=row.at,
        object_kind=object_kind,
        object_name=row.object_name or row.service or "",
        revision=row.revision,
        commit=row.commit,
        old=row.old or {},
        new=row.new or {},
    )
