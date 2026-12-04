"""OOMKilled, CrashLoopBackOff and failing-probe alerts, and their resolution."""

from __future__ import annotations

import copy
from datetime import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from watch_replay import at, objects

from app.db.models import Alert, Incident
from app.db.seed import seed_services
from app.ingest.platform_alerts import PlatformAlerter


class Clock:
    def __init__(self) -> None:
        self.now = at(0)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def alerter(sessions, settings, clock) -> PlatformAlerter:
    with sessions.begin() as session:
        seed_services(session)
    return PlatformAlerter(sessions, settings, "shop", clock)


def alerts(sessions) -> list[Alert]:
    with sessions() as session:
        return list(
            session.scalars(select(Alert).order_by(Alert.starts_at, Alert.name))
        )


def stamp(seconds: float) -> str:
    return at(seconds).strftime("%Y-%m-%dT%H:%M:%SZ")


def pods(app: str) -> list[dict]:
    return [
        copy.deepcopy(p)
        for p in objects("pods")
        if p["metadata"]["labels"].get("app") == app
    ]


def broken(pod: dict, *, waiting: str | None = None, oom_at: float | None = None):
    """The recorded pod, not Ready, with the given container trouble."""
    item = copy.deepcopy(pod)
    for condition in item["status"]["conditions"]:
        if condition["type"] == "Ready":
            condition["status"] = "False"
    status = item["status"]["containerStatuses"][0]
    status["ready"] = False
    status["restartCount"] = 4
    if waiting:
        status["state"] = {"waiting": {"reason": waiting}}
    if oom_at is not None:
        status["lastState"] = {
            "terminated": {
                "reason": "OOMKilled",
                "exitCode": 137,
                "finishedAt": stamp(oom_at),
            }
        }
    return item


def unhealthy(
    pod: str, count: int, first: float, last: float, uid: str = "e1", **over
) -> dict:
    item = {
        "metadata": {"name": f"{pod}.{uid}", "namespace": "shop", "uid": uid},
        "involvedObject": {
            "apiVersion": "v1",
            "kind": "Pod",
            "name": pod,
            "namespace": "shop",
            "fieldPath": "spec.containers{payment}",
        },
        "reason": "Unhealthy",
        "type": "Warning",
        "message": "Readiness probe failed: connection refused",
        "count": count,
        "firstTimestamp": stamp(first),
        "lastTimestamp": stamp(last),
        "source": {"component": "kubelet"},
    }
    item.update(over)
    return item


# ------------------------------------------------------------------ raising


def test_healthy_recorded_pods_and_events_raise_nothing(alerter, sessions, clock):
    alerter.sync_pods(objects("pods"), at(0))
    for item in objects("events"):
        alerter.observe_event(item, at(0))
    alerter.tick()
    assert alerts(sessions) == [] and alerter.active == {}


def test_oom_killed(alerter, sessions, clock) -> None:
    one, two = pods("payment")[:2]
    alerter.sync_pods([one, two], at(0))
    alerter.observe_pod(broken(one, oom_at=5), at(6))
    alerter.observe_pod(broken(one, oom_at=5), at(7))  # the same termination
    alerter.observe_pod(broken(two, oom_at=8), at(9))  # the other replica

    (alert,) = alerts(sessions)  # one alert for the service, not one per pod
    assert (alert.name, alert.service, alert.severity, alert.source) == (
        "OOMKilled",
        "payment",
        "critical",
        "k8s",
    )
    assert alert.starts_at == at(5) and alert.incident_id is not None
    assert alert.labels["pod"] == one["metadata"]["name"]
    assert (
        alert.labels["namespace"] == "shop" and alert.labels["container"] == "payment"
    )
    assert "137" in alert.description
    (condition,) = alerter.active.values()
    assert len(condition.pods) == 2


def test_an_old_oom_kill_is_not_an_alert(alerter, sessions) -> None:
    alerter.observe_pod(broken(pods("payment")[0], oom_at=-3600), at(0))
    assert alerts(sessions) == []


def test_crash_loop_back_off(alerter, sessions) -> None:
    pod = pods("order")[0]
    alerter.observe_pod(broken(pod, waiting="CrashLoopBackOff"), at(10))
    alerter.observe_pod(broken(pod, waiting="ContainerCreating"), at(11))
    (alert,) = alerts(sessions)
    assert (alert.name, alert.service, alert.severity) == (
        "CrashLoopBackOff",
        "order",
        "critical",
    )


def test_three_unhealthy_events_within_a_minute(alerter, sessions) -> None:
    pod = pods("payment")[0]["metadata"]["name"]
    alerter.sync_pods(pods("payment"), at(0))
    alerter.observe_event(unhealthy(pod, 1, 10, 10), at(10))
    alerter.observe_event(unhealthy(pod, 2, 10, 15), at(15))
    alerter.observe_event(unhealthy(pod, 2, 10, 15), at(16))  # an update, no new one
    assert alerts(sessions) == []
    # A third occurrence, reported by another event object (liveness).
    alerter.observe_event(unhealthy(pod, 1, 20, 20, uid="e2"), at(20))
    (alert,) = alerts(sessions)
    assert (alert.name, alert.severity, alert.starts_at) == (
        "ProbeFailing",
        "warning",
        at(10),
    )
    assert alert.labels["container"] == "payment"


