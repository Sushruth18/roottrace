"""TelemetrySource.changes() in live (database), recording and bundle modes, and the
adapters to the scorer's ChangeRecord and the pack's change input."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from watch_replay import (
    at,
    configmap,
    deployment,
    event,
    named,
    objects,
    replicaset,
    revision_of,
)

from app.ai.evidence_pack import build_pack
from app.ai.pack_inputs import AlertInfo, IncidentInfo, PackInputs
from app.config import Settings
from app.db.models import ChangeEvent
from app.ingest.change_watcher import ChangeLog, ChangeTracker
from app.rca.changes import proximity
from app.rca.types import ChangeRecord
from app.telemetry import (
    BundleTelemetrySource,
    Change,
    LiveTelemetrySource,
    RecordingTelemetrySource,
    TelemetryMissing,
    to_change_record,
    to_pack_change,
)
from app.telemetry.changes import ChangeStore, version_of
from app.telemetry.jaeger import JaegerClient
from app.telemetry.loki import LokiClient
from app.telemetry.prometheus import PrometheusClient

START, END = at(0), at(600)


@pytest.fixture
def recorded(sessions) -> int:
    """What the watcher writes for a rollout, a config edit, a scale and a restart.
    Returns the rollout's revision."""
    tracker = ChangeTracker("shop", ChangeLog(sessions))
    tracker.baseline(
        objects("deployments"),
        objects("replicasets"),
        objects("configmaps"),
        at=at(-60),
    )
    payment = named("deployments", "payment")
    revision = revision_of(payment) + 1
    rolled = deployment(
        payment,
        image="shoplite:payment-1.5.0",
        commit="a1b2c3d payment: refactor currency rounding",
    )
    tracker.handle(event("deployments", rolled, 10))
    tracker.handle(
        event("replicasets", replicaset(rolled, "payment-abc", revision), 11)
    )
    config = named("configmaps", "order-config")
    tracker.handle(event("configmaps", configmap(config, PAYMENT_TIMEOUT_MS="40"), 20))
    tracker.handle(event("deployments", deployment(rolled, replicas=3), 30))
    order = named("deployments", "order")
    restarted = deployment(order, restarted_at="2026-12-04T10:00:40Z")
    tracker.handle(event("deployments", restarted, 40))
    return revision


def source(settings: Settings, **over) -> LiveTelemetrySource:
    return LiveTelemetrySource(
        PrometheusClient("http://prom.test", 1),
        LokiClient("http://loki.test", 1),
        JaegerClient("http://jaeger.test", 1),
        None,
        change_store=ChangeStore(settings),
        **over,
    )


def kinds(changes: list[Change]) -> list[tuple[str, str]]:
    return [(c.service, c.kind) for c in changes]


ALL = [
    ("payment", "rollout"),
    ("order", "configmap"),
    ("payment", "scale"),
    ("order", "restart"),
]


# ------------------------------------------------------------------ live


def test_live_reads_the_table(recorded, settings) -> None:
    src = source(settings)
    changes = src.changes(START, END)
    assert kinds(changes) == ALL
    rollout = changes[0]
    assert (rollout.at, rollout.object_kind, rollout.object_name) == (
        at(10),
        "Deployment",
        "payment",
    )
    assert rollout.revision == recorded and rollout.commit.startswith("a1b2c3d")
    assert rollout.changed_keys() == ["image", "roottrace.io/commit"]
    assert [c.changed_keys() for c in changes[1:]] == [
        ["PAYMENT_TIMEOUT_MS"],
        ["replicas"],
        ["restartedAt"],
    ]
    assert not any(c.catch_up for c in changes)
    # start and end are inclusive
    assert kinds(src.changes(at(20), at(30))) == ALL[1:3]
    assert src.changes(at(100), END) == []
    src.close()


def test_live_reads_one_namespace_and_skips_unusable_rows(
    recorded, settings, sessions
) -> None:
    with sessions.begin() as session:
        session.add(
            ChangeEvent(service="payment", kind="scale", at=at(50), namespace="other")
        )
        session.add(ChangeEvent(service=None, kind="scale", at=at(51)))
        session.add(ChangeEvent(service="loadgen", kind="scale", at=at(52)))
    assert kinds(source(settings).changes(START, END)) == ALL


def test_live_without_a_database_is_missing_not_a_crash(make_settings) -> None:
    settings = make_settings(
        database_url="postgresql+psycopg://rt:hunter2@127.0.0.1:1/none"
    )
    result = source(settings).changes(START, END)
    assert isinstance(result, TelemetryMissing) and not result
    assert result.source == "changes" and "database unavailable" in result.reason
    assert "hunter2" not in result.reason and "127.0.0.1" not in result.reason


def test_live_without_a_store_is_missing() -> None:
    src = LiveTelemetrySource(
        PrometheusClient("http://prom.test", 1),
        LokiClient("http://loki.test", 1),
        JaegerClient("http://jaeger.test", 1),
        None,
    )
    assert isinstance(src.changes(START, END), TelemetryMissing)


def test_from_settings_has_a_store_that_connects_only_when_asked(make_settings) -> None:
    src = LiveTelemetrySource.from_settings(
        make_settings(database_url="postgresql+psycopg://rt@127.0.0.1:1/none")
    )
    assert src.change_store is not None and src.change_store._engine is None
    src.close()


# ------------------------------------------------------------------ record and replay


