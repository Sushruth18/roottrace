"""Change detection on recorded watch streams plus synthetic changes."""

from __future__ import annotations

import threading
import time

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from watch_replay import (
    at,
    configmap,
    deployment,
    event,
    k8s_time,
    named,
    objects,
    replicaset,
    revision_of,
    stream,
)

from app.db.models import ChangeEvent
from app.ingest.change_watcher import (
    ChangeLog,
    ChangeTracker,
    Watcher,
    template_key,
)
from app.telemetry.changes import env_changes
from app.telemetry.k8s import WatchEvent

NEW_COMMIT = "a1b2c3d payment: refactor currency rounding"
NEW_IMAGE = "shoplite:payment-1.5.0"
OLD_IMAGE = "shoplite:payment-1.4.0"


def rows(sessions) -> list[ChangeEvent]:
    with sessions() as session:
        return list(session.scalars(select(ChangeEvent).order_by(ChangeEvent.at)))


def start(sessions, **listing) -> ChangeTracker:
    """A tracker with the baseline taken from the recorded streams."""
    tracker = ChangeTracker("shop", ChangeLog(sessions))
    tracker.baseline(
        listing.get("deployments", objects("deployments")),
        listing.get("replicasets", objects("replicasets")),
        listing.get("configmaps", objects("configmaps")),
        at=listing.get("at", at(0)),
    )
    return tracker


def rolled_out(base):
    return deployment(base, image=NEW_IMAGE, commit=NEW_COMMIT)


# ------------------------------------------------------------------ nothing to report


def test_baseline_and_the_recorded_streams_record_nothing(sessions) -> None:
    tracker = start(sessions)
    assert sorted(tracker.deployments) == ["order", "payment"]
    assert sorted(tracker.configmaps) == ["order-config", "payment-config"]
    for resource in ("deployments", "replicasets", "configmaps"):
        for line in stream(resource):
            if line["type"] != "BOOKMARK":
                tracker.handle(event(resource, line["object"], 1, line["type"]))
    assert rows(sessions) == []


def test_live_replicaset_template_matches_its_deployment() -> None:
    """The revision is found by this: checked on the recorded live objects."""
    for name in ("order", "payment"):
        current = named("deployments", name)
        matching = [
            rs
            for rs in objects("replicasets")
            if rs["metadata"]["ownerReferences"][0]["name"] == name
            and template_key(rs["spec"]["template"])
            == template_key(current["spec"]["template"])
        ]
        assert [revision_of(rs) for rs in matching] == [revision_of(current)]


def test_status_and_revision_annotation_updates_are_not_changes(sessions) -> None:
    tracker = start(sessions)
    item = named("deployments", "payment")
    item["status"]["readyReplicas"] = 0
    tracker.handle(event("deployments", item, 5))
    tracker.handle(
        event("deployments", deployment(item, revision=revision_of(item) + 1), 6)
    )
    assert rows(sessions) == []


# ------------------------------------------------------------------ the four kinds


def test_rollout_then_replicaset_fills_the_revision(sessions) -> None:
    tracker = start(sessions)
    base = named("deployments", "payment")
    changed = rolled_out(base)
    tracker.handle(event("deployments", changed, 10))

    (row,) = rows(sessions)
    assert (row.kind, row.service, row.at) == ("rollout", "payment", at(10))
    assert (row.object_kind, row.object_name, row.namespace) == (
        "Deployment",
        "payment",
        "shop",
    )
    assert row.old["images"] == {"payment": OLD_IMAGE}
    assert row.new["images"] == {"payment": NEW_IMAGE}
    assert row.old["annotations"]["roottrace.io/commit"].endswith("release 1.4.0")
    assert row.commit == row.new["annotations"]["roottrace.io/commit"] == NEW_COMMIT
    assert row.revision is None  # the ReplicaSet is not there yet
    assert row.new["generation"] == base["metadata"]["generation"] + 1
    assert "observed_generation" in row.new
    assert row.summary == f"payment rollout: {OLD_IMAGE} -> {NEW_IMAGE}"

    new_revision = revision_of(base) + 1
    new_rs = replicaset(changed, "payment-abc123", new_revision)
    tracker.handle(event("replicasets", new_rs, 11, "ADDED"))
    tracker.handle(event("replicasets", new_rs, 12))
    tracker.handle(event("deployments", deployment(changed, revision=new_revision), 13))

    (row,) = rows(sessions)  # filled in, no second change
    assert row.revision == new_revision
    assert row.new["replicaset"] == "payment-abc123"
    assert row.new["replicaset_created"] == "2026-12-04T10:00:01Z"
    assert row.at == at(10) and tracker.pending_revisions == 0


