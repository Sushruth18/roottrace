"""app/rca/signatures.py: platform signatures (K) and log signatures. No network."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import get_args

import pytest

from app.ai.schemas import Category
from app.rca.signatures import (
    LOG_HINTS,
    PLATFORM_HINTS,
    log_signatures,
    platform_signatures,
)
from app.rca.types import ChangeRecord, LogTemplate
from app.telemetry.models import ContainerStatus, K8sEvent, Pod

WS = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
SERVICES = ("catalog", "order", "payment")


def event(reason: str, message: str = "", *, kind: str = "Pod", name: str = "payment-7c9f5d-x2k8p",
          at: datetime = WS + timedelta(minutes=3), component: str | None = "kubelet",
          namespace: str = "shop") -> K8sEvent:  # fmt: skip
    return K8sEvent(
        type="Warning",
        reason=reason,
        kind=kind,
        name=name,
        namespace=namespace,
        count=1,
        first_at=at,
        last_at=at,
        message=message,
        reporting_component=component,
    )


def pod(name: str, app: str | None, **container) -> Pod:
    c = ContainerStatus(
        name="app",
        image="img",
        ready=False,
        restart_count=1,
        state="waiting",
        **container,
    )
    return Pod(
        name=name,
        namespace="shop",
        app=app,
        phase="Running",
        created=None,
        started=None,
        owner=None,
        containers=[c],
    )


PROBE = "Readiness probe failed: connection refused"


def rollout(service="payment", at=WS + timedelta(minutes=3), kind="rollout"):
    return ChangeRecord(service=service, kind=kind, at=at)


@pytest.mark.parametrize(
    ("seconds", "changes", "counts"),
    [
        (0, [rollout()], False),
        (11, [rollout()], False),
        (120, [rollout()], False),
        (121, [rollout()], True),
        (-1, [rollout()], True),  # before the rollout: the old pod
        (11, [rollout("order")], True),  # another service's rollout
        (11, [rollout(kind="configmap")], True),  # starts no pod by itself
        (11, [], True),
    ],
)
def test_a_probe_that_fails_while_a_new_pod_starts_is_no_signature(
    seconds, changes, counts
):
    at = WS + timedelta(minutes=3, seconds=seconds)
    found = platform_signatures(
        [event("Unhealthy", PROBE, at=at)], [], SERVICES, WS, changes
    )
    assert [s.kind for s in found] == (["probe_failed"] if counts else [])


def test_a_probe_that_goes_on_failing_after_a_rollout_counts():
    ev = event("Unhealthy", PROBE, at=WS + timedelta(minutes=3, seconds=11))
    ev = ev.model_copy(update={"last_at": WS + timedelta(minutes=8), "count": 30})
    assert len(platform_signatures([ev], [], SERVICES, WS, [rollout()])) == 1


@pytest.mark.parametrize(
    ("first_at", "counts"),
    [
        (WS - timedelta(hours=2), False),  # merged with an old one: out of the window
        (WS + timedelta(minutes=1), True),  # already failing before the rollout
    ],
)
def test_a_merged_probe_event_is_judged_by_what_the_window_shows(first_at, counts):
    ev = event("Unhealthy", PROBE, at=WS + timedelta(minutes=3, seconds=20))
    ev = ev.model_copy(update={"first_at": first_at, "count": 4})
    found = platform_signatures([ev], [], SERVICES, WS, [rollout()])
    assert len(found) == counts


def test_other_signatures_right_after_a_rollout_still_count():
    evs = [
        event("BackOff", "Back-off restarting failed container"),
        event("Failed", "Failed to pull image shop:payment-9"),
    ]
    found = platform_signatures(evs, [], SERVICES, WS, [rollout()])
    assert {s.kind for s in found} == {"back_off_restart", "image_pull"}


def test_every_hint_is_a_category_value():
    allowed = set(get_args(Category))
    for hint in [*PLATFORM_HINTS.values(), *LOG_HINTS.values()]:
        assert hint is None or hint in allowed
    assert LOG_HINTS["timeout"] is None and LOG_HINTS["deadline_exceeded"] is None


@pytest.mark.parametrize(
    ("reason", "message", "kind"),
    [
        ("OOMKilling", "Memory cgroup out of memory", "oom_killed"),
        ("BackOff", "pod in CrashLoopBackOff", "crash_loop_back_off"),
        ("Failed", 'Failed to pull image "x": ErrImagePull', "image_pull"),
        ("BackOff", 'Back-off pulling image "x"', "image_pull"),
        ("Unhealthy", "Readiness probe failed: HTTP probe failed", "probe_failed"),
        ("Unhealthy", "Liveness probe failed: timeout", "probe_failed"),
        ("FailedScheduling", "0/1 nodes are available", "failed_scheduling"),
        ("Evicted", "The node was low on resource: memory", "evicted"),
        ("BackOff", "Back-off restarting failed container app", "back_off_restart"),
    ],
)
def test_event_kinds(reason, message, kind):
    (sig,) = platform_signatures([event(reason, message)], [], SERVICES, WS)
    assert sig.kind == kind and sig.service == "payment" and sig.origin == "event"
    assert sig.hint == PLATFORM_HINTS[kind]


def test_ordinary_events_are_not_signatures():
    evs = [
        event("Scheduled", "assigned"),
        event("Pulled", "image pulled"),
        event("Killing"),
    ]
    assert platform_signatures(evs, [], SERVICES, WS) == ()


def test_tooling_events_are_dropped():
    evs = [
        event(
            "BackOff", "Back-off restarting failed container", component="chaos-mesh"
        ),
        event("Evicted", kind="PodChaos", name="payment-x", namespace="chaos-testing"),
    ]
    assert platform_signatures(evs, [], SERVICES, WS) == ()


def test_attribution_through_pods_list_then_name():
    ev = event("Evicted", name="weird-pod-name")
    pods = [pod("weird-pod-name", "catalog")]
    assert platform_signatures([ev], pods, SERVICES, WS)[0].service == "catalog"
    assert platform_signatures([ev], [], SERVICES, WS) == ()  # unknown: skipped


def test_events_before_window_are_ignored():
    ev = event("Evicted", at=WS - timedelta(minutes=1))
    assert platform_signatures([ev], [], SERVICES, WS) == ()


def test_pod_status_signatures():
    crash = pod("order-1", "order", state_reason="CrashLoopBackOff")
    old_oom = pod("payment-1", "payment", last_terminated_reason="OOMKilled",
                  last_finished_at=WS - timedelta(minutes=5))  # fmt: skip
    new_oom = pod("payment-2", "payment", last_terminated_reason="OOMKilled",
                  last_finished_at=WS + timedelta(minutes=2))  # fmt: skip
    sigs = platform_signatures([], [crash, old_oom, new_oom], SERVICES, WS)
    assert {(s.service, s.kind, s.object) for s in sigs} == {
        ("order", "crash_loop_back_off", "Pod/order-1"),
        ("payment", "oom_killed", "Pod/payment-2"),
    }


def test_log_signatures_and_hints():
    tpls = [
        LogTemplate(service="order", template="timeout calling payment after <*> ms"),
        LogTemplate(service="order", template="upstream request timed out"),
        LogTemplate(service="order", template="dial tcp <*>: connection refused"),
        LogTemplate(service="auth", template="lookup db: no such host"),
        LogTemplate(service="auth", template="context deadline exceeded"),
        LogTemplate(service="auth", template="accept: too many open files"),
        LogTemplate(
            service="catalog", template="invalid or missing configuration key <*>"
        ),
        LogTemplate(service="catalog", template="served product <*>"),
    ]
    got = {(s.service, s.kind, s.hint) for s in log_signatures(tpls)}
    assert got == {
        ("order", "timeout", None),
        ("order", "connection_refused", "dependency_unavailable"),
        ("auth", "no_such_host", "dependency_unavailable"),
        ("auth", "deadline_exceeded", None),
        ("auth", "too_many_open_files", "pod_failure"),
        ("catalog", "invalid_config", "config_error"),
    }
    assert len([s for s in log_signatures(tpls) if s.kind == "timeout"]) == 2
