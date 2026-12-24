"""collect_raw, capture and the bundle leak scan, against a fake live source. No network."""

from __future__ import annotations

import gzip
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from app.ai import investigator, pack_collect, rca_adapter
from app.ai.canaries import FAKE_GOOGLE_API_KEY
from app.ai.evidence_pack import build_pack
from app.ai.pack_inputs import AlertInfo, IncidentInfo
from app.ai.rca_adapter import choose_baseline
from app.config import REPO_ROOT
from app.ingest.alerts import INVESTIGATION_WINDOW
from app.rca import config as rca_config
from app.rca.scoring import score_candidates
from app.telemetry import collect, leakscan
from app.telemetry.bundle import (
    Bundle,
    BundleTelemetrySource,
    BundleWindow,
    read_bundle,
)
from app.telemetry.capture import (
    CaptureError,
    LeakFound,
    capture,
    first_alert_at,
    summary,
)
from app.telemetry.changes import Change
from app.telemetry.collect import RawTelemetry, collect_raw, window_for_incident
from app.telemetry.errors import TelemetryMissing
from app.telemetry.models import (
    SERVICES,
    Alert,
    ConfigMap,
    ContainerImage,
    Dependency,
    Deployment,
    EventList,
    K8sEvent,
    LogEntry,
    Pod,
    Point,
    ReplicaSet,
    Series,
    Span,
    Trace,
)
from app.telemetry.source import RecordingTelemetrySource, call_key
from app.telemetry.topology import get_topology

NOW = datetime(2026, 12, 4, 16, 30, 42, tzinfo=UTC)
FIRST_ACTIVE = datetime(2026, 12, 4, 16, 23, 11, tzinfo=UTC)
RUN_ID = "r-20261204-001"
WINDOW = window_for_incident(FIRST_ACTIVE, NOW)


def _points(start: datetime, end: datetime, step_s: float, value: float) -> list[Point]:
    out, at = [], start
    while at <= end:
        out.append(Point(at=at, value=value))
        at += timedelta(seconds=step_s)
    return out


def _trace(
    n: int,
    duration_ms: float,
    error: bool = False,
    *,
    service: str = "gateway",
    at: datetime | None = None,
) -> Trace:
    start = at or WINDOW.start + timedelta(seconds=n)
    span = Span(
        trace_id=f"{n:032x}",
        span_id=f"{n:016x}",
        parent_span_id=None,
        service=service,
        name="POST /api/orders",
        kind="server",
        start=start,
        end=start + timedelta(milliseconds=duration_ms),
        duration_ms=duration_ms,
        status="error" if error else "unset",
    )
    return Trace(trace_id=span.trace_id, spans=[span])


