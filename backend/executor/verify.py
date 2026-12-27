"""Did the shop recover after an approved action? Reads only.

One verification is `start` and then `check` every interval until there is an outcome.
Both take and return a `Verification`, which is plain JSON, so the worker can run one
check per job and keep it in actions.verification. `run` loops for the CLI.

verified      every condition held for stable_s in a row
not_verified  a condition was still false at the deadline, or the action did not finish
unknown       data needed to judge was missing; never shown as recovered

Spec and wiring: docs/executor.md, "Verification".
"""

from __future__ import annotations

import logging
import re
import statistics
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, Literal, Protocol

import yaml
from pydantic import BaseModel, Field

from app.config import REPO_ROOT
from app.telemetry.collect import ERROR_RATIO_Q, LATENCY_P95_Q, fill
from app.telemetry.errors import TelemetryUnavailable
from app.telemetry.models import Alert, Series
from app.telemetry.topology import static_edges
from executor.audit import OP_VERIFY, OP_VERIFY_START, AuditRecord, AuditSink
from executor.configmap import (
    RESTARTED_AT_ANNOTATION,
    restart_commit_note,
)
from executor.models import KIND, NAMESPACE
from executor.rollback import (
    ACTION_ANNOTATION,
    COMMIT_ANNOTATION,
    revision_of,
    rollout_state,
)
from executor.settings import VerifySettings

logger = logging.getLogger("executor.verify")

RULES_FILE = REPO_ROOT / "deploy/observability/prometheus/rules/standard.yaml"
ERROR_ALERT, LATENCY_ALERT = "HighErrorRate", "LatencyP95High"
# Blueprint Stage 20. Stricter than the alert's 5%: below the alert is not recovered.
MAX_ERROR_RATIO = 0.01
BASELINE_WINDOW = timedelta(minutes=30)
BASELINE_STEP_S = 30.0

VERIFIED, NOT_VERIFIED, UNKNOWN = "verified", "not_verified", "unknown"
NEXT_STEP = "check the other ranked hypotheses; rollback may not be the fix"
REPLAY_REASON = "replay: no live telemetry"
INCOMPLETE_REASON = "action did not complete"
SPEC_SOURCE = "default (the action catalog defines no success query)"
TOPOLOGY_SOURCE = "static topology: the target and every service that calls into it"

Outcome = Literal["verified", "not_verified", "unknown"]


def statuses_for(outcome: str | None) -> tuple[str, str, str | None]:
    """(actions.status, hypotheses.status, next step). Anything but `verified`,
    including an outcome this code does not know, is inconclusive."""
    if outcome == VERIFIED:
        return "verified", "confirmed_by_remediation", None
    return "verification_failed", "remediation_inconclusive", NEXT_STEP


@lru_cache
def alert_rules() -> dict[str, str]:
    """alert name -> expr, from the rule file Prometheus loads."""
    doc = yaml.safe_load(RULES_FILE.read_text(encoding="utf-8"))
    return {r["alert"]: r["expr"] for g in doc["groups"] for r in g["rules"]}


def max_p95_s() -> float:
    """The latency alert's own threshold."""
    match = re.search(r">\s*([0-9.]+)\s*$", alert_rules()[LATENCY_ALERT])
    if match is None:
        raise ValueError(f"{LATENCY_ALERT} no longer ends in '> <seconds>'")
    return float(match.group(1))


def queries_for(service: str) -> dict[str, str]:
    return {
        "error_ratio": fill(ERROR_RATIO_Q, service=service),
        "p95_s": fill(LATENCY_P95_Q, service=service),
    }


def services_to_check(target: str) -> list[str]:
    """The target first, then its callers, their callers, and so on."""
    found = [target]
    for service in found:  # grows while it is walked
        found += [
            e.caller
            for e in static_edges()
            if e.callee == service and e.caller not in found
        ]
    return found


# ------------------------------------------------------------------ data