def test_replicaset_seen_before_the_deployment_still_gives_the_revision(
    sessions,
) -> None:
    tracker = start(sessions)
    base = named("deployments", "payment")
    changed = rolled_out(base)
    new_rs = replicaset(changed, "payment-abc123", revision_of(base) + 1)
    tracker.handle(event("replicasets", new_rs, 9, "ADDED"))
    tracker.handle(event("deployments", changed, 10))
    assert rows(sessions)[0].revision == revision_of(base) + 1


def test_rollback_waits_for_the_reused_replicasets_new_revision(sessions) -> None:
    """A reused ReplicaSet still has its old revision and creation time at first."""
    base = named("deployments", "payment")
    old = deployment(rolled_out(base), bump=False)
    current_revision = revision_of(base)
    reused = replicaset(
        base, "payment-old111", current_revision - 1, "2026-12-02T08:00:00Z"
    )
    tracker = start(
        sessions,
        deployments=[old],
        replicasets=[
            reused,
            replicaset(old, "payment-new222", current_revision, "2026-12-04T09:00:00Z"),
        ],
    )
    back = deployment(old, image=OLD_IMAGE, commit="e207e70 payment: release 1.4.0")
    tracker.handle(event("deployments", back, 20))
    assert rows(sessions)[0].revision is None

    reused["metadata"]["annotations"]["deployment.kubernetes.io/revision"] = str(
        current_revision + 1
    )
    tracker.handle(event("replicasets", reused, 21))
    (row,) = rows(sessions)
    assert row.revision == current_revision + 1
    assert row.at == at(20)  # when it was rolled back, which the object cannot say
    assert row.new["replicaset_created"] == "2026-12-02T08:00:00Z"


def test_restart_is_not_a_rollout(sessions) -> None:
    tracker = start(sessions)
    base = named("deployments", "order")
    restarted = deployment(base, restarted_at="2026-12-04T15:30:00+05:30")
    tracker.handle(event("deployments", restarted, 10))
    new_rs = replicaset(restarted, "order-fff000", revision_of(base) + 1)
    tracker.handle(event("replicasets", new_rs, 11, "ADDED"))

    (row,) = rows(sessions)
    assert (row.kind, row.commit) == ("restart", None)
    assert row.old["restarted_at"] is None
    assert row.new["restarted_at"] == "2026-12-04T15:30:00+05:30"
    assert row.old["template_hash"] == row.new["template_hash"]
    assert row.revision == revision_of(base) + 1


def test_new_image_with_restart_annotation_is_a_rollout(sessions) -> None:
    tracker = start(sessions)
    base = named("deployments", "payment")
    both = deployment(base, image=NEW_IMAGE, restarted_at="2026-12-04T10:00:00Z")
    tracker.handle(event("deployments", both, 10))
    assert [r.kind for r in rows(sessions)] == ["rollout"]


def test_scale(sessions) -> None:
    tracker = start(sessions)
    base = named("deployments", "payment")
    tracker.handle(event("deployments", deployment(base, replicas=0), 10))
    (row,) = rows(sessions)
    assert (row.kind, row.old["replicas"], row.new["replicas"]) == ("scale", 2, 0)
    assert row.revision is None and row.commit is None
    assert row.summary == "payment replicas 2 -> 0" and tracker.pending_revisions == 0


def test_one_generation_is_one_row_even_with_two_differences(sessions) -> None:
    tracker = start(sessions)
    base = named("deployments", "payment")
    both = deployment(base, image=NEW_IMAGE, replicas=5)
    tracker.handle(event("deployments", both, 10))
    tracker.handle(event("deployments", both, 11))
    (row,) = rows(sessions)
    assert row.kind == "rollout" and (row.old["replicas"], row.new["replicas"]) == (
        2,
        5,
    )