class FakeSource:
    """A deterministic live source. `down` makes whole stores unavailable."""

    mode = "live"
    namespace = "shop"

    def __init__(
        self,
        *,
        down: tuple[str, ...] = (),
        log_line: str = "payment refused",
        plain: list[Trace] | None = None,
    ):
        # What a search without a filter matches (the baseline-period searches).
        self.plain = (
            [_trace(n, 20.0) for n in range(100, 106)] if plain is None else plain
        )
        self.down = down
        self.log_line = log_line
        self.calls: list[str] = []
        self.fired: dict[str, list[tuple[datetime, datetime, datetime]]] = {
            # service -> (active_at, first firing sample, last firing sample)
            "payment": [(FIRST_ACTIVE, FIRST_ACTIVE + timedelta(minutes=1), NOW)],
            "order": [
                (
                    FIRST_ACTIVE + timedelta(seconds=15),
                    FIRST_ACTIVE + timedelta(seconds=75),
                    NOW,
                )
            ],
        }

    def _answer(self, source: str, key: str, value):
        self.calls.append(key)
        if source in self.down:
            return TelemetryMissing(source=source, key=key, reason="store is down")
        return value

    def now(self):
        return NOW

    def health(self):
        return {
            s: "unreachable" if s in self.down else "available"
            for s in ("prometheus", "loki", "jaeger", "kubernetes")
        }

    def prom_query(self, promql, at):
        service = promql.split('service_name="')[1].split('"')[0]
        versions = ["1.4.0", "1.5.0"] if service == "payment" else ["1.4.0"]
        series = [
            Series(
                labels={"service_name": service, "service_version": v},
                points=[Point(at=at, value=float(v == "1.5.0"))],
            )
            for v in versions
        ]
        key = call_key("prom_query", promql=promql, at=at)
        return self._answer("prometheus", key, series)

    def prom_query_range(self, promql, start, end, step_s):
        key = call_key(
            "prom_query_range", promql=promql, start=start, end=end, step=step_s
        )
        if promql.startswith("ALERTS"):
            out = []
            for service, episodes in self.fired.items():
                labels = {"alertname": "HighErrorRate", "service_name": service}
                points = []
                for active_at, first, last in episodes:
                    found = _points(max(first, start), min(last, end), step_s, 1.0)
                    if promql == "ALERTS_FOR_STATE":
                        found = [
                            Point(at=p.at, value=active_at.timestamp()) for p in found
                        ]
                    points += found
                if promql != "ALERTS_FOR_STATE":
                    labels["alertstate"] = "firing"
                if points:
                    out.append(Series(labels=labels, points=points))
        else:
            out = [Series(labels={}, points=_points(start, end, step_s, 0.25))]
        return self._answer("prometheus", key, out)

    def prom_alerts(self):
        alerts = [
            Alert(
                name="HighErrorRate",
                labels={"alertname": "HighErrorRate", "service_name": s},
                state="firing",
                active_at=episodes[-1][0],
                value=0.3,
            )
            for s, episodes in self.fired.items()
        ]
        return self._answer("prometheus", call_key("prom_alerts"), alerts)

    def loki_query_range(self, logql, start, end, limit=1000, direction="backward"):
        key = call_key(
            "loki_query_range",
            logql=logql,
            start=start,
            end=end,
            limit=limit,
            direction=direction,
        )
        entry = LogEntry(
            ts=start + timedelta(seconds=1, microseconds=5),
            labels={"service_name": "payment", "level": "ERROR"},
            line=json.dumps({"level": "ERROR", "message": self.log_line}),
        )
        return self._answer("loki", key, [entry] if '"payment"' in logql else [])

    def loki_metric_range(self, logql, start, end, step_s):
        key = call_key(
            "loki_metric_range", logql=logql, start=start, end=end, step=step_s
        )
        series = Series(
            labels={"service_name": "payment"},
            points=_points(start, end, step_s, 2.0),
        )
        return self._answer("loki", key, [series])

    def jaeger_services(self):
        key = call_key("jaeger_services")
        return self._answer("jaeger", key, ["gateway", "payment"])

    def jaeger_find_traces(
        self, service, start, end, limit=20, attributes=None, min_duration_ms=None
    ):
        key = call_key(
            "jaeger_find_traces",
            service=service,
            start=start,
            end=end,
            limit=limit,
            attributes=attributes,
            min_duration_ms=min_duration_ms,
        )
        found = []
        if attributes and service in ("gateway", "payment"):
            found = [_trace(2, 40.0, True), _trace(1, 30.0, True)]
        elif min_duration_ms == 100:
            found = [_trace(n, 100.0 + n) for n in range(3, 18)]
        elif min_duration_ms is None and not attributes:
            # As Jaeger: this service's matches in the range, the most recent `limit`.
            matches = [
                t
                for t in self.plain
                if start <= t.start <= end
                and any(s.service == service for s in t.spans)
            ]
            found = sorted(matches, key=lambda t: t.start)[-limit:]
        return self._answer("jaeger", key, found)

    def jaeger_dependencies(self, end, lookback):
        key = call_key("jaeger_dependencies", end=end, lookback=lookback)
        deps = [Dependency(parent="order", child="payment", call_count=7)]
        return self._answer("jaeger", key, deps)

    def jaeger_get_trace(self, trace_id):
        raise AssertionError("searches return whole traces")

    def _k8s(self, name, value):
        return self._answer(
            "kubernetes", call_key(f"k8s_{name}", namespace="shop"), value
        )

    def k8s_pods(self):
        pods = [
            Pod(
                name=name,
                namespace="shop",
                app="payment",
                phase="Running",
                created=WINDOW.start,
                started=WINDOW.start,
                owner=None,
            )
            for name in ("payment-b", "payment-a")
        ]
        return self._k8s("pods", pods)

    def k8s_events(self, since=None):
        event = K8sEvent(
            type="Normal",
            reason="ScalingReplicaSet",
            kind="Deployment",
            name="payment",
            namespace="shop",
            count=1,
            first_at=FIRST_ACTIVE,
            last_at=FIRST_ACTIVE,
            message="Scaled up replica set",
            reporting_component="deployment-controller",
        )
        key = call_key("k8s_events", namespace="shop", since=since)
        return self._answer("kubernetes", key, EventList(events=[event], dropped=2))

    def k8s_deployments(self):
        deployment = Deployment(
            name="payment",
            namespace="shop",
            replicas=2,
            ready_replicas=2,
            updated_replicas=2,
            available_replicas=2,
            revision=3,
            generation=3,
            observed_generation=3,
            containers=[ContainerImage(name="payment", image="shoplite:payment-1.5.0")],
        )
        return self._k8s("deployments", [deployment])

    def k8s_replicasets(self):
        rs = ReplicaSet(
            name="payment-abc",
            namespace="shop",
            owner="payment",
            app="payment",
            revision=3,
            containers=[],
            commit="abc1234",
            created=WINDOW.start,
            replicas=2,
            ready_replicas=2,
        )
        return self._k8s("replicasets", [rs])

    def k8s_configmaps(self):
        cm = ConfigMap(name="order-config", namespace="shop", data={"A": "1"})
        return self._k8s("configmaps", [cm])

    def changes(self, start, end):
        change = Change(
            id=str(uuid.UUID(int=1)),
            service="payment",
            kind="rollout",
            at=FIRST_ACTIVE - timedelta(minutes=2),
            object_kind="Deployment",
            object_name="payment",
            revision=3,
            commit="abc1234",
            old={"images": {"payment": "shoplite:payment-1.4.0"}},
            new={"images": {"payment": "shoplite:payment-1.5.0"}},
        )
        key = call_key("changes", namespace="shop", start=start, end=end)
        return self._answer("changes", key, [change])

    def topology(self, start, end):
        return get_topology(self, start, end)


def _record(tmp_path: Path, src: FakeSource) -> tuple[RawTelemetry, Path]:
    recording = RecordingTelemetrySource(src)
    raw = collect_raw(recording, WINDOW)
    path = tmp_path / "b.json.gz"
    recording.write_bundle(path, RUN_ID, WINDOW.start, WINDOW.end)
    return raw, path


