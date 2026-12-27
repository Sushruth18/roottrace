"""Time lost between services and pod status in the pack. Hand-made telemetry, plus
the practice recordings. Offline."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.ai import devrun, pack_collect
from app.ai import evidence_pack as ep
from app.ai.evidence_pack import build_pack
from app.ai.tests.test_evidence_pack import metric, minimal
from app.ai.tests.test_verifier import answer, hyp, make_pack, make_rca, rule, run
from app.rca.signatures import platform_signatures
from app.rca.traces import edge_gaps
from app.telemetry.models import ContainerStatus, Pod, Span, Trace

T0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
GAP_SUMMARY = (
    "order calls payment: median time lost between caller and service per call "
    "2.0 ms before, 8.0 ms during the incident; payment's own work 50.0 ms before, "
    "50.0 ms during"
)


def call(
    n: int,
    lost_ms: float,
    *,
    caller="order",
    callee="payment",
    before=False,
    own_ms=50,
):
    """gateway -> caller -> callee, where the callee itself takes own_ms."""
    tid, start = f"{n:032x}", T0 + timedelta(minutes=-20 if before else 5, seconds=n)

    def span(sid, parent, service, name, kind, ms):
        return Span(
            trace_id=tid,
            span_id=sid,
            parent_span_id=parent,
            service=service,
            name=name,
            kind=kind,
            start=start,
            end=start + timedelta(milliseconds=ms),
            duration_ms=ms,
            status="ok",
        )

    return Trace(
        trace_id=tid,
        spans=[
            span(
                "a", None, "gateway", "POST /checkout", "server", lost_ms + own_ms + 30
            ),
            span("b", "a", "gateway", "POST", "client", lost_ms + own_ms + 20),
            span("c", "b", caller, "POST /orders", "server", lost_ms + own_ms + 10),
            span("d", "c", caller, "POST", "client", lost_ms + own_ms),
            span("e", "d", callee, "POST /charge", "server", own_ms),
        ],
    )


def gaps_from(before: list[Trace], during: list[Trace]):
    rca = SimpleNamespace(edge_gaps=edge_gaps(before, during))
    return pack_collect.call_gaps(rca, before, during)


def gap_items(pack: dict) -> dict[str, dict]:
    return {
        i["service"]: i
        for i in pack["evidence"]
        if i["type"] == "metric" and "time lost" in i["summary"]
    }


def status_items(pack: dict) -> list[dict]:
    return [
        i
        for i in pack["evidence"]
        if i["type"] == "k8s_event" and i["data"].get("source") == "pod_status"
    ]


# ------------------------------------------------------------------ time lost


def test_one_citable_item_per_called_service():
    before = [call(n, 2, before=True) for n in range(5)]
    during = [call(n, lost) for n, lost in enumerate((3, 5, 7, 9, 11, 1465))]
    result = build_pack(minimal(call_gaps=gaps_from(before, during)))
    items = gap_items(result.pack)
    assert set(items) == {"order", "payment"}  # the healthy connection too
    item = items["payment"]
    assert item["summary"] == GAP_SUMMARY
    assert item["data"] == {
        "unit": "ms",
        "callers": ["order"],
        "baseline": {"mean": 2, "median": 2, "samples": 5},
        # One stuck call moves the mean; the median says that it was one.
        "window": {"mean": 250, "median": 8, "max": 1465, "samples": 6},
    }
    assert items["order"]["data"]["window"]["mean"] == 10
    assert items["order"]["data"]["callers"] == ["gateway"]
    assert item["id"] in result.index


def test_the_summary_names_every_caller_and_the_service_s_own_work():
    before = [call(n, 2, before=True) for n in range(5)]
    before += [call(9, 2, caller="catalog", before=True)]
    during = [call(n, 1500, own_ms=70) for n in range(5)]
    items = gap_items(build_pack(minimal(call_gaps=gaps_from(before, during))).pack)
    text = items["payment"]["summary"]
    assert text.startswith("catalog and order call payment: ")
    assert text.endswith("payment's own work 50.0 ms before, 70.0 ms during")
    # Own work leaves out what a service waits for: order's 1,500 ms are not its own.
    assert (
        "order's own work 10.0 ms before, 10.0 ms during" in (items["order"]["summary"])
    )


def test_the_candidates_note_says_what_t_leaves_out():
    note = build_pack(minimal()).pack["candidates"]["note"]
    assert "T counts only time spent inside a service" in note
    assert "not include time lost between a caller and the service it calls" in note


@pytest.mark.parametrize(("n_before", "n_during"), [(4, 9), (9, 4), (0, 9), (9, 0)])
def test_fewer_than_five_samples_on_either_side_is_left_out(n_before, n_during):
    before = [call(n, 2, before=True) for n in range(n_before)]
    during = [call(n, 1500) for n in range(n_during)]
    assert gaps_from(before, during) == []


def test_the_gap_items_push_no_metric_out():
    metrics = [metric("payment", 0.9 - n / 10, f"signal {n}") for n in range(3)]
    before = [call(n, 2, before=True) for n in range(5)]
    gaps = gaps_from(before, [call(n, 1500) for n in range(5)])
    plain = build_pack(minimal(metrics=metrics)).pack["evidence"]
    pack = build_pack(minimal(metrics=metrics, call_gaps=gaps)).pack["evidence"]
    assert pack[: len(plain)] == plain  # same IDs as before
    assert [i["id"] for i in pack[len(plain) :]] == ["E-M-004", "E-M-005"]


def test_the_gap_items_survive_the_hard_cap(monkeypatch):
    monkeypatch.setattr(ep, "TOKEN_TARGET", 10)
    monkeypatch.setattr(ep, "TOKEN_HARD_CAP", 10)
    before = [call(n, 2, before=True) for n in range(5)]
    gaps = gaps_from(before, [call(n, 1500) for n in range(5)])
    assert set(gap_items(build_pack(minimal(call_gaps=gaps)).pack)) == {
        "order",
        "payment",
    }


def test_a_trace_shows_the_time_lost_before_each_service():
    trace = call(1, 1500)
    raw = SimpleNamespace(
        error_trace_ids={}, slow_trace_ids=[trace.trace_id], traces=[trace]
    )
    (candidate,) = pack_collect._traces(raw, SimpleNamespace(scoring_start=T0))
    (item,) = build_pack(minimal(traces=[candidate])).pack["evidence"]
    lost = {s[0]: s[3].get("lost_from_caller_ms") for s in item["data"]["spans"]}
    # The root has no caller, so it says nothing.
    assert lost == {"gateway": None, "order": 10, "payment": 1500}


# ------------------------------------------------------------------ pod status


def pod(name="payment-7c9f5d-x2k8p", **container) -> Pod:
    values = {
        "name": "payment",
        "image": "shop:payment-1",
        "ready": True,
        "restart_count": 4,
        "state": "running",
        "last_terminated_reason": "OOMKilled",
        "last_exit_code": 137,
        "last_finished_at": T0 + timedelta(minutes=12),
    }
    return Pod(
        name=name,
        namespace="shop",
        app="payment",
        phase="Running",
        created=None,
        started=None,
        owner=None,
        containers=[ContainerStatus(**(values | container))],
    )


def statuses_of(*pods: Pod):
    rca = SimpleNamespace(
        platform_signatures=platform_signatures([], pods, ["payment"], T0)
    )
    return pack_collect.pod_statuses(SimpleNamespace(pods=list(pods)), rca, T0)


def test_a_pod_status_signature_is_a_citable_event():
    result = build_pack(minimal(pod_statuses=statuses_of(pod())))
    (item,) = status_items(result.pack)
    assert item["summary"] == "OOMKilled on Pod/payment-7c9f5d-x2k8p (pod status)"
    assert (item["service"], item["id"]) == ("payment", "E-K-001")
    assert item["data"] == {
        "source": "pod_status",
        "object": "Pod/payment-7c9f5d-x2k8p",
        "reason": "OOMKilled",
        "exit_code": 137,
        "restart_count": 4,
        "last_at": "2026-11-30T10:12:00Z",
        "last_message": "Container payment last stopped: OOMKilled, exit code 137",
    }
    # Kubernetes keeps only the latest termination, so the item claims no start time.
    assert "at" not in item
    assert result.index["E-K-001"]["ts_start"] == T0 + timedelta(minutes=12)


def test_a_waiting_container_is_an_item_without_a_guessed_time():
    waiting = pod(
        state="waiting",
        state_reason="ImagePullBackOff",
        last_terminated_reason=None,
        last_exit_code=None,
        last_finished_at=None,
        restart_count=0,
    )
    (item,) = status_items(build_pack(minimal(pod_statuses=statuses_of(waiting))).pack)
    assert item["data"]["reason"] == "ImagePullBackOff"
    assert not {"last_at", "exit_code"} & set(item["data"])


def test_an_old_oomkilled_never_counts():
    old = pod(last_finished_at=T0 - timedelta(seconds=1))
    assert statuses_of(old) == []
    # Nor does it lend its time or exit code to a container that waits now.
    looping = pod(
        state="waiting",
        state_reason="CrashLoopBackOff",
        last_finished_at=T0 - timedelta(hours=2),
    )
    (status,) = statuses_of(looping)
    assert (status.reason, status.last_at, status.exit_code) == (
        "CrashLoopBackOff",
        None,
        None,
    )
    assert status.message == "Container payment is waiting: CrashLoopBackOff"


# ------------------------------------------------------------------ the verifier


def judged(category: str, item: dict):
    said = answer(hyp(support=(item["id"],), fault_category=category))
    return run(make_pack(item), said, make_rca()).hypotheses[0]


def test_the_memory_rule_accepts_the_pod_status_item():
    (item,) = status_items(build_pack(minimal(pod_statuses=statuses_of(pod()))).pack)
    first = judged("memory_exhaustion", item)
    assert rule(first, "V2") is True
    assert first.status == "evidence_verified"
    # The latest OOM comes after the symptoms: no contradiction, it is not the first.
    assert rule(first, "V3") is None
    # The other categories need what they needed before.
    assert rule(judged("pod_failure", item), "V2") is False


# ------------------------------------------------------------------ recordings

SLOW_NETWORK = ("r-20261205-003", "r-20261206-005", "r-20261207-002")
OUT_OF_MEMORY = ("r-20261206-008", "r-20261206-009")


@pytest.mark.parametrize("run_id", devrun.DEV_RUNS)
def test_the_recordings_hold_the_deciding_evidence(run_id):
    pack = devrun.build(run_id)[0]
    killed = [i for i in status_items(pack.pack) if i["data"]["reason"] == "OOMKilled"]
    assert bool(killed) == (run_id in OUT_OF_MEMORY)
    if run_id in SLOW_NETWORK:
        data = gap_items(pack.pack)["payment"]["data"]
        assert data["callers"] == ["order"]
        assert data["window"]["mean"] > 100 * data["baseline"]["mean"]
        assert min(data["baseline"]["samples"], data["window"]["samples"]) >= 5
    for item in gap_items(pack.pack).values():
        assert item["data"]["baseline"]["samples"] >= 5
        assert item["data"]["window"]["samples"] >= 5
    assert not pack.over_budget