def test_a_generation_already_recorded_is_not_written_again(sessions) -> None:
    base = named("deployments", "payment")
    changed = rolled_out(base)
    start(sessions).handle(event("deployments", changed, 10))
    # A second watcher (or a replayed stream) that still holds the old state.
    other = ChangeTracker("shop", ChangeLog(sessions))
    other.deployments["payment"] = ChangeTracker._seen(base)
    other.handle(event("deployments", changed, 30))
    assert len(rows(sessions)) == 1 and other.log.written == 0


def with_env(base, *entries, bump: bool = True):
    """`base` with these env entries added to its first container."""
    item = deployment(base, bump=bump)
    container = item["spec"]["template"]["spec"]["containers"][0]
    container["env"] = [*container.get("env", []), *entries]
    return item


def test_env_change_records_plain_values_and_never_value_from(sessions) -> None:
    tracker = start(sessions)
    base = named("deployments", "order")
    secret = {"secretKeyRef": {"name": "shoplite-db", "key": "password"}}
    changed = with_env(
        base,
        {"name": "PAYMENT_TIMEOUT_MS", "value": "40"},
        {"name": "FROM_SECRET", "valueFrom": secret},
    )
    tracker.handle(event("deployments", changed, 10))

    (row,) = rows(sessions)
    assert row.kind == "rollout"
    assert "PAYMENT_TIMEOUT_MS" not in row.old["env"]["order"]
    assert row.new["env"]["order"]["PAYMENT_TIMEOUT_MS"] == "40"
    assert row.new["env"]["order"]["FROM_SECRET"] is None  # the name only
    assert "shoplite-db" not in str(row.new["env"])


@pytest.mark.parametrize("replicas", [None, 3])
def test_row_written_without_env_is_no_change_after_a_restart(
    sessions, replicas
) -> None:
    """With nothing else different: no row. With a real change (scale) at the same
    time: that change only, and no env is reported as added."""
    base = with_env(
        named("deployments", "order"),
        {"name": "PAYMENT_TIMEOUT_MS", "value": "40"},
        bump=False,
    )
    start(sessions, deployments=[base]).handle(
        event("deployments", deployment(base, image="shoplite:order-2.0.2"), 10)
    )
    with sessions.begin() as session:  # as the watcher wrote rows before env
        row = session.scalars(select(ChangeEvent)).one()
        row.old = {k: v for k, v in row.old.items() if k != "env"}
        row.new = {k: v for k, v in row.new.items() if k != "env"}

    live = deployment(base, image="shoplite:order-2.0.2", replicas=replicas, bump=False)
    live["metadata"]["generation"] += 2
    start(sessions, deployments=[live], at=at(100))

    later = rows(sessions)[1:]
    if replicas is None:
        assert later == []
    else:
        (caught,) = later
        assert caught.kind == "scale" and caught.old["env"] is None
        assert env_changes(caught.old, caught.new) == []


def test_configmap_keys_and_full_snapshot(sessions) -> None:
    tracker = start(sessions)
    base = named("configmaps", "order-config")
    changed = configmap(base, PAYMENT_TIMEOUT_MS="40", NEW_KEY="1")
    del changed["data"]["LOG_LEVEL"]
    tracker.handle(event("configmaps", changed, 10))

    (row,) = rows(sessions)
    assert (row.kind, row.service, row.object_kind, row.object_name) == (
        "configmap",
        "order",
        "ConfigMap",
        "order-config",
    )
    assert row.new["changed_keys"] == ["LOG_LEVEL", "NEW_KEY", "PAYMENT_TIMEOUT_MS"]
    assert row.old["data"] == base["data"]  # the whole snapshot, for a revert
    assert row.new["data"] == changed["data"]
    assert row.old["data"]["PAYMENT_TIMEOUT_MS"] == "1500"
    assert row.revision is None and row.commit is None


def test_configmap_noise_is_ignored(sessions) -> None:
    tracker = start(sessions)
    base = named("configmaps", "order-config")
    base["metadata"]["annotations"] = {"note": "x"}  # data unchanged
    tracker.handle(event("configmaps", base, 10))
    other = named("configmaps", "order-config")
    other["metadata"]["name"] = "postgres-init"
    tracker.handle(event("configmaps", other, 11, "ADDED"))
    tracker.handle(event("configmaps", configmap(other, A="b"), 12))
    assert rows(sessions) == []


