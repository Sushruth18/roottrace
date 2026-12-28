"""app/rca/anomaly.py: robust z, metric onsets, event onsets. No network."""

from __future__ import annotations

import math
import random
from datetime import UTC, datetime, timedelta

from app.rca.anomaly import detect_onset, event_onset, robust_z, service_onset
from app.rca.types import ErrorEvent, SignalInput
from app.telemetry.errors import TelemetryMissing
from app.telemetry.models import Point, Series

WS = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)  # window start
SVC = "payment"


def minute(m: int) -> datetime:
    """WS + m minutes (negative: baseline)."""
    return WS + timedelta(minutes=m)


def at(m: int, s: int = 0) -> datetime:
    return WS + timedelta(minutes=m, seconds=s)


def noisy_baseline(n: int = 30) -> list[Point]:
    # values 0.98..1.02: median 1.0, MAD 0.01
    return [
        Point(at=minute(-n + i), value=1.0 + 0.01 * ((i * 7) % 5 - 2)) for i in range(n)
    ]


def window(
    values: dict[int, float], length: int = 15, base: float = 1.0
) -> list[Point]:
    return [Point(at=minute(m), value=values.get(m, base)) for m in range(length)]


def sig(
    points: list[Point], signal: str = "latency_p95", service: str = SVC
) -> SignalInput:
    return SignalInput(
        service=service, signal=signal, series=Series(labels={}, points=points)
    )


def burst(
    start: datetime, n: int = 4, step_s: int = 10, source: str = "log"
) -> list[ErrorEvent]:
    return [
        ErrorEvent(service=SVC, at=start + timedelta(seconds=i * step_s), source=source)
        for i in range(n)
    ]


STEP = window({m: 2.0 for m in range(5, 15)})  # step at 10:05


# ------------------------------------------------------------------ metric onset


def test_clean_series_has_no_onset():
    r = detect_onset(sig(noisy_baseline() + window({})), WS)
    assert r.status == "no_anomaly"
    assert r.onset_ts is None
    assert r.max_abs_z is not None and r.max_abs_z < 3


def test_step_change_onset_is_first_of_two_points():
    r = detect_onset(sig(noisy_baseline() + STEP), WS)
    assert r.status == "ok"
    assert r.onset_ts == minute(5)
    assert r.onset_source == "metric"
    assert r.direction == "up"


def test_single_spike_gives_no_onset():
    r = detect_onset(sig(noisy_baseline() + window({5: 5.0})), WS)
    assert r.status == "no_anomaly"
    assert r.onset_ts is None
    assert r.max_abs_z > 3


def test_flat_baseline_mad_zero_uses_eps():
    flat = [Point(at=minute(-30 + i), value=1.0) for i in range(30)]
    zs = robust_z(window({}), flat, eps=0.02)
    assert all(z == 0.0 for _, z in zs)
    r = detect_onset(sig(flat + window({m: 1.5 for m in range(5, 15)})), WS)
    assert r.status == "ok" and r.onset_ts == minute(5)
    assert math.isfinite(r.max_abs_z) and math.isclose(r.max_abs_z, 0.5 / 0.02)


def test_none_and_nan_gaps_are_dropped_not_zero():
    base = [(p.at, p.value) for p in noisy_baseline()]
    with_gaps = base + [(minute(-35), None), (minute(-31), float("nan"))]
    assert robust_z([(minute(1), 2.0)], with_gaps, 0.02) == robust_z(
        [(minute(1), 2.0)], base, 0.02
    )
    # gap at 10:06: 10:05 and 10:07 are not adjacent, so the run starts at 10:07
    pts = window({5: 2.0, 6: float("nan"), 7: 2.0, 8: 2.0})
    r = detect_onset(sig(noisy_baseline() + pts), WS)
    assert r.onset_ts == minute(7)


def test_missing_minute_breaks_the_run():
    pts = [p for p in window({5: 2.0, 7: 2.0, 8: 2.0}) if p.at != minute(6)]
    assert detect_onset(sig(noisy_baseline() + pts), WS).onset_ts == minute(7)


def test_fewer_than_ten_baseline_points_is_insufficient():
    r = detect_onset(sig(noisy_baseline(9) + STEP), WS)
    assert r.status == "insufficient_baseline"
    assert r.onset_ts is None


def test_telemetry_missing_gives_status_missing():
    s = SignalInput(
        service=SVC,
        signal="cpu",
        series=TelemetryMissing(source="prometheus", key="cpu", reason="not recorded"),
    )
    r = detect_onset(s, WS)
    assert r.status == "missing" and r.onset_ts is None


def test_series_starting_in_window():
    r = detect_onset(sig([p for p in STEP if p.at >= minute(3)]), WS)
    assert r.status == "series_starts_in_window"