@pytest.mark.parametrize(
    "events",
    [
        [(1, 0, 0), (2, 0, 100), (3, 0, 200)],  # too far apart
        [(40, -3600, -1800)],  # old news from a listing
        [(40, -3600, 0)],  # long-running event first seen now: counts as one
    ],
)
def test_unhealthy_that_is_not_three_in_a_minute(alerter, sessions, events) -> None:
    pod = pods("payment")[0]["metadata"]["name"]
    alerter.sync_pods(pods("payment"), at(0))
    for count, first, last in events:
        alerter.observe_event(unhealthy(pod, count, first, last), at(max(last, 0)))
    assert alerts(sessions) == []


def test_events_before_the_pod_is_listed_raise_at_the_next_tick(
    alerter, sessions, clock
) -> None:
    pod = pods("payment")[0]["metadata"]["name"]
    alerter.observe_event(unhealthy(pod, 3, 0, 20), at(20))
    assert alerts(sessions) == []
    alerter.sync_pods(pods("payment"), at(21))
    clock.now = at(22)
    alerter.tick()
    assert [a.name for a in alerts(sessions)] == ["ProbeFailing"]


def test_tooling_events_are_dropped(alerter, sessions) -> None:
    pod = pods("payment")[0]["metadata"]["name"]
    alerter.sync_pods(pods("payment"), at(0))
    for over in (
        {"reportingComponent": "chaos-mesh-controller"},
        {"source": {"component": "Chaos-Mesh"}},
        {
            "involvedObject": {
                "apiVersion": "chaos-mesh.org/v1alpha1",
                "kind": "Pod",
                "name": pod,
            }
        },
    ):
        alerter.observe_event(unhealthy(pod, 5, 0, 10, **over), at(10))
    assert alerts(sessions) == []


# ------------------------------------------------------------------ resolving


def test_resolved_after_two_minutes_healthy(alerter, sessions, clock) -> None:
    pod = pods("order")[0]
    alerter.sync_pods([pod], at(0))
    alerter.observe_pod(broken(pod, waiting="CrashLoopBackOff"), at(10))
    clock.now = at(600)
    alerter.tick()
    assert alerts(sessions)[0].status == "firing"  # still not Ready

    alerter.observe_pod(pod, at(600))  # Ready again
    clock.now = at(719)
    alerter.tick()
    assert alerts(sessions)[0].status == "firing"
    clock.now = at(721)
    alerter.tick()
    (alert,) = alerts(sessions)
    assert alert.status == "resolved" and alert.ends_at == at(721)
    assert alerter.active == {}
    with sessions() as session:  # closing the incident is someone else's decision
        assert session.get(Incident, alert.incident_id).status == "open"


def test_new_unhealthy_events_postpone_resolution(alerter, sessions, clock) -> None:
    item = pods("payment")[0]
    pod = item["metadata"]["name"]
    alerter.sync_pods([item], at(0))
    alerter.observe_event(unhealthy(pod, 3, 0, 20), at(20))
    alerter.observe_event(unhealthy(pod, 4, 0, 100), at(100))  # Ready all along
    clock.now = at(180)
    alerter.tick()
    assert alerts(sessions)[0].status == "firing"
    clock.now = at(221)
    alerter.tick()
    assert alerts(sessions)[0].status == "resolved"


def test_all_pods_must_recover_and_a_deleted_pod_counts(
    alerter, sessions, clock
) -> None:
    one, two = pods("payment")[:2]
    alerter.sync_pods([one, two], at(0))
    alerter.observe_pod(broken(one, waiting="CrashLoopBackOff"), at(1))
    alerter.observe_pod(broken(two, waiting="CrashLoopBackOff"), at(2))
    alerter.observe_pod(one, at(10))
    clock.now = at(300)
    alerter.tick()
    assert alerts(sessions)[0].status == "firing"
    alerter.observe_pod(two, at(300), deleted=True)
    clock.now = at(421)
    alerter.tick()
    assert alerts(sessions)[0].status == "resolved"


def test_a_restarted_watcher_resolves_what_it_left_firing(
    alerter, sessions, settings, clock
) -> None:
    pod = pods("order")[0]
    alerter.observe_pod(broken(pod, waiting="CrashLoopBackOff"), at(10))

    clock.now = at(1000)
    again = PlatformAlerter(sessions, settings, "shop", clock)
    assert again.load_firing() == 1
    again.tick()
    assert alerts(sessions)[0].status == "firing"  # nothing is known about pods yet
    again.sync_pods([], at(1000))  # that pod no longer exists
    clock.now = at(1121)
    again.tick()
    assert alerts(sessions)[0].status == "resolved"


def test_alert_is_kept_while_the_database_is_down(alerter, sessions, clock) -> None:
    class Down:
        def begin(self):
            raise OperationalError("insert", {}, Exception("refused"))

    alerter.sessions = Down()
    alerter.observe_pod(broken(pods("order")[0], oom_at=1), at(2))
    assert alerts(sessions) == []
    alerter.sessions = sessions
    alerter.tick()
    assert [a.name for a in alerts(sessions)] == ["OOMKilled"]


def test_late_events_of_a_deleted_pod_raise_nothing(alerter, sessions) -> None:
    item = pods("payment")[0]
    alerter.sync_pods([item], at(0))
    alerter.observe_pod(item, at(5), deleted=True)
    alerter.observe_event(unhealthy(item["metadata"]["name"], 3, 0, 20), at(20))
    assert alerts(sessions) == []