# ------------------------------------------------------------------ window


def test_window_is_from_45_minutes_before_the_first_alert_to_the_second_asked() -> None:
    assert collect.INCIDENT_LOOKBACK == INVESTIGATION_WINDOW  # the intake's window
    assert collect.BASELINE_LOOKBACK == rca_config.BASELINE  # what the scorer wants
    assert collect.WINDOW_LOOKBACK == timedelta(minutes=45)
    assert WINDOW.start == datetime(2026, 12, 4, 15, 38, tzinfo=UTC)
    assert WINDOW.end == datetime(2026, 12, 4, 16, 30, 42, tzinfo=UTC)
    with pytest.raises(ValueError, match="naive"):
        window_for_incident(FIRST_ACTIVE.replace(tzinfo=None), NOW)
    with pytest.raises(ValueError, match="at least one minute"):
        window_for_incident(NOW + timedelta(minutes=50), NOW)


def test_collect_cuts_the_start_to_the_minute_and_the_end_to_the_second() -> None:
    ragged = BundleWindow(
        start=WINDOW.start + timedelta(seconds=59, microseconds=999),
        end=WINDOW.end + timedelta(microseconds=987654),
    )
    a, b = FakeSource(), FakeSource()
    assert collect_raw(a, ragged).window == collect_raw(b, WINDOW).window == WINDOW
    assert a.calls == b.calls


# ------------------------------------------------------------------ collection


def test_same_window_gives_the_same_calls_and_result() -> None:
    a, b = FakeSource(), FakeSource()
    first, second = collect_raw(a, WINDOW), collect_raw(b, WINDOW)
    assert a.calls == b.calls and len(a.calls) == len(set(a.calls))
    assert first == second and first.digest() == second.digest()


def test_collect_content() -> None:
    src = FakeSource()
    raw = collect_raw(src, WINDOW)
    assert raw.gaps == []
    assert set(raw.metrics) == {"request_rate", "error_ratio_5xx", "latency_p95"}
    for by_service in (*raw.metrics.values(), raw.error_logs, raw.error_counts):
        assert list(by_service) == list(SERVICES)
    assert set(raw.unavailable) == {"cpu", "memory"}
    assert list(raw.version_split) == ["payment"]  # only it ran two versions
    assert len(raw.error_logs["payment"]) == 1 and raw.error_counts["order"] == []
    assert raw.error_trace_ids["gateway"] == [f"{1:032x}", f"{2:032x}"]
    assert raw.error_trace_ids["order"] == []
    # 10 longest of the 15 slow ones, longest first
    assert raw.slow_trace_ids == [f"{n:032x}" for n in range(17, 7, -1)]
    # 2 error, 15 slow, 6 from the baseline period
    assert len(raw.traces) == len({t.trace_id for t in raw.traces}) == 23
    assert raw.topology.source == "jaeger" and raw.events_dropped == 2
    assert [p.name for p in raw.pods] == ["payment-a", "payment-b"]
    assert raw.changes[0].commit == "abc1234"

    searches = [c for c in src.calls if c.startswith("jaeger_find_traces")]
    slice_ends = ("15:47:45", "15:57:45", "16:07:45")
    baseline = [
        c for c in searches if any(f'"end":"2026-12-04T{e}Z"' in c for e in slice_ends)
    ]
    assert len(searches) - len(baseline) == len(SERVICES) + len(collect.SLOW_TIERS_MS)
    assert len(baseline) == collect.BASELINE_SLICES * len(SERVICES)
    others = set(searches) - set(baseline)
    assert all('"end":"2026-12-04T16:30:27Z"' in c for c in others)  # 15 s settle
    asked = [
        json.loads(c.split(" ", 1)[1]) for c in baseline if '"service":"gateway"' in c
    ]
    assert [(q["start"][11:19], q["limit"]) for q in asked] == [
        ("15:38:00", 7),
        ("15:48:00", 7),
        ("15:58:00", 6),
    ]
    changes = next(c for c in src.calls if c.startswith("changes"))
    assert '"start":"2026-12-04T15:08:00Z"' in changes  # window start - 30 min
    # The result is JSON and reads back equal.
    assert RawTelemetry.model_validate_json(raw.to_json()) == raw


def test_unavailable_stores_are_gaps_not_errors() -> None:
    raw = collect_raw(FakeSource(down=("jaeger", "changes")), WINDOW)
    assert {g.source for g in raw.gaps} == {"jaeger", "changes"}
    assert {"topology", "changes", "jaeger_services"} <= {g.field for g in raw.gaps}
    assert raw.traces == [] and raw.changes == []
    assert raw.topology.source == "static" and "store is down" in raw.topology.note


@pytest.mark.parametrize("down", [(), ("jaeger",), ("loki", "kubernetes", "changes")])
def test_replay_gives_identical_raw_telemetry(tmp_path, down) -> None:
    raw, path = _record(tmp_path, FakeSource(down=down))
    replay = BundleTelemetrySource.from_file(path)
    assert replay.window() == WINDOW and replay.now() == WINDOW.end
    replayed = collect_raw(replay, replay.window())
    assert replayed == raw and replayed.to_json() == raw.to_json()
    assert not any("not recorded" in g.reason for g in replayed.gaps)