def test_shuffled_points_give_identical_output():
    pts = noisy_baseline() + STEP
    shuffled = pts[:]
    random.Random(7).shuffle(shuffled)
    assert detect_onset(sig(shuffled), WS) == detect_onset(sig(pts), WS)


# ------------------------------------------------------------------ event onsets


def test_lone_stray_error_is_skipped_and_next_candidate_tried():
    stray = ErrorEvent(service=SVC, at=at(1), source="log")
    events = [stray, *burst(at(4, 10))]
    assert event_onset(events, SVC).at == at(4, 10)
    assert event_onset([stray], SVC) is None


def test_other_services_events_are_not_counted():
    other = [
        ErrorEvent(service="gateway", at=at(4, 15 + i), source="log") for i in range(5)
    ]
    assert (
        event_onset([ErrorEvent(service=SVC, at=at(4), source="log"), *other], SVC)
        is None
    )


# ------------------------------------------------------------------ service onset


def test_metric_onset_refined_to_event_25s_before_grid_minute():
    events = burst(at(4, 35), source="trace")
    r = service_onset(SVC, [sig(noisy_baseline() + STEP)], events, WS)
    assert r.metric_onset_ts == minute(5)
    assert r.onset_ts == at(4, 35)
    assert r.onset_source == "trace"
    assert r.strength_a == 1.0
    assert not r.missing_data


def test_event_outside_refine_window_is_ignored():
    for start in (at(2, 50), at(6, 10)):  # 130 s before, 70 s after 10:05
        r = service_onset(SVC, [sig(noisy_baseline() + STEP)], burst(start), WS)
        assert r.onset_ts == minute(5)
        assert r.onset_source == "metric"


def test_no_anomaly_metrics_ignore_event_burst():
    r = service_onset(SVC, [sig(noisy_baseline() + window({}))], burst(at(4)), WS)
    assert r.onset_ts is None and r.onset_source is None


def test_new_series_uses_events_alone():
    new = sig([p for p in STEP if p.at >= minute(3)], signal="error_ratio_5xx")
    stray = ErrorEvent(service=SVC, at=at(2), source="log")
    r = service_onset(SVC, [new], [stray, *burst(at(4, 10))], WS)
    assert r.onset_ts == at(4, 10) and r.onset_source == "log"
    assert r.metric_onset_ts is None
    assert r.strength_a == 0.0
    assert service_onset(SVC, [new], [stray], WS).onset_ts is None


def test_missing_metric_uses_events_and_flags_missing_data():
    s = SignalInput(
        service=SVC,
        signal="cpu",
        series=TelemetryMissing(source="prometheus", key="cpu", reason="unreachable"),
    )
    r = service_onset(SVC, [s], burst(at(4, 10)), WS)
    assert r.onset_ts == at(4, 10)
    assert r.missing_data


def test_shuffled_events_give_identical_output():
    events = [
        ErrorEvent(service=SVC, at=at(3), source="log"),
        *burst(at(4, 35), source="trace"),
        *burst(at(4, 40), source="log"),
    ]
    signals = [sig(noisy_baseline() + STEP), sig(noisy_baseline() + window({}), "cpu")]
    ref = service_onset(SVC, signals, events, WS)
    for seed in range(5):
        ev, sg = events[:], signals[:]
        random.Random(seed).shuffle(ev)
        random.Random(seed).shuffle(sg)
        assert service_onset(SVC, sg, ev, WS) == ref


# ------------------------------------------------------------------ error onset

# Latency steps at 10:01, errors at 10:05.
EARLY_LATENCY = sig(noisy_baseline() + window({m: 2.0 for m in range(1, 15)}))
LATE_ERRORS = sig(noisy_baseline() + STEP, signal="error_ratio_5xx")


def test_error_onset_is_the_error_signal_s_own_not_the_earlier_latency_one():
    r = service_onset(SVC, [EARLY_LATENCY, LATE_ERRORS], burst(at(4, 35)), WS)
    assert r.onset_ts == minute(1)  # the service's onset stays the earliest of all
    assert r.error_onset_ts == at(4, 35)  # refined like any metric onset


def test_error_onset_without_an_event_is_the_grid_minute():
    r = service_onset(SVC, [EARLY_LATENCY, LATE_ERRORS], [], WS)
    assert r.error_onset_ts == minute(5)


def test_quiet_error_signal_has_no_error_onset():
    quiet = sig(noisy_baseline() + window({}), signal="error_ratio_5xx")
    r = service_onset(SVC, [EARLY_LATENCY, quiet], burst(at(4)), WS)
    assert r.onset_ts == minute(1)
    assert r.error_onset_ts is None


def test_error_signal_without_a_baseline_uses_events_alone():
    new = sig([p for p in STEP if p.at >= minute(3)], signal="error_ratio_5xx")
    r = service_onset(SVC, [EARLY_LATENCY, new], burst(at(4, 10)), WS)
    assert r.error_onset_ts == at(4, 10)
