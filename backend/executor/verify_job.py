"""The verify_action job: one check per run, kept in actions.verification.

Not registered yet: app/workers is MS's (docs/executor.md, "Wiring for MS"). When it
is, `enqueue_verification` starts the chain after a successful execute, and each run of
`run_verify_job` either queues the next check or sets the statuses and publishes the
events. Nothing here writes to Kubernetes: it reads with the roottrace-reader identity.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import timedelta
from typing import Any, TypeGuard

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core import events
from app.db.models import Action, Alert, Hypothesis, Job
from app.db.session import SessionFactory
from app.telemetry.errors import TelemetryUnavailable
from app.telemetry.k8s import K8sClient, KubeConfigError
from app.telemetry.prometheus import PrometheusClient
from app.workers.jobs import enqueue
from executor.audit import EVENT_VERIFICATION_FAILED, EVENT_VERIFIED, DbAuditSink
from executor.models import NAMESPACE
from executor.settings import VerifySettings
from executor.verify import (
    VERIFIED,
    OtherAlerts,
    Verification,
    Verifier,
    VerifyRequest,
    services_to_check,
)

logger = logging.getLogger("executor.verify")

JOB_KIND = "verify_action"
# "failed" too, so that an action that did not complete still gets its answer.
_VERIFIABLE = ("executed", "failed")
# A human may have rejected the hypothesis meanwhile; that stands.
_MOVABLE = ("evidence_verified", "human_confirmed", "human_corrected")


def platform_alerts(sessions: SessionFactory) -> OtherAlerts:
    """Firing Kubernetes alerts (OOMKilled, CrashLoopBackOff, ProbeFailing). Manual
    alerts are left out: nothing ever resolves them."""

    def read(services: Sequence[str]) -> list[tuple[str, str]]:
        with sessions() as session:
            rows = session.execute(
                select(Alert.service, Alert.name).where(
                    Alert.source == "k8s",
                    Alert.status == "firing",
                    Alert.service.in_(list(services)),
                )
            )
            return [(row.service, row.name) for row in rows]

    return read


class _NoCluster:
    def __init__(self, reason: str) -> None:
        self.reason = reason

    def list_raw(self, resource: str, namespace: str | None = None):
        raise TelemetryUnavailable("kubernetes", self.reason)


def build_verifier(
    sessions: SessionFactory,
    settings: Settings | None = None,
    verify_settings: VerifySettings | None = None,
) -> Verifier:
    settings = settings or get_settings()
    try:
        reader: Any = K8sClient.from_kubeconfig(
            settings.k8s_kubeconfig, settings.telemetry_timeout_s
        )
    except KubeConfigError as exc:
        reader = _NoCluster(str(exc))
    return Verifier(
        PrometheusClient(settings.prometheus_url, settings.telemetry_timeout_s),
        reader,
        DbAuditSink(sessions),
        verify_settings or VerifySettings(),
        telemetry_source=settings.telemetry_source,
        other_alerts=platform_alerts(sessions),
    )


def _key(action_id: str, check: int) -> str:
    return f"verify:{action_id}:{check}"


def enqueue_verification(session: Session, action_id: uuid.UUID | str) -> Job:
    """Call in the transaction that marks the action executed. Does not commit."""
    action_id = str(action_id)
    return enqueue(
        session,
        JOB_KIND,
        {"action_id": action_id, "check": 0},
        dedupe_key=_key(action_id, 0),
    )


def request_for(session: Session, action: Action) -> VerifyRequest:
    diff = action.dry_run_diff or {}
    expected = diff.get("expected") or {}
    first_alert_at = session.scalar(
        select(func.min(Alert.starts_at)).where(Alert.incident_id == action.incident_id)
    )
    if action.action_id == "revert_configmap":
        expected_values = {
            c["key"]: c["to_value"]
            for c in (expected.get("changes") or [])
            if isinstance(c, dict) and "key" in c and "to_value" in c
        }
        action_res = action.result if isinstance(action.result, dict) else {}
        return VerifyRequest(
            action_id=str(action.id),
            incident_id=action.incident_id,
            deployment=action.target,
            namespace=diff.get("namespace") or NAMESPACE,
            executed_at=action.executed_at,
            execute_outcome=action_res.get("outcome"),
            to_images={},
            services=services_to_check(action.target),
            first_alert_at=first_alert_at,
            action_type=action.action_id,
            configmap=expected.get("configmap"),
            expected_configmap_uid=expected.get("configmap_uid"),
            expected_config_values=expected_values,
            expected_deployment_uid=expected.get("deployment_uid"),
            expected_deployment_generation=expected.get("deployment_generation"),
            expected_deployment_revision=expected.get("deployment_revision"),
            expected_restarted_at=action_res.get("restarted_at"),
            expected_images=dict(action_res.get("images") or {}),
        )
    return VerifyRequest(
        action_id=str(action.id),
        incident_id=action.incident_id,
        deployment=action.target,
        namespace=diff.get("namespace") or NAMESPACE,
        executed_at=action.executed_at,
        execute_outcome=(action.result or {}).get("outcome"),
        to_images=expected.get("to_images") or {},
        services=services_to_check(action.target),
        first_alert_at=first_alert_at,
    )


def _verifiable(action: Action | None) -> TypeGuard[Action]:
    if action is None or action.status not in _VERIFIABLE:
        return False
    if action.action_id != "revert_configmap":
        return True
    # A late job must never replace an inspection outcome with a recovery result.
    result = action.result or {}
    return (
        action.status == "executed"
        and result.get("outcome") == "succeeded"
        and result.get("configmap_restored") is True
        and result.get("restart_confirmed") is True
        and not result.get("needs_inspection")
    )


def run_verify_job(
    sessions: SessionFactory,
    payload: dict[str, Any],
    *,
    verifier: Verifier | None = None,
) -> None:
    """Safe to run twice: a check that was already stored is not taken again."""
    action_id = uuid.UUID(str(payload["action_id"]))
    number = int(payload.get("check", 0))
    with sessions() as session:
        action = session.get(Action, action_id)
        if not _verifiable(action):
            logger.warning("verify %s: nothing to verify", action_id)
            return
        state = request = None
        if action.verification:
            state = Verification.model_validate(action.verification)
            if state.outcome is not None or len(state.checks) != number:
                return
        elif number == 0:
            request = request_for(session, action)
        else:
            return

    verifier = verifier or build_verifier(sessions)
    if state is None:
        state = verifier.start(request)
    verifier.check(state)  # does nothing if start already ended it
    _store(sessions, action_id, number, state)


def _store(
    sessions: SessionFactory, action_id: uuid.UUID, number: int, state: Verification
) -> None:
    with sessions.begin() as session:
        action = session.get(Action, action_id, with_for_update=True)
        if not _verifiable(action):
            return
        if (
            action.action_id == "revert_configmap"
            and len((action.verification or {}).get("checks", [])) != number
        ):
            return
        action.verification = state.model_dump(mode="json")
        if state.outcome is None:
            delay = (state.next_check_at - state.checks[-1].at).total_seconds()
            enqueue(
                session,
                JOB_KIND,
                {"action_id": str(action_id), "check": number + 1},
                run_after=func.now() + timedelta(seconds=delay),
                dedupe_key=_key(str(action_id), number + 1),
            )
        else:
            _finish(session, action, state)
        events.publish(
            session,
            action.incident_id,
            events.ACTION_UPDATED,
            events.action_updated_payload(str(action.id), action.status),
        )


def _finish(session: Session, action: Action, state: Verification) -> None:
    """Where the action and hypothesis statuses are set."""
    verified = state.outcome == VERIFIED
    action.status = state.action_status
    if verified:
        action.verified_at = state.finished_at  # only then: the UI shows this time
    events.publish(
        session,
        action.incident_id,
        EVENT_VERIFIED if verified else EVENT_VERIFICATION_FAILED,
        {
            "action_id": str(action.id),
            "outcome": state.outcome,
            "reason": (state.reason or "")[:500],
        },
    )
    if action.hypothesis_id is None:
        return
    hypothesis = session.get(Hypothesis, action.hypothesis_id, with_for_update=True)
    if hypothesis is None or hypothesis.status not in _MOVABLE:
        return
    # After a correction the action targets another service than the hypothesis
    # names. Its recovery must not turn the corrected-away hypothesis green.
    if verified and hypothesis.service != action.target:
        return
    hypothesis.status = state.hypothesis_status
    events.publish(
        session,
        action.incident_id,
        events.HYPOTHESIS_UPDATED,
        {
            "investigation_id": str(hypothesis.investigation_id),
            "hypothesis_id": str(hypothesis.id),
            "rank": hypothesis.rank,
            "status": hypothesis.status,
        },
    )