def test_another_window_is_not_in_the_bundle(tmp_path) -> None:
    _, path = _record(tmp_path, FakeSource())
    later = BundleWindow(start=WINDOW.start, end=WINDOW.end + timedelta(minutes=1))
    raw = collect_raw(BundleTelemetrySource.from_file(path), later)
    assert any("not recorded" in g.reason for g in raw.gaps)


def test_queries_are_those_of_the_catalog() -> None:
    catalog = yaml.safe_load(
        (REPO_ROOT / "deploy" / "observability" / "queries.yaml").read_text()
    )
    queries = {
        q["id"]: (q.get("params") or {}).get("query") for q in catalog["queries"]
    }

    def same(a: str, b: str) -> bool:
        return "".join(a.split()) == "".join(b.split())

    assert same(queries["prom.request_rate"], collect.REQUEST_RATE_Q)
    assert same(queries["prom.error_ratio"], collect.ERROR_RATIO_Q)
    assert same(queries["prom.latency_p95"], collect.LATENCY_P95_Q)
    assert same(
        queries["prom.requests_by_version"].replace("15m", "$range"),
        collect.REQUESTS_BY_VERSION_Q,
    )
    assert same(
        queries["prom.error_ratio_by_version"].replace("15m", "$range"),
        collect.ERROR_RATIO_BY_VERSION_Q,
    )
    assert same(
        queries["loki.error_logs"].replace('level="ERROR"', collect.ERROR_LEVELS),
        collect.ERROR_LOGS_Q,
    )


# ------------------------------------------------------------------ baseline traces

# The baseline period of WINDOW: its first 30 minutes (up to first alert - 15 min).
PERIOD_END = WINDOW.start + collect.BASELINE_LOOKBACK


def _plain(
    n: int, before_end_s: float, service: str = "gateway", error: bool = False
) -> Trace:
    at = PERIOD_END - timedelta(seconds=before_end_s)
    return _trace(n, 20.0, error, service=service, at=at)


def _in_slice(
    i: int, n: int, second: int, service: str = "gateway", error: bool = False
) -> Trace:
    """A trace `second` seconds into slice `i` (0: the oldest) of the baseline period."""
    at = WINDOW.start + i * collect.BASELINE_SLICE + timedelta(seconds=second)
    return _trace(n, 20.0, error, service=service, at=at)


def _ids(raw: RawTelemetry) -> set[int]:
    """The numbers of the traces that are neither error nor slow search results."""
    return {n for t in raw.traces if (n := int(t.trace_id, 16)) >= 1000}


def test_the_slices_share_the_traces_per_service() -> None:
    assert collect.BASELINE_SLICE == timedelta(minutes=10)
    assert collect.BASELINE_SLICE_DEPTHS == (7, 7, 6)
    assert sum(collect.BASELINE_SLICE_DEPTHS) == collect.BASELINE_TRACES_PER_SERVICE


def test_baseline_traces_are_non_error_and_capped_per_slice() -> None:
    # gateway: 10 matches in each slice (higher number: later), the latest one failed
    gateway = [
        _in_slice(i, 1000 + 100 * i + n, 100 + n, error=n == 9)
        for i in range(3)
        for n in range(10)
    ]
    payment = [_in_slice(1, 3000 + n, 200 + n, "payment") for n in range(3)]
    raw = collect_raw(FakeSource(plain=gateway + payment), WINDOW)
    # Of each slice's 7, 7 and 6 most recent, the error trace is dropped, not replaced.
    assert _ids(raw) == {
        *range(1003, 1009),
        *range(1103, 1109),
        *range(1204, 1209),
        3000,
        3001,
        3002,
    }
    assert not any(g.field.startswith("baseline_traces") for g in raw.gaps)
    # Neither error nor slow results: the pack's trace lists are as before.
    plain = collect_raw(FakeSource(), WINDOW)
    assert raw.slow_trace_ids == plain.slow_trace_ids
    assert raw.error_trace_ids == plain.error_trace_ids


class _IgnoresTime(FakeSource):
    """Answers a plain search with every trace, whatever range and depth were asked."""

    def jaeger_find_traces(
        self, service, start, end, limit=20, attributes=None, min_duration_ms=None
    ):
        found = super().jaeger_find_traces(
            service, start, end, limit, attributes, min_duration_ms
        )
        if attributes or min_duration_ms is not None:
            return found
        return list(self.plain) if service == "gateway" else []


def test_only_traces_of_the_baseline_period_are_collected() -> None:
    inside = [_plain(1000 + i, 60 + i) for i in range(5)]
    edge = _trace(1100, 20.0, at=WINDOW.start)
    outside = [
        _trace(4000, 20.0, at=PERIOD_END),
        _trace(4001, 20.0, at=PERIOD_END + timedelta(minutes=5)),
        _trace(4002, 20.0, at=WINDOW.start - timedelta(seconds=1)),
    ]
    raw = collect_raw(_IgnoresTime(plain=[*inside, edge, *outside]), WINDOW)
    assert _ids(raw) == {1000, 1001, 1002, 1003, 1004, 1100}
    many = [_in_slice(i, 5000 + 100 * i + n, n) for i in range(3) for n in range(30)]
    capped = collect_raw(_IgnoresTime(plain=many), WINDOW)
    assert len(_ids(capped)) == collect.BASELINE_TRACES_PER_SERVICE


