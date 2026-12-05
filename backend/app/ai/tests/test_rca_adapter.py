"""rca_adapter and pack_collect on the recorded bundle r-20261204-001. Offline."""

from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from app.ai import pack_collect, rca_adapter
from app.ai.evidence_pack import build_pack
from app.ai.pack_inputs import AlertInfo, IncidentInfo
from app.rca.scoring import score_candidates
from app.telemetry import BundleTelemetrySource, collect_raw
from app.telemetry.models import SERVICES, K8sEvent, Point, Series

BUNDLES = Path(__file__).resolve().parents[4] / "eval" / "bundles"
FIRST_ALERT = datetime(2026, 12, 4, 16, 10, 7, 873202, tzinfo=UTC)


@lru_cache
def raw_telemetry():
    source = BundleTelemetrySource.from_file(BUNDLES / "r-20261204-001.json.gz")
    return collect_raw(source, source.window())


def built():
    raw = raw_telemetry()
    baseline = rca_adapter.choose_baseline(raw, FIRST_ALERT)
    edges = pack_collect.edges_of(raw)
    rca = score_candidates(rca_adapter.to_rca_inputs(raw, baseline, edges))
    return raw, baseline, edges, rca


def with_earlier_points(raw, minutes: int):
    """The same telemetry with metric data reaching `minutes` before the window."""

    def extend(series: Series) -> Series:
        first = series.points[0]
        earlier = [
            Point(at=first.at - timedelta(minutes=m), value=first.value)
            for m in range(minutes, 0, -1)
        ]
        return series.model_copy(update={"points": earlier + series.points})

    metrics = {
        signal: {s: [extend(x) for x in found] for s, found in by_service.items()}
        for signal, by_service in raw.metrics.items()
    }
    return raw.model_copy(update={"metrics": metrics})


def test_short_baseline_ends_five_minutes_before_the_first_alert():
    baseline = rca_adapter.choose_baseline(raw_telemetry(), FIRST_ALERT)
    assert baseline.scoring_start == FIRST_ALERT - timedelta(minutes=5)
    assert (baseline.minutes, baseline.full) == (10, False)
    assert baseline.gap == "short baseline: 10 min (target 30)"


def test_a_change_before_the_alert_moves_the_baseline_end_earlier():
    raw = raw_telemetry()
    early = raw.changes[0].model_copy(update={"at": FIRST_ALERT - timedelta(minutes=8)})
    baseline = rca_adapter.choose_baseline(
        raw.model_copy(update={"changes": [early]}), FIRST_ALERT
    )
    assert baseline.scoring_start == early.at - timedelta(minutes=1)
    assert baseline.minutes < rca_adapter.rca_config.MIN_BASELINE_POINTS


def test_thirty_minutes_of_data_before_the_window_is_used_as_is():
    raw = with_earlier_points(raw_telemetry(), 30)
    baseline = rca_adapter.choose_baseline(raw, FIRST_ALERT)
    assert baseline.full and baseline.minutes == 30 and baseline.gap is None
    assert baseline.scoring_start == datetime(2026, 12, 4, 15, 55, tzinfo=UTC)


def test_part_of_the_pre_window_data_lengthens_the_short_baseline():
    raw = with_earlier_points(raw_telemetry(), 10)
    baseline = rca_adapter.choose_baseline(raw, FIRST_ALERT)
    assert (baseline.minutes, baseline.full) == (20, False)


def test_inputs_from_the_bundle():
    raw = raw_telemetry()
    baseline = rca_adapter.choose_baseline(raw, FIRST_ALERT)
    inputs = rca_adapter.to_rca_inputs(raw, baseline, pack_collect.edges_of(raw))
    assert inputs.window_start == baseline.scoring_start
    assert tuple(inputs.services) == SERVICES
    assert {s.signal for s in inputs.signals} == {
        "request_rate",
        "error_ratio_5xx",
        "latency_p95",
    }
    assert {e.source for e in inputs.error_events} == {"log", "trace"}
    # Only one trace precedes the scoring start: too few for a baseline.
    assert inputs.baseline_traces == []
    assert all(t.start >= baseline.scoring_start for t in inputs.incident_traces)
    assert [(c.service, c.kind, c.new_version) for c in inputs.changes] == [
        ("payment", "rollout", "1.5.0")
    ]
    assert "order" in inputs.adjacency and "postgres" in inputs.adjacency["order"]
    assert any(t.template == "payment returned HTTP <*>" for t in inputs.log_templates)


def test_enough_earlier_traces_are_passed_as_baseline():
    traces = raw_telemetry().traces
    start = traces[5].start + timedelta(microseconds=1)
    before, after = rca_adapter.split_traces(traces, start)
    assert len(before) >= rca_adapter.MIN_BASELINE_TRACES
    assert len(before) + len(after) == len(traces)


def test_template_of():
    assert (
        rca_adapter.template_of("order 88213 failed: HTTP 502 id 4bf92f3577b34da6")
        == "order <*> failed: HTTP <*> id <*>"
    )
    assert rca_adapter.template_of("p95 over 1.5.0") == "p95 over <*>"


def test_tooling_items_are_dropped():
    raw = raw_telemetry()
    event = K8sEvent(
        type="Warning",
        reason="Applied",
        kind="NetworkChaos",
        name="x",
        namespace="shop",
        count=1,
        first_at=FIRST_ALERT,
        last_at=FIRST_ALERT,
        message="chaos-mesh.org object",
        reporting_component=None,
    )
    dirty = raw.model_copy(update={"events": [*raw.events, event]})
    cleaned, dropped = rca_adapter.drop_tooling(dirty)
    assert dropped == 1 and cleaned.events == raw.events
    assert rca_adapter.drop_tooling(raw) == (raw, 0)


def test_coverage_and_gaps():
    raw, baseline, _, _ = built()
    coverage = pack_collect.coverage_of(raw)
    assert set(coverage) == set(SERVICES)
    assert coverage["payment"] == dict.fromkeys(
        ("metrics", "logs", "traces", "events"), "available"
    )
    assert coverage["postgres"]["metrics"] == "missing"
    assert coverage["postgres"]["traces"] == "partial"
    gaps = pack_collect.gaps_of(raw, baseline)
    assert gaps[0] == "short baseline: 10 min (target 30)"
    assert "no cpu or memory metrics" in gaps
    assert any("capped at 500" in g for g in gaps)
    assert raw_telemetry().window and "r-2026" not in " ".join(gaps)


def test_pack_from_the_bundle():
    raw, baseline, edges, rca = built()
    incident = IncidentInfo(
        incident_id="INC-0001",
        window_start=raw.window.start,
        window_end=raw.window.end,
        alerts=[
            AlertInfo(
                name="HighErrorRate",
                service="payment",
                severity="critical",
                first_fired_at=FIRST_ALERT,
            )
        ],
    )
    inputs = pack_collect.build_pack_inputs(raw, rca, baseline, incident, edges)
    pack = build_pack(inputs)
    types = {e["type"] for e in pack.pack["evidence"]}
    assert types == {
        "change",
        "k8s_event",
        "metric",
        "log_cluster",
        "trace",
        "version_split",
    }
    assert not pack.over_budget
    assert "r-20261204" not in pack.canonical_json
    assert build_pack(inputs).canonical_json == pack.canonical_json