def test_a_deleted_object_that_returns_is_compared_with_what_it_was(sessions) -> None:
    tracker = start(sessions)
    base = named("configmaps", "order-config")
    tracker.handle(event("configmaps", base, 10, "DELETED"))
    tracker.handle(event("configmaps", base, 11, "ADDED"))
    assert rows(sessions) == []
    tracker.handle(event("configmaps", configmap(base, DB_POOL_SIZE="1"), 12, "ADDED"))
    assert [r.new["changed_keys"] for r in rows(sessions)] == [["DB_POOL_SIZE"]]


def test_relist_records_what_was_missed(sessions) -> None:
    """After 410 Gone the listing is compared; the time is when it was noticed."""
    tracker = start(sessions)
    items = [rolled_out(named("deployments", "payment")), named("deployments", "order")]
    tracker.handle(WatchEvent("RELIST", "deployments", at(60), items=items))
    (row,) = rows(sessions)
    assert row.kind == "rollout" and row.new["catch_up"] is True and row.at == at(60)
    assert row.new["time_source"] == "watcher_catch_up"


# ------------------------------------------------------------------ restarts


def test_catch_up_on_startup(sessions) -> None:
    base = named("deployments", "payment")
    config = named("configmaps", "order-config")
    first = start(sessions)
    changed = rolled_out(base)
    first.handle(event("deployments", changed, 10))
    first.handle(event("configmaps", configmap(config, PAYMENT_TIMEOUT_MS="900"), 11))
    assert len(rows(sessions)) == 2

    # While the watcher is down: payment is rolled back and order-config edited.
    rolled_back = deployment(base, revision=revision_of(base) + 2, bump=False)
    rolled_back["metadata"]["generation"] = changed["metadata"]["generation"] + 1
    listing = {
        "deployments": [rolled_back, named("deployments", "order")],
        "replicasets": [
            # reused by the rollback: its creation time says nothing about it
            replicaset(
                base,
                "payment-old111",
                revision_of(base) + 2,
                "2026-12-02T08:00:00Z",
                history=str(revision_of(base)),
            )
        ],
        "configmaps": [
            configmap(config, PAYMENT_TIMEOUT_MS="40"),
            named("configmaps", "payment-config"),
        ],
        "at": at(100),
    }
    second = start(sessions, **listing)
    caught = rows(sessions)[2:]
    assert sorted((r.service, r.kind) for r in caught) == [
        ("order", "configmap"),
        ("payment", "rollout"),
    ]
    by_kind = {r.kind: r for r in caught}
    # Neither time is known (a reused ReplicaSet, no managedFields): when noticed.
    assert all(r.new["catch_up"] is True and r.at == at(100) for r in caught)
    assert all(r.new["time_source"] == "watcher_catch_up" for r in caught)
    # old = last recorded, new = live
    assert by_kind["rollout"].old["images"] == {"payment": NEW_IMAGE}
    assert by_kind["rollout"].new["images"] == {"payment": OLD_IMAGE}
    assert by_kind["rollout"].revision == revision_of(base) + 2
    assert by_kind["rollout"].new["replicaset"] == "payment-old111"
    assert by_kind["configmap"].old["data"]["PAYMENT_TIMEOUT_MS"] == "900"
    assert by_kind["configmap"].new["data"]["PAYMENT_TIMEOUT_MS"] == "40"
    assert second.pending_revisions == 0

    start(sessions, **listing)  # nothing new the next time
    assert len(rows(sessions)) == 4