@pytest.mark.parametrize("minutes_short", [1, 30])
def test_a_window_shorter_than_45_minutes_asks_nothing_new(minutes_short) -> None:
    start = WINDOW.start + timedelta(minutes=52 - 45 + minutes_short)
    short = BundleWindow(start=start, end=WINDOW.end)
    assert short.end - short.start < collect.WINDOW_LOOKBACK
    pool = [_trace(1000 + i, 20.0, at=start + timedelta(seconds=i)) for i in range(9)]
    src = FakeSource(plain=pool)
    raw = collect_raw(src, short)
    searches = [c for c in src.calls if c.startswith("jaeger_find_traces")]
    assert len(searches) == len(SERVICES) + len(collect.SLOW_TIERS_MS)
    assert raw == collect_raw(FakeSource(plain=[]), short) and raw.gaps == []


def test_a_window_of_exactly_45_minutes_has_baseline_searches() -> None:
    window = BundleWindow(start=WINDOW.end - collect.WINDOW_LOOKBACK, end=WINDOW.end)
    src = FakeSource(plain=[])
    collect_raw(src, window)
    searches = [c for c in src.calls if c.startswith("jaeger_find_traces")]
    slices = collect.BASELINE_SLICES
    assert len(searches) == (1 + slices) * len(SERVICES) + len(collect.SLOW_TIERS_MS)


@pytest.mark.parametrize("found", [0, 4])
def test_too_few_baseline_traces_is_a_gap_not_an_error(tmp_path, found) -> None:
    src = FakeSource(plain=[_plain(1000 + i, 60 + i) for i in range(found)])
    raw, path = _record(tmp_path, src)
    assert len(_ids(raw)) == found
    (gap,) = raw.gaps
    assert (gap.field, gap.source) == ("baseline_traces", "jaeger")
    assert gap.reason.startswith(f"{found} non-error traces in the baseline period")
    replay = BundleTelemetrySource.from_file(path)
    assert collect_raw(replay, replay.window()) == raw


def test_an_empty_slice_is_no_gap_while_the_total_is_enough() -> None:
    pool = [_in_slice(2, 1000 + n, n) for n in range(5)]
    raw = collect_raw(FakeSource(plain=pool), WINDOW)
    assert len(_ids(raw)) == 5 and raw.gaps == []


class _DropsSlices(FakeSource):
    """Does not answer payment's plain searches of the slices in `lost`."""

    def __init__(self, lost: tuple[int, ...], **kwargs) -> None:
        super().__init__(**kwargs)
        self.lost = {WINDOW.start + i * collect.BASELINE_SLICE for i in lost}

    def jaeger_find_traces(
        self, service, start, end, limit=20, attributes=None, min_duration_ms=None
    ):
        found = super().jaeger_find_traces(
            service, start, end, limit, attributes, min_duration_ms
        )
        plain = not attributes and min_duration_ms is None
        if plain and service == "payment" and start in self.lost:
            return TelemetryMissing(source="jaeger", key=self.calls[-1], reason="slow")
        return found


@pytest.mark.parametrize("lost", [(0,), (0, 2)])
def test_an_unanswered_slice_is_one_gap_for_its_service(tmp_path, lost) -> None:
    pool = [_in_slice(i, 3000 + i, 5, "payment") for i in range(3)]
    pool += [_in_slice(1, 1000 + n, n) for n in range(5)]
    raw, path = _record(tmp_path, _DropsSlices(lost, plain=pool))
    (gap,) = raw.gaps
    assert (gap.field, gap.reason) == ("baseline_traces.payment", "slow")
    answered = {3000 + i for i in range(3) if i not in lost}
    assert _ids(raw) == answered | set(range(1000, 1005))  # the rest is still read
    replay = BundleTelemetrySource.from_file(path)
    assert collect_raw(replay, replay.window()) == raw


def test_a_store_that_is_down_gives_one_baseline_gap_per_service() -> None:
    raw = collect_raw(FakeSource(down=("jaeger",)), WINDOW)
    fields = [g.field for g in raw.gaps if g.field.startswith("baseline_traces")]
    assert fields == [f"baseline_traces.{s}" for s in SERVICES]


def test_collected_baseline_traces_reach_the_scorer() -> None:
    assert collect.BASELINE_MIN_TRACES == rca_adapter.MIN_BASELINE_TRACES
    raw = collect_raw(FakeSource(), WINDOW)
    baseline = choose_baseline(raw, FIRST_ACTIVE)
    assert baseline.scoring_start == PERIOD_END
    before, _ = rca_adapter.split_traces(raw.traces, baseline.scoring_start)
    assert before
    assert "no baseline traces: added self-time is not computed" not in (
        pack_collect.gaps_of(raw, baseline)
    )


# ------------------------------------------------------------------ the window's end


FIXTURES = Path(__file__).resolve().parent / "fixtures"
WHOLE_MINUTE = BundleWindow(
    start=datetime(2026, 12, 4, 15, 38, tzinfo=UTC),
    end=datetime(2026, 12, 4, 16, 30, tzinfo=UTC),
)
# What a live investigation asks at 16:30:42.
AT_42 = BundleWindow(start=WHOLE_MINUTE.start, end=NOW)


def _calls(window: BundleWindow) -> list[tuple[str, dict]]:
    src = FakeSource()
    collect_raw(src, window)
    split = (call.partition(" ") for call in src.calls)
    return [(method, json.loads(params)) for method, _, params in split]