class VerifyRequest(BaseModel):
    action_id: str
    incident_id: str | None = None
    deployment: str
    namespace: str = NAMESPACE
    executed_at: datetime | None = None
    execute_outcome: str | None = None  # ExecuteResult.outcome
    to_images: dict[str, str] = Field(default_factory=dict)  # container -> image
    services: list[str]
    services_source: str = TOPOLOGY_SOURCE
    first_alert_at: datetime | None = None
    action_type: str = "rollback_deployment"
    configmap: str | None = None
    expected_configmap_uid: str | None = None
    expected_config_values: dict[str, str] = Field(default_factory=dict)
    expected_deployment_uid: str | None = None
    expected_deployment_generation: int | None = None
    expected_deployment_revision: int | None = None
    expected_restarted_at: str | None = None
    expected_images: dict[str, str] = Field(default_factory=dict)


class Sample(BaseModel):
    at: datetime
    service: str
    err_ratio: float | None  # None: no data
    p95_s: float | None
    alerts: list[str] | None  # firing; None: could not be read


class Problem(BaseModel):
    kind: Literal["breach", "missing"]  # known to be bad, or not known
    text: str
    service: str | None = None
    metric: str | None = None
    value: float | None = None


class Check(BaseModel):
    at: datetime
    healthy: bool
    problems: list[Problem]
    pods_ready: int | None = None  # Ready and on to_images
    pods_wanted: int | None = None


class Stat(BaseModel):
    median: float
    max: float
    points: int


class Verification(BaseModel):
    """What actions.verification holds, while running (outcome null) and after."""

    request: VerifyRequest
    outcome: Outcome | None = None
    reason: str | None = None
    started_at: datetime
    deadline_at: datetime
    finished_at: datetime | None = None
    next_check_at: datetime | None = None
    healthy_since: datetime | None = None
    interval_s: float
    stable_s: float
    timeout_s: float
    spec_source: str = SPEC_SOURCE
    thresholds: dict[str, float]  # healthy means strictly below
    promql: dict[str, dict[str, str]]  # service -> metric -> query
    baseline: dict[str, dict[str, Stat | None]] = Field(default_factory=dict)
    baseline_window: tuple[datetime, datetime] | None = None  # display only
    samples: list[Sample] = Field(default_factory=list)
    checks: list[Check] = Field(default_factory=list)
    blockers: list[Problem] = Field(default_factory=list)  # last reset's problems
    action_status: str | None = None  # proposed, set with the outcome
    hypothesis_status: str | None = None
    next_step: str | None = None
    audited: bool = True


class Prom(Protocol):
    def query(self, promql: str, at: datetime) -> list[Series]: ...

    def query_range(
        self, promql: str, start: datetime, end: datetime, step_s: float
    ) -> list[Series]: ...

    def alerts(self) -> list[Alert]: ...


class Reader(Protocol):
    """app.telemetry.k8s.K8sClient, with the roottrace-reader identity."""

    def list_raw(
        self, resource: str, namespace: str | None = None
    ) -> tuple[list[dict[str, Any]], str | None]: ...


# services -> (service, alert name) of firing alerts that are not Prometheus'.
OtherAlerts = Callable[[Sequence[str]], list[tuple[str, str]]]


def _latest(series: list[Series]) -> float | None:
    return series[0].points[-1].value if series and series[0].points else None


def _missing(text: str, **kw: Any) -> Problem:
    return Problem(kind="missing", text=text, **kw)


def _breach(text: str, **kw: Any) -> Problem:
    return Problem(kind="breach", text=text, **kw)