def test_catch_up_rollout_is_dated_by_its_replicaset(sessions) -> None:
    base = named("deployments", "payment")
    first = start(sessions)
    changed = rolled_out(base)
    first.handle(event("deployments", changed, 10))
    first.handle(
        event("replicasets", replicaset(changed, "payment-abc123", 10), 11, "ADDED")
    )

    # While the watcher is down (at 200): another release, revision 11.
    again = deployment(changed, image="shoplite:payment-1.6.0", revision=11)
    listing = {
        "deployments": [again, named("deployments", "order")],
        "replicasets": [
            *objects("replicasets"),
            replicaset(changed, "payment-abc123", 10),
            replicaset(again, "payment-def456", 11, k8s_time(200)),
        ],
        "at": at(1000),
    }
    start(sessions, **listing)
    caught = rows(sessions)[1]
    assert (caught.kind, caught.revision) == ("rollout", 11)
    assert caught.at == at(200)  # not at(1000), when the watcher started
    assert caught.new["catch_up"] is True
    assert caught.new["time_source"] == "replicaset_created"
    assert caught.new["replicaset"] == "payment-def456"


def test_catch_up_configmap_is_dated_by_managed_fields(sessions) -> None:
    config = named("configmaps", "order-config")
    start(sessions).handle(
        event("configmaps", configmap(config, PAYMENT_TIMEOUT_MS="900"), 10)
    )
    edited = configmap(config, PAYMENT_TIMEOUT_MS="40")
    edited["metadata"]["managedFields"] = [
        {"manager": "kubectl-client-side-apply", "time": k8s_time(5)},
        {"manager": "kubectl-patch", "operation": "Update", "time": k8s_time(300)},
    ]
    start(sessions, configmaps=[edited], at=at(1000))
    caught = rows(sessions)[1]
    assert caught.kind == "configmap" and caught.at == at(300)
    assert caught.new["time_source"] == "managed_fields"
    assert caught.new["changed_keys"] == ["PAYMENT_TIMEOUT_MS"]


def test_catch_up_time_before_the_last_row_is_not_used(sessions) -> None:
    """A managedFields time not after the last row cannot be this change's."""
    config = named("configmaps", "order-config")
    start(sessions).handle(
        event("configmaps", configmap(config, PAYMENT_TIMEOUT_MS="900"), 10)
    )
    edited = configmap(config, PAYMENT_TIMEOUT_MS="40")
    edited["metadata"]["managedFields"] = [{"time": k8s_time(5)}]
    start(sessions, configmaps=[edited], at=at(1000))
    caught = rows(sessions)[1]
    assert caught.at == at(1000) and caught.new["time_source"] == "watcher_catch_up"


def missed_while_down(created: str, history: str | None = None) -> dict:
    """payment rolled out while the watcher was down; it never had a row (the
    inventory case of Dec 5). The watcher has a row of order-config at 10."""
    base = named("deployments", "payment")
    changed = deployment(
        base, image=NEW_IMAGE, commit=NEW_COMMIT, revision=revision_of(base) + 1
    )
    return {
        "deployments": [changed, named("deployments", "order")],
        "replicasets": [
            *objects("replicasets"),
            replicaset(
                changed, "payment-abc123", revision_of(base) + 1, created, history
            ),
        ],
        "configmaps": [recorded_config(), named("configmaps", "payment-config")],
        "at": at(1000),
    }


def recorded_config() -> dict:
    return configmap(named("configmaps", "order-config"), A="1")


def record_something_else(sessions) -> None:
    start(sessions).handle(event("configmaps", recorded_config(), 10))


def test_rollout_of_an_object_without_a_row_is_caught(sessions) -> None:
    record_something_else(sessions)
    listing = missed_while_down(k8s_time(200))
    tracker = start(sessions, **listing)

    (row,) = [r for r in rows(sessions) if r.object_kind == "Deployment"]
    base = named("deployments", "payment")
    assert (row.service, row.kind, row.at) == ("payment", "rollout", at(200))
    assert row.revision == revision_of(base) + 1 and row.commit == NEW_COMMIT
    assert row.old["images"] == {"payment": OLD_IMAGE}  # from the previous ReplicaSet
    assert row.old["replicaset"] == "payment-f55b75f7d"
    assert row.new["images"] == {"payment": NEW_IMAGE}
    assert (
        row.new["catch_up"] is True and row.new["time_source"] == "replicaset_created"
    )
    assert row.new["replicaset"] == "payment-abc123"
    assert row.summary == f"payment rollout: {OLD_IMAGE} -> {NEW_IMAGE}"
    assert tracker.pending_revisions == 0

    start(sessions, **listing)  # now it has a row: nothing new
    assert len(rows(sessions)) == 2