def test_a_whole_minute_window_asks_exactly_the_saved_calls() -> None:
    """fixtures/whole_minute_calls.txt was written by the collector that cut both ends to
    the minute. Recordings made with it hold these keys: never regenerate the file
    without raising COLLECTOR_VERSION."""
    saved = (FIXTURES / "whole_minute_calls.txt").read_text(encoding="utf-8")
    src = FakeSource()
    raw = collect_raw(src, WHOLE_MINUTE)
    assert src.calls == saved.splitlines()
    assert raw.window == WHOLE_MINUTE


def test_the_window_is_still_at_least_one_minute() -> None:
    minute = WHOLE_MINUTE.end
    within = BundleWindow(start=minute, end=minute + timedelta(seconds=59))
    with pytest.raises(ValueError, match="at least one minute"):
        collect_raw(FakeSource(), within)
    shortest = BundleWindow(start=minute, end=minute + timedelta(seconds=60))
    assert collect_raw(FakeSource(), shortest).window == shortest


def test_which_calls_end_at_the_minute_and_which_at_the_second() -> None:
    minute, second = "2026-12-04T16:30:00Z", "2026-12-04T16:30:42Z"
    calls = _calls(AT_42)

    def ends(method: str, param: str = "end") -> set[str]:
        return {params[param] for name, params in calls if name == method}

    assert ends("prom_query_range") == {minute}  # alerts and metrics
    assert ends("loki_metric_range") == {minute}
    assert ends("jaeger_dependencies") == {minute}
    assert ends("jaeger_dependencies", "lookback") == {52 * 60}
    assert ends("loki_query_range") == {second}
    assert ends("changes") == {second}
    assert ends("prom_query", "at") == {second}
    split = [params["promql"] for name, params in calls if name == "prom_query"]
    assert split and all("[3162s]" in promql for promql in split)  # 52 min 42 s
    searches = [p for name, p in calls if name == "jaeger_find_traces"]
    filtered = [p for p in searches if "attributes" in p or "min_duration_ms" in p]
    assert {p["end"] for p in filtered} == {"2026-12-04T16:30:27Z"}  # 15 s settle
    # Nothing else moved: the same calls in the same order, the baseline searches too.
    whole = _calls(WHOLE_MINUTE)
    assert [name for name, _ in calls] == [name for name, _ in whole]
    assert [p for p in searches if p not in filtered] == [
        p
        for name, p in whole
        if name == "jaeger_find_traces"
        and "attributes" not in p
        and "min_duration_ms" not in p
    ]


class _LastSeconds(FakeSource):
    """Payment's first error line and a change to it, both after the last whole minute.
    Like the stores, it answers only with what is in the range asked: Loki's end is
    exclusive, the change table's is not."""

    LINE_AT = WHOLE_MINUTE.end + timedelta(seconds=16)
    CHANGE_AT = WHOLE_MINUTE.end + timedelta(seconds=9)

    def loki_query_range(self, logql, start, end, limit=1000, direction="backward"):
        found = super().loki_query_range(logql, start, end, limit, direction)
        late = [e.model_copy(update={"ts": self.LINE_AT}) for e in found]
        return [e for e in late if start <= e.ts < end]

    def changes(self, start, end):
        found = super().changes(start, end)
        late = [c.model_copy(update={"at": self.CHANGE_AT}) for c in found]
        return [c for c in late if start <= c.at <= end]


def _pack(raw: RawTelemetry):
    baseline = choose_baseline(raw, FIRST_ACTIVE)
    edges = pack_collect.edges_of(raw)
    rca = score_candidates(rca_adapter.to_rca_inputs(raw, baseline, edges))
    incident = IncidentInfo(
        incident_id="INC-0001",
        window_start=raw.window.start,
        window_end=raw.window.end,
        alerts=[_alert(FIRST_ACTIVE)],
    )
    return build_pack(
        pack_collect.build_pack_inputs(raw, rca, baseline, incident, edges)
    )


def test_the_last_seconds_reach_the_evidence_pack() -> None:
    raw = collect_raw(_LastSeconds(), window_for_incident(FIRST_ACTIVE, NOW))
    items = list(_pack(raw).index.values())
    (log,) = [e for e in items if e["type"] == "log_cluster"]
    assert log["service"] == "payment" and "payment refused" in str(log)
    (change,) = [e for e in items if e["type"] == "change"]
    assert change["service"] == "payment" and "1.5.0" in str(change)


def test_metrics_that_stop_at_the_minute_do_not_lower_the_coverage() -> None:
    whole, at_42 = (collect_raw(FakeSource(), w) for w in (WHOLE_MINUTE, AT_42))
    last = at_42.metrics["error_ratio_5xx"]["payment"][0].points[-1].at
    assert at_42.window.end - last == timedelta(seconds=42)
    coverage = pack_collect.coverage_of(at_42)
    assert {row["metrics"] for row in coverage.values()} == {"available"}
    assert coverage == pack_collect.coverage_of(whole)
    baseline = choose_baseline(at_42, FIRST_ACTIVE)
    assert baseline == choose_baseline(whole, FIRST_ACTIVE)
    assert pack_collect.gaps_of(at_42, baseline) == pack_collect.gaps_of(
        whole, baseline
    )


def test_a_window_that_ends_between_minutes_replays_identically(tmp_path) -> None:
    result = capture(RUN_ID, tmp_path / "b.json.gz", source=_LastSeconds())
    replay = BundleTelemetrySource.from_file(result.path)
    assert replay.window() == AT_42 and replay.now() == NOW
    replayed = collect_raw(replay, replay.window())
    assert replayed == result.raw and replayed.gaps == []
    assert replayed.error_logs["payment"] and replayed.changes