class Verifier:
    def __init__(
        self,
        prom: Prom,
        reader: Reader,
        audit: AuditSink,
        settings: VerifySettings,
        *,
        telemetry_source: str = "live",
        other_alerts: OtherAlerts | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], object] = time.sleep,
    ) -> None:
        self._prom = prom
        self._reader = reader
        self._audit = audit
        self._settings = settings
        self._replay = telemetry_source.startswith("bundle:")
        self._other_alerts = other_alerts
        self._now = now
        self._sleep = sleep

    @property
    def reader(self) -> Reader:
        return self._reader

    # -------------------------------------------------------- start

    def start(self, request: VerifyRequest) -> Verification:
        """Record the start. Ends at once for a replay or an unfinished action."""
        now = self._now()
        s = self._settings
        state = Verification(
            request=request,
            started_at=now,
            deadline_at=now + timedelta(seconds=s.verify_timeout_s),
            next_check_at=now,
            interval_s=s.verify_interval_s,
            stable_s=s.verify_stable_s,
            timeout_s=s.verify_timeout_s,
            thresholds={"error_ratio": MAX_ERROR_RATIO, "p95_s": max_p95_s()},
            promql={name: queries_for(name) for name in request.services},
        )
        self._record(state, OP_VERIFY_START, "started", None)
        if self._replay:
            self._finish(state, UNKNOWN, REPLAY_REASON)
        elif request.execute_outcome != "succeeded":
            self._finish(state, NOT_VERIFIED, INCOMPLETE_REASON)
        else:
            self._baseline(state)
        return state

    def _baseline(self, state: Verification) -> None:
        """The same queries before the incident. For people; never judged."""
        end = state.request.first_alert_at
        if end is None:
            return
        start = end - BASELINE_WINDOW
        state.baseline_window = (start, end)
        down = False
        for service, queries in state.promql.items():
            stats: dict[str, Stat | None] = dict.fromkeys(queries)
            for metric, promql in queries.items():
                if down:
                    break
                try:
                    series = self._prom.query_range(promql, start, end, BASELINE_STEP_S)
                except TelemetryUnavailable as exc:
                    logger.warning("no baseline: %s", exc)
                    down = True
                    continue
                values = [p.value for s in series for p in s.points]
                if values:
                    stats[metric] = Stat(
                        median=statistics.median(values),
                        max=max(values),
                        points=len(values),
                    )
            state.baseline[service] = stats

    # -------------------------------------------------------- check

    def check(self, state: Verification) -> Verification:
        """One sample of everything, then decide: done, or when to look again."""
        if state.outcome is not None:
            return state
        now = self._now()
        interval = timedelta(seconds=state.interval_s)
        problems: list[Problem] = []
        self._check_services(state, now, problems)
        ready, wanted = self._check_pods(state.request, problems)

        # "In a row" means watched: a gap in the checks restarts the window.
        gap = now - state.checks[-1].at if state.checks else timedelta(0)
        interrupted = gap > 2 * interval
        if interrupted:
            state.healthy_since = None
            state.blockers = [
                _missing(f"no check for {gap.total_seconds():.0f} s (interrupted)")
            ]
        healthy = not problems
        if healthy:
            state.healthy_since = state.healthy_since or now
        else:
            state.healthy_since = None
            state.blockers = problems
        state.checks.append(
            Check(
                at=now,
                healthy=healthy,
                problems=problems,
                pods_ready=ready,
                pods_wanted=wanted,
            )
        )

        stable = timedelta(seconds=state.stable_s)
        if healthy and now - state.healthy_since >= stable:
            self._finish(state, VERIFIED, self._recovered(state, ready, wanted))
        elif now >= state.deadline_at:
            self._time_out(state)
        else:
            state.next_check_at = min(now + interval, state.deadline_at)
        return state

    def run(
        self,
        request: VerifyRequest,
        on_check: Callable[[Verification], object] = lambda _: None,
    ) -> Verification:
        state = self.start(request)
        while state.outcome is None:
            wait = (state.next_check_at - self._now()).total_seconds()
            if wait > 0:
                self._sleep(wait)
            self.check(state)
            on_check(state)
        return state

    def _check_services(
        self, state: Verification, now: datetime, problems: list[Problem]
    ) -> None:
        services = state.request.services
        values: dict[str, dict[str, float | None]] = {
            name: dict.fromkeys(("error_ratio", "p95_s")) for name in services
        }
        firing: dict[str, set[str]] | None = {name: set() for name in services}
        try:
            for name in services:
                for metric, promql in state.promql[name].items():
                    values[name][metric] = _latest(self._prom.query(promql, now))
            for alert in self._prom.alerts():
                name = alert.labels.get("service_name")
                ours = alert.name in alert_rules() and name in firing
                if ours and alert.state == "firing":
                    firing[name].add(alert.name)
        except TelemetryUnavailable as exc:
            # One failure is enough: waiting for six more timeouts helps nobody.
            reason = "Prometheus unreachable"
            if state.request.action_type != "revert_configmap":
                reason += f" ({exc.reason})"
            problems.append(_missing(reason))
            firing = None
        else:
            for name in services:
                self._judge(state, name, values[name], problems)

        if firing is not None and self._other_alerts is not None:
            try:
                for name, alert_name in self._other_alerts(services):
                    if name in firing:
                        firing[name].add(alert_name)
            except Exception as exc:  # noqa: BLE001 - an unread source is missing data
                problems.append(
                    _missing(f"cannot read RootTrace alerts ({type(exc).__name__})")
                )
        for name in services:
            alerts = sorted(firing[name]) if firing is not None else None
            if alerts:
                problems.append(
                    _breach(
                        f"{name} alert firing: {', '.join(alerts)}",
                        service=name,
                        metric="alerts",
                    )
                )
            state.samples.append(
                Sample(
                    at=now,
                    service=name,
                    err_ratio=values[name]["error_ratio"],
                    p95_s=values[name]["p95_s"],
                    alerts=alerts,
                )
            )

    @staticmethod
    def _judge(
        state: Verification,
        service: str,
        values: dict[str, float | None],
        problems: list[Problem],
    ) -> None:
        for metric, value in values.items():
            limit = state.thresholds[metric]
            where = {"service": service, "metric": metric}
            if value is None:
                problems.append(_missing(f"{service} {metric}: no series", **where))
            elif value >= limit:
                shown = (
                    f"5xx ratio {value:.1%} (needs < {limit:.0%})"
                    if metric == "error_ratio"
                    else f"p95 {value:.3f} s (needs < {limit:g} s)"
                )
                problems.append(
                    _breach(f"{service} {shown}", value=value, **where),
                )

    def _check_pods(
        self, request: VerifyRequest, problems: list[Problem]
    ) -> tuple[int | None, int | None]:
        """Every pod of the target that is not on its way out is Ready and runs
        to_images, and there are as many as the Deployment asks for."""
        if request.action_type == "revert_configmap":
            return self._check_configmap_recovery(request, problems)
        target = request.deployment
        where = {"service": target, "metric": "pods"}
        if not request.to_images:
            problems.append(_missing(f"{target}: expected image not known", **where))
            return None, None
        try:
            deployments, _ = self._reader.list_raw("deployments", request.namespace)
            pods, _ = self._reader.list_raw("pods", request.namespace)
        except TelemetryUnavailable as exc:
            problems.append(_missing(f"cannot read the cluster ({exc.reason})"))
            return None, None
        deployment = next(
            (d for d in deployments if d["metadata"]["name"] == target), None
        )
        if deployment is None:
            problems.append(_missing(f"{target}: no such Deployment", **where))
            return None, None

        wanted = deployment["spec"].get("replicas", 1)
        ready = 0
        wrong: list[str] = []
        for pod in pods:
            meta = pod.get("metadata") or {}
            if (meta.get("labels") or {}).get("app") != target:
                continue
            if meta.get("deletionTimestamp"):
                continue
            # From the spec: containerd rewrites the names in status.
            images = {c["name"]: c["image"] for c in pod["spec"]["containers"]}
            is_ready = any(
                c.get("type") == "Ready" and c.get("status") == "True"
                for c in (pod.get("status") or {}).get("conditions") or []
            )
            if images != request.to_images:
                wrong.append(f"{meta.get('name')} runs {', '.join(images.values())}")
            elif not is_ready:
                wrong.append(f"{meta.get('name')} is not Ready")
            else:
                ready += 1
        template = deployment["spec"]["template"]["spec"]["containers"]
        if {c["name"]: c["image"] for c in template} != request.to_images:
            wrong.insert(0, "the Deployment template has another image")
        if wrong or ready < wanted or wanted < 1:
            detail = f": {'; '.join(wrong[:3])}" if wrong else ""
            problems.append(
                _breach(
                    f"{target} pods {ready}/{wanted} Ready on "
                    f"{', '.join(request.to_images.values())}{detail}",
                    value=float(ready),
                    **where,
                )
            )
        return ready, wanted

    def _check_configmap_recovery(
        self, request: VerifyRequest, problems: list[Problem]
    ) -> tuple[int | None, int | None]:
        """Verify restored ConfigMap identity/values, Deployment restart, and pods."""
        target = request.deployment
        where = {"service": target, "metric": "pods"}
        if (
            not request.configmap
            or not request.expected_config_values
            or not request.expected_configmap_uid
            or not request.expected_deployment_uid
            or request.expected_deployment_generation is None
        ):
            problems.append(
                _missing(f"{target}: expected ConfigMap recovery identity not known", **where)
            )
            return None, None
        try:
            configmaps, _ = self._reader.list_raw("configmaps", request.namespace)
            deployments, _ = self._reader.list_raw("deployments", request.namespace)
            pods, _ = self._reader.list_raw("pods", request.namespace)
        except TelemetryUnavailable:
            problems.append(_missing("cannot read the cluster"))
            return None, None

        cm = next(
            (
                c
                for c in configmaps
                if (c.get("metadata") or {}).get("name") == request.configmap
            ),
            None,
        )
        if cm is None:
            problems.append(
                _breach(
                    f"{target}: ConfigMap {request.configmap} not found",
                    **where,
                )
            )
        else:
            cm_meta = cm.get("metadata") or {}
            if (
                request.expected_configmap_uid
                and cm_meta.get("uid") != request.expected_configmap_uid
            ):
                problems.append(
                    _breach(
                        f"{target}: ConfigMap {request.configmap} UID mismatch (recreated)",
                        **where,
                    )
                )
            cm_data = cm.get("data") or {}
            for key, expected_val in request.expected_config_values.items():
                if cm_data.get(key) != expected_val:
                    problems.append(
                        _breach(
                            f"{target}: ConfigMap {request.configmap} key {key!r} drifted",
                            **where,
                        )
                    )

        deployment = next(
            (d for d in deployments if (d.get("metadata") or {}).get("name") == target),
            None,
        )
        if deployment is None:
            problems.append(_missing(f"{target}: no such Deployment", **where))
            return None, None

        dep_meta = deployment.get("metadata") or {}
        if (
            request.expected_deployment_uid
            and dep_meta.get("uid") != request.expected_deployment_uid
        ):
            problems.append(
                _breach(
                    f"{target}: Deployment UID mismatch (recreated)",
                    **where,
                )
            )
        dep_gen = dep_meta.get("generation")
        expected_post_gen = request.expected_deployment_generation + 1
        if (
            isinstance(dep_gen, bool)
            or not isinstance(dep_gen, int)
            or dep_gen != expected_post_gen
        ):
            problems.append(
                _breach(
                    f"{target}: Deployment generation {dep_gen} does not match expected restart generation {expected_post_gen}",
                    **where,
                )
            )

        if request.expected_deployment_revision is not None:
            dep_rev = revision_of(deployment)
            expected_post_rev = request.expected_deployment_revision + 1
            if dep_rev != expected_post_rev:
                problems.append(
                    _breach(
                        f"{target}: Deployment revision {dep_rev} does not match expected restart revision {expected_post_rev}",
                        **where,
                    )
                )

        tmpl_meta = (deployment.get("spec") or {}).get("template", {}).get("metadata") or {}
        tmpl_ann = tmpl_meta.get("annotations") or {}
        if (
            tmpl_ann.get(ACTION_ANNOTATION) != request.action_id
            or tmpl_ann.get(COMMIT_ANNOTATION) != restart_commit_note(request.action_id)
            or not tmpl_ann.get(RESTARTED_AT_ANNOTATION)
            or (
                request.expected_restarted_at is not None
                and tmpl_ann.get(RESTARTED_AT_ANNOTATION)
                != request.expected_restarted_at
            )
        ):
            problems.append(
                _breach(
                    f"{target}: Deployment template is missing restart attribution for action {request.action_id}",
                    **where,
                )
            )

        state = rollout_state(
            deployment, dep_gen if isinstance(dep_gen, int) else 0
        )
        if state != "succeeded":
            problems.append(
                _breach(f"{target}: Deployment rollout state is {state}", **where)
            )

        wanted = (deployment.get("spec") or {}).get("replicas", 1)
        ready = 0
        wrong: list[str] = []
        for pod in pods:
            meta = pod.get("metadata") or {}
            if (meta.get("labels") or {}).get("app") != target:
                continue
            if meta.get("deletionTimestamp"):
                continue
            images = {
                c["name"]: c["image"]
                for c in (pod.get("spec") or {}).get("containers") or []
            }
            is_ready = any(
                c.get("type") == "Ready" and c.get("status") == "True"
                for c in (pod.get("status") or {}).get("conditions") or []
            )
            if request.expected_images and images != request.expected_images:
                wrong.append(f"{meta.get('name')} runs {', '.join(images.values())}")
            elif not is_ready:
                wrong.append(f"{meta.get('name')} is not Ready")
            else:
                ready += 1

        if request.expected_images:
            template = (
                (deployment.get("spec") or {})
                .get("template", {})
                .get("spec", {})
                .get("containers")
                or []
            )
            if {c["name"]: c["image"] for c in template} != request.expected_images:
                wrong.insert(0, "the Deployment template has another image")

        if wrong or ready < wanted or wanted < 1:
            detail = f": {'; '.join(wrong[:3])}" if wrong else ""
            problems.append(
                _breach(
                    f"{target} pods {ready}/{wanted} Ready{detail}",
                    value=float(ready),
                    **where,
                )
            )
        return ready, wanted

    # -------------------------------------------------------- outcome

    @staticmethod
    def _recovered(state: Verification, ready: int | None, wanted: int | None) -> str:
        t = state.thresholds
        if state.request.action_type == "revert_configmap":
            return (
                f"{', '.join(state.request.services)} healthy for {state.stable_s:g} s: "
                f"5xx < {t['error_ratio']:.0%}, p95 < {t['p95_s']:g} s, no alert firing; "
                f"{state.request.configmap} restored and {state.request.deployment} "
                f"pods {ready}/{wanted} Ready"
            )
        return (
            f"{', '.join(state.request.services)} healthy for {state.stable_s:g} s: "
            f"5xx < {t['error_ratio']:.0%}, p95 < {t['p95_s']:g} s, no alert firing; "
            f"{state.request.deployment} pods {ready}/{wanted} Ready on "
            f"{', '.join(state.request.to_images.values())}"
        )

    def _time_out(self, state: Verification) -> None:
        """A known breach says not recovered; only missing data says unknown."""
        after = f"after {state.timeout_s:g} s"
        breaches = [p.text for p in state.blockers if p.kind == "breach"]
        missing = [p.text for p in state.blockers if p.kind == "missing"]
        if breaches:
            self._finish(
                state, NOT_VERIFIED, f"timed out {after}: {'; '.join(breaches)}"
            )
        elif missing:
            self._finish(
                state, UNKNOWN, f"could not judge {after}: {'; '.join(missing)}"
            )
        else:
            self._finish(
                state,
                NOT_VERIFIED,
                f"timed out {after}: healthy, but not for {state.stable_s:g} s in a row",
            )

    def _finish(self, state: Verification, outcome: Outcome, reason: str) -> None:
        state.outcome = outcome
        state.reason = reason[:1000]
        state.finished_at = self._now()
        state.next_check_at = None
        (
            state.action_status,
            state.hypothesis_status,
            state.next_step,
        ) = statuses_for(outcome)
        if state.request.action_type == "revert_configmap" and outcome != VERIFIED:
            state.next_step = "Check the restored ConfigMap, Deployment rollout and other ranked hypotheses."
        self._record(state, OP_VERIFY, outcome, state.reason)

    def _record(
        self, state: Verification, operation: str, outcome: str, reason: str | None
    ) -> None:
        request = state.request
        try:
            self._audit.write(
                AuditRecord(
                    at=self._now(),
                    operation=operation,
                    action_id=request.action_id,
                    type=request.action_type,
                    target=f"{request.namespace}/{KIND}/{request.deployment}",
                    outcome=outcome,
                    reason=reason,
                )
            )
        except Exception as exc:  # noqa: BLE001 - a sink must not lose the result
            logger.error(
                "audit write failed (%s) for action %s %s %s",
                type(exc).__name__,
                request.action_id,
                operation,
                outcome,
            )
            state.audited = False