@pytest.mark.parametrize(
    ("created", "history", "why"),
    [
        (k8s_time(5), None, "before the watcher's first row"),
        (k8s_time(200), "3", "a reused ReplicaSet: when is unknown"),
    ],
)
def test_object_without_a_row_needs_a_known_time(sessions, created, history, why):
    record_something_else(sessions)
    start(sessions, **missed_while_down(created, history))
    assert [r.object_kind for r in rows(sessions)] == ["ConfigMap"], why


def test_no_catch_up_for_objects_without_a_row_on_a_fresh_database(sessions) -> None:
    changed = [rolled_out(named("deployments", "payment"))]
    start(sessions, deployments=changed)
    assert rows(sessions) == []
    start(sessions, **missed_while_down(k8s_time(200)))
    assert rows(sessions) == []


def test_changes_survive_a_database_outage(sessions) -> None:
    tracker = start(sessions)

    class Down:
        def begin(self):
            raise OperationalError("insert", {}, Exception("refused"))

    tracker.log.sessions = Down()
    base = named("deployments", "payment")
    changed = rolled_out(base)
    tracker.handle(event("deployments", changed, 10))
    new_rs = replicaset(changed, "payment-abc123", revision_of(base) + 1)
    tracker.handle(event("replicasets", new_rs, 11, "ADDED"))
    assert rows(sessions) == [] and len(tracker.log.queue) == 1

    tracker.log.sessions = sessions
    tracker.log.flush()
    (row,) = rows(sessions)
    assert row.at == at(10) and row.revision == revision_of(base) + 1
    assert tracker.log.queue == []


# ------------------------------------------------------------------ the process


class FakeClient:
    """list_raw answers from the recorded streams; watch plays a script, then waits."""

    def __init__(self, script: dict[str, list[WatchEvent]]) -> None:
        self.script = script

    def list_raw(self, resource, namespace):
        return objects(resource), "100"

    def watch(self, resource, namespace, version, *, timeout_s, stop):
        if resource in ("pods", "events"):
            assert version is None  # these list by themselves
        else:
            assert version == "100"  # no gap after the baseline
        yield from self.script.pop(resource, [])
        stop.wait(30)

    def close(self) -> None:
        pass


def test_watcher_runs_records_and_stops(sessions, settings, caplog) -> None:
    changed = rolled_out(named("deployments", "payment"))
    script = {"deployments": [event("deployments", changed, 10)]}
    watcher = Watcher(settings, sessions, lambda: FakeClient(script))
    result: list[int] = []
    caplog.set_level("INFO")
    thread = threading.Thread(target=lambda: result.append(watcher.run()))
    thread.start()
    deadline = time.monotonic() + 10
    while not rows(sessions) and time.monotonic() < deadline:
        time.sleep(0.05)
    watcher.stop.set()
    thread.join(10)
    assert not thread.is_alive() and result == [0]
    assert [r.kind for r in rows(sessions)] == ["rollout"]
    messages = [r.getMessage() for r in caplog.records]
    assert any(m.startswith("watcher.baseline ") for m in messages)
    recorded = next(m for m in messages if m.startswith("change.recorded "))
    for part in ('"service": "payment"', '"kind": "rollout"', '"revision": null'):
        assert part in recorded
    assert messages[-1].startswith("watcher.stopped ")


def test_watcher_stops_while_it_cannot_start(sessions, settings) -> None:
    from app.telemetry.errors import TelemetryUnavailable

    def broken():
        raise TelemetryUnavailable("kubernetes", "HTTP 401", status=401)

    watcher = Watcher(settings, sessions, broken)
    thread = threading.Thread(target=watcher.run)
    thread.start()
    watcher.stop.set()
    thread.join(10)
    assert not thread.is_alive() and rows(sessions) == []


@pytest.mark.parametrize("name", ["watch_namespace", "watch_timeout_s"])
def test_settings(settings, monkeypatch, name) -> None:
    from app.config import Settings

    assert settings.watch_namespace == "shop" and settings.watch_timeout_s == 300
    monkeypatch.setenv(f"RT_{name.upper()}", "60")
    assert str(getattr(Settings(_env_file=None), name)) == "60"