# ------------------------------------------------------------------ first alert


def test_first_alert_is_the_active_at_of_the_current_incident() -> None:
    src = FakeSource()
    # An older, separate incident more than 5 minutes before is not part of this one.
    src.fired["payment"].insert(
        0,
        (
            NOW - timedelta(minutes=40),
            NOW - timedelta(minutes=39),
            NOW - timedelta(minutes=30),
        ),
    )
    assert first_alert_at(src, NOW) == FIRST_ACTIVE


def test_no_recent_alert() -> None:
    src = FakeSource()
    src.fired = {}
    assert first_alert_at(src, NOW) is None
    src.fired = {
        "order": [
            (
                NOW - timedelta(minutes=20),
                NOW - timedelta(minutes=19),
                NOW - timedelta(minutes=10),
            )
        ]
    }
    assert first_alert_at(src, NOW) is None
    with pytest.raises(CaptureError, match="cannot read ALERTS"):
        first_alert_at(FakeSource(down=("prometheus",)), NOW)


# ------------------------------------------------------------------ capture


def test_capture_writes_a_replayable_bundle(tmp_path) -> None:
    out = tmp_path / "bundles" / f"{RUN_ID}.json.gz"
    result = capture(RUN_ID, out, source=FakeSource())
    assert result.first_alert_at == FIRST_ACTIVE and result.window == WINDOW
    bundle = read_bundle(out)
    assert bundle.run_id == RUN_ID and bundle.window == WINDOW
    assert bundle.meta.recorder_version == "1+collect.1"
    assert bundle.meta.health["loki"] == "available"
    assert {a.labels["service_name"] for a in bundle.alerts} == {"payment", "order"}
    assert list(out.parent.iterdir()) == [out]
    text = "\n".join(summary(result))
    assert "payment rollout revision=3 commit=abc1234" in text
    assert "leak scan: clean" in text and result.raw.digest() in text
    with pytest.raises(CaptureError, match="never rewritten"):
        capture(RUN_ID, out, source=FakeSource())


def test_capture_without_an_alert_takes_the_last_45_minutes(tmp_path) -> None:
    src = FakeSource()
    src.fired = {}
    result = capture(RUN_ID, tmp_path / "b.json.gz", source=src)
    assert result.first_alert_at is None
    # 45 minutes before 16:30:42, cut to the minute
    assert result.window.start == datetime(2026, 12, 4, 15, 45, tzinfo=UTC)
    assert result.window.end == NOW
    assert "the window is the last 45 minutes" in "\n".join(summary(result))


def _alert(first_fired_at: datetime) -> AlertInfo:
    return AlertInfo(
        name="HighErrorRate",
        service="payment",
        severity="critical",
        first_fired_at=first_fired_at,
    )


def test_live_investigation_and_capture_use_the_same_window(tmp_path) -> None:
    live_src = FakeSource()
    live = investigator._collect(live_src, [_alert(FIRST_ACTIVE)])
    captured = capture(RUN_ID, tmp_path / "b.json.gz", source=FakeSource())
    assert live.window == captured.window == WINDOW
    assert live == captured.raw
    replay = BundleTelemetrySource.from_file(captured.path)
    replayed = investigator._collect(replay, [_alert(FIRST_ACTIVE)])
    assert replayed.window == WINDOW and replayed.digest() == live.digest()


def test_a_new_window_gives_the_scorer_its_full_baseline() -> None:
    raw = collect_raw(FakeSource(), WINDOW)
    baseline = choose_baseline(raw, FIRST_ACTIVE)
    assert baseline.full and baseline.minutes == 30 and baseline.gap is None
    old = BundleWindow(start=WINDOW.start + collect.BASELINE_LOOKBACK, end=WINDOW.end)
    short = choose_baseline(collect_raw(FakeSource(), old), FIRST_ACTIVE)
    assert short.gap and short.gap.startswith("short baseline")


def test_a_bundle_with_the_old_15_minute_window_replays_unchanged(tmp_path) -> None:
    old = BundleWindow(start=WINDOW.start + collect.BASELINE_LOOKBACK, end=WINDOW.end)
    recording = RecordingTelemetrySource(FakeSource())
    raw = collect_raw(recording, old)
    path = tmp_path / "old.json.gz"
    recording.write_bundle(path, RUN_ID, old.start, old.end)
    replay = BundleTelemetrySource.from_file(path)
    replayed = investigator._collect(replay, [_alert(FIRST_ACTIVE)])
    assert replayed.window == old and replayed.digest() == raw.digest()
    assert replayed.gaps == []


@pytest.mark.parametrize(
    "name", ["eval/bundles/r-20261204-001", ".local/bundles/r-20261205-003"]
)
def test_bundles_captured_before_the_longer_window_still_load(name) -> None:
    path = REPO_ROOT / f"{name}.json.gz"
    if not path.exists():
        pytest.skip(f"{path.name} is not on this machine")
    src = BundleTelemetrySource.from_file(path)
    raw = collect_raw(src, src.window())
    assert raw.window == src.window() and raw.gaps == []  # every call was recorded
    assert raw.window.end - raw.window.start < collect.WINDOW_LOOKBACK
    assert raw.traces and raw.changes