def test_record_then_replay(recorded, settings, tmp_path: Path) -> None:
    rec = RecordingTelemetrySource(source(settings))
    narrow = rec.changes(at(20), at(30))
    live = rec.changes(START, END)  # the two answers add up, without duplicates
    path = tmp_path / "r-1.json.gz"
    rec.write_bundle(path, "r-1", START, END)

    replay = BundleTelemetrySource.from_file(path)
    assert replay.changes(START, END) == live
    assert replay.changes(at(20), at(30)) == narrow
    assert len(replay.bundle.changes) == len(ALL)


def test_replay_without_recorded_changes_is_missing(live_bundle) -> None:
    result = live_bundle().changes(START, END)
    assert isinstance(result, TelemetryMissing) and "not recorded" in result.reason


def test_replay_of_an_empty_recording_is_empty_not_missing(live_bundle) -> None:
    assert live_bundle(changes=[]).changes(START, END) == []


def test_write_bundle_takes_an_explicit_list(recorded, settings, live_bundle) -> None:
    changes = source(settings).changes(START, END)
    replay = live_bundle(changes=[c.model_dump(mode="json") for c in changes])
    assert replay.changes(START, END) == changes


def test_unavailable_at_recording_replays_as_missing(
    make_settings, tmp_path: Path
) -> None:
    down = make_settings(database_url="postgresql+psycopg://rt@127.0.0.1:1/none")
    rec = RecordingTelemetrySource(source(down))
    missing = rec.changes(START, END)
    rec._health = {}  # health() would probe the stores
    rec.write_bundle(tmp_path / "o.json.gz", "o", START, END)
    replay = BundleTelemetrySource.from_file(tmp_path / "o.json.gz")
    assert replay.changes(START, END) == missing


@pytest.fixture
def live_bundle(settings, tmp_path: Path):
    def make(**kwargs) -> BundleTelemetrySource:
        rec = RecordingTelemetrySource(source(settings))
        rec._health = {}
        rec.write_bundle(tmp_path / "b.json.gz", "b", START, END, **kwargs)
        return BundleTelemetrySource.from_file(tmp_path / "b.json.gz")

    return make


# ------------------------------------------------------------------ adapters


def test_to_change_record(recorded, settings) -> None:
    changes = source(settings).changes(START, END)
    records = [to_change_record(c) for c in changes]
    assert records[0] == ChangeRecord(
        service="payment",
        kind="rollout",
        at=at(10),
        old_version="1.4.0",
        new_version="1.5.0",
        revision=recorded,
        commit="a1b2c3d payment: refactor currency rounding",
        initial_deploy=False,
    )
    # Only a rollout names versions.
    assert [(r.old_version, r.new_version) for r in records[1:]] == [(None, None)] * 3
    # The scorer takes them as they are.
    result = proximity(records, {"payment": at(70), "order": at(80)})
    assert result.c["payment"] > 0 and result.c["order"] > 0


def test_to_pack_change_builds_a_pack(recorded, settings) -> None:
    changes = source(settings).changes(START, END)
    items = [to_pack_change(c, rank_score=1.0 - i / 10) for i, c in enumerate(changes)]
    rollout, config, scale, restart = items
    assert (rollout.object, rollout.old_image, rollout.new_image) == (
        "Deployment/payment",
        "shoplite:payment-1.4.0",
        "shoplite:payment-1.5.0",
    )
    assert rollout.revision == recorded and rollout.changed_keys == []
    assert config.object == "ConfigMap/order-config"
    assert [(k.key, k.old, k.new) for k in config.changed_keys] == [
        ("PAYMENT_TIMEOUT_MS", "1500", "40")
    ]
    assert [(k.key, k.old, k.new) for k in scale.changed_keys] == [
        ("spec.replicas", "2", "3")
    ]
    assert scale.old_image is None
    assert [k.key for k in restart.changed_keys] == ["restartedAt"]

    pack = build_pack(
        PackInputs(
            incident=IncidentInfo(
                incident_id="INC-0001",
                window_start=at(-300),
                window_end=END,
                alerts=[
                    AlertInfo(
                        name="HighErrorRate",
                        service="gateway",
                        severity="critical",
                        first_fired_at=at(120),
                    )
                ],
            ),
            changes=items,
        )
    )
    summaries = pack.canonical_json
    assert "rollout: image payment-1.4.0 -> payment-1.5.0" in summaries
    assert "ConfigMap/order-config edited: PAYMENT_TIMEOUT_MS" in summaries
    assert "scaled: replicas 2 -> 3" in summaries and "restarted" in summaries


@pytest.mark.parametrize(
    "image,expected",
    [
        ("shoplite:payment-1.5.0", "1.5.0"),
        ("registry:5000/shoplite:payment-1.5.0@sha256:abc", "1.5.0"),
        ("postgres:16", "16"),
        ("shoplite", None),
        (None, None),
    ],
)
def test_version_of(image, expected) -> None:
    assert version_of(image, "payment") == expected


def test_change_is_utc_and_frozen() -> None:
    change = Change(
        id="x",
        service="order",
        kind="scale",
        at=at(0).astimezone(),
        object_kind="Deployment",
        object_name="order",
    )
    assert change.at.utcoffset() == timedelta(0)
    with pytest.raises(ValueError):
        change.service = "payment"
    with pytest.raises(ValueError):
        Change.model_validate({**change.model_dump(), "service": "loadgen"})


def test_rollout_without_a_new_image_says_the_template_changed() -> None:
    side = {"images": {"order": "shoplite:order-2.0.1"}, "replicas": 1}
    change = Change(
        id="x",
        service="order",
        kind="rollout",
        at=at(0),
        object_kind="Deployment",
        object_name="order",
        old={**side, "template_hash": "a"},
        new={**side, "template_hash": "b"},
    )
    assert change.changed_keys() == ["template"]
    assert [k.key for k in to_pack_change(change).changed_keys] == ["template"]