def test_capture_keeps_nothing_when_the_scan_finds_something(tmp_path) -> None:
    src = FakeSource(log_line="chaos experiment started")
    with pytest.raises(LeakFound) as raised:
        capture(RUN_ID, tmp_path / "b.json.gz", source=src)
    assert raised.value.findings[0].match == "chaos"
    assert "experiment started" not in str(raised.value)  # the line is not printed
    assert list(tmp_path.iterdir()) == []


def test_capture_refuses_the_record_folder(tmp_path) -> None:
    with pytest.raises(CaptureError):
        capture(RUN_ID, tmp_path / "ground_truth" / "x.json.gz", source=FakeSource())


# ------------------------------------------------------------------ leak scan


@pytest.mark.parametrize(
    "text",
    [
        "Fault",
        "a chaos-mesh object",
        "scenario_id",
        "_injected_at",
        "3canaries",
        "canary",
        "Ground Truth",
        "ground_truth/x",
        "run r-20261204-002",
        f"{RUN_ID}.json",
        "r-20261130-001",
    ],
)
def test_leak_scan_finds(text: str) -> None:
    assert leakscan.scan_data({"a": [{"b": text}]}, RUN_ID)
    assert leakscan.scan_data({text: 1}, RUN_ID)  # keys too


@pytest.mark.parametrize(
    "text",
    [
        "default-scheduler",
        "segfault",
        "background truthfulness",
        RUN_ID,
        f"eval/bundles/{RUN_ID}.json.gz",
        "payment refused",
    ],
)
def test_leak_scan_passes(text: str) -> None:
    assert leakscan.scan_data({"a": [{"b": text}]}, RUN_ID) == []


def test_leak_scan_looks_inside_escaped_json(tmp_path) -> None:
    # In the raw file this reads "\\nfault": a letter before the word.
    assert leakscan.scan_data({"line": "x\nfault"}, RUN_ID)


def test_planted_secret_lines_are_counted_not_flagged(tmp_path) -> None:
    src = FakeSource(log_line=f"client initialised with api_key={FAKE_GOOGLE_API_KEY}")
    result = capture(RUN_ID, tmp_path / "b.json.gz", source=src)
    assert result.planted_secret_lines == 1


def test_leakscan_cli(tmp_path, capsys) -> None:
    good, bad, junk = (tmp_path / n for n in ("good.gz", "bad.gz", "junk.gz"))
    data = Bundle.empty("shop").model_dump(mode="json") | {"run_id": RUN_ID}
    good.write_bytes(gzip.compress(json.dumps(data).encode()))
    data["missing"] = {"inject": 1}
    bad.write_bytes(gzip.compress(json.dumps(data).encode()))
    junk.write_bytes(b"not gzip")
    assert leakscan.main([str(good)]) == 0
    assert leakscan.main([str(good), str(bad)]) == 1
    assert leakscan.main([str(junk)]) == 2
    assert "word 'inject' at missing.inject (key)" in capsys.readouterr().out


def _bundle_file(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = Bundle.empty("shop").model_dump(mode="json") | {"run_id": RUN_ID}
    path.write_bytes(gzip.compress(json.dumps(data).encode()))
    return path


def test_leakscan_relative_path_is_from_the_working_directory(
    tmp_path, monkeypatch, capsys
) -> None:
    # The Dec 5 failure: run from backend/, the bundle under ../.local/bundles/.
    _bundle_file(tmp_path / ".local" / "bundles" / f"{RUN_ID}.json.gz")
    (tmp_path / "backend").mkdir()
    monkeypatch.chdir(tmp_path / "backend")
    monkeypatch.setattr(leakscan, "REPO_ROOT", tmp_path / "elsewhere")
    assert leakscan.main([f"../.local/bundles/{RUN_ID}.json.gz"]) == 0
    assert "leak scan clean" in capsys.readouterr().out


def test_leakscan_falls_back_to_the_repo_root(tmp_path, monkeypatch) -> None:
    # CLAUDE.md: cd backend && ... leakscan eval/bundles/<id>.json.gz
    repo = tmp_path / "repo"
    _bundle_file(repo / "eval" / "bundles" / f"{RUN_ID}.json.gz")
    (repo / "backend").mkdir()
    monkeypatch.chdir(repo / "backend")
    monkeypatch.setattr(leakscan, "REPO_ROOT", repo)
    assert leakscan.main([f"eval/bundles/{RUN_ID}.json.gz"]) == 0


def test_leakscan_prefers_the_working_directory(tmp_path, monkeypatch) -> None:
    here = _bundle_file(tmp_path / "cwd" / "b.json.gz")
    _bundle_file(tmp_path / "repo" / "b.json.gz")
    monkeypatch.setattr(leakscan, "REPO_ROOT", tmp_path / "repo")
    assert leakscan.resolve(Path("b.json.gz"), cwd=tmp_path / "cwd") == here
    absolute = tmp_path / "x.gz"
    assert leakscan.resolve(absolute, cwd=tmp_path / "cwd") == absolute


def test_leakscan_missing_file_names_the_path_it_tried(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(leakscan, "REPO_ROOT", tmp_path / "repo")
    assert leakscan.main(["nope.json.gz"]) == 2
    err = capsys.readouterr().err
    assert str(tmp_path / "nope.json.gz") in err and "FileNotFoundError" in err


def test_leakscan_help_says_paths_are_relative_to_where_you_run_it(capsys) -> None:
    with pytest.raises(SystemExit):
        leakscan.main(["--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    assert "relative to the directory you run this from" in help_text
