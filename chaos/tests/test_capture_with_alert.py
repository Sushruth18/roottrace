"""scripts/capture_with_alert.py against the backend's own capture and bundle code. Needs the
backend's environment: `make chaos-capture-test` (skipped by `make chaos-test`). No cluster,
no network: the "live" source is a bundle that answers only the alert queries."""

import gzip
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "scripts")]
for module in ("pydantic", "pydantic_settings", "httpx", "sqlalchemy"):
    pytest.importorskip(module, reason="needs the backend environment")

import batch
import capture_with_alert
from app.telemetry import capture
from app.telemetry.bundle import Bundle, BundleTelemetrySource, K8sSection
from app.telemetry.models import Alert, Series
from app.telemetry.source import call_key

END = datetime(2026, 12, 7, 10, 5, 40, tzinfo=UTC)
FILED = {
    "name": "Checkout feels slow for some customers",
    "service": "gateway",
    "severity": "warning",
    "description": "Support ticket: slow.",
    "starts_at": "2026-12-07T10:00:00.250000Z",
}
PROM = Alert(
    name="LatencyP95High",
    labels={
        "alertname": "LatencyP95High",
        "service_name": "order",
        "severity": "warning",
    },
    annotations={"summary": "order p95 latency 1.6s > 800ms for 2m"},
    state="firing",
    active_at=END - timedelta(minutes=3),
    value=1.6,
)


def source(alerts):
    """No Prometheus alert history, `alerts` firing now, everything else missing."""
    firing = call_key(
        "prom_query_range",
        promql=capture.FIRING_Q,
        start=END - capture.ALERT_LOOKBACK,
        end=END,
        step=capture.ALERT_STEP_S,
    )
    none: list[Series] = []
    return BundleTelemetrySource(
        Bundle(
            run_id="r-fake",
            alerts=alerts,
            prometheus={firing: none},
            k8s=K8sSection(namespace="shop"),
        )
    )


def raw_alerts(path):
    return json.loads(gzip.decompress(path.read_bytes()))["alerts"]


def test_the_filed_alert_is_in_the_bundle_and_anchors_the_window(tmp_path):
    out = tmp_path / "r.json.gz"
    result, warnings = capture_with_alert.capture_with_alerts(
        "r-20261207-001",
        out,
        source=source([]),
        alerts=[capture_with_alert.to_alert(FILED)],
        end=END,
    )
    assert warnings == []
    assert result.first_alert_at == datetime(2026, 12, 7, 10, 0, 0, 250000, tzinfo=UTC)
    # From 45 minutes before the alert, cut to the minute, to the exact second asked.
    assert result.window.start == datetime(2026, 12, 7, 9, 15, tzinfo=UTC)
    assert result.window.end == datetime(2026, 12, 7, 10, 5, 40, tzinfo=UTC)
    assert raw_alerts(out) == [
        {
            "name": FILED["name"],
            "labels": {
                "alertname": FILED["name"],
                "service_name": "gateway",
                "severity": "warning",
                "source": "manual",
            },
            "annotations": {"description": FILED["description"]},
            "state": "firing",
            "active_at": "2026-12-07T10:00:00.250000Z",
            "value": None,
        }
    ]
    replay = BundleTelemetrySource.from_file(out)
    assert [a.name for a in replay.prom_alerts()] == [FILED["name"]]
    assert capture.first_alert_at.__module__ == capture.__name__  # put back


def test_replay_opens_it_through_the_pollers_own_mapping(tmp_path):
    from app.ingest.alert_poller import to_alert_in

    alert_in = to_alert_in(capture_with_alert.to_alert(FILED), "warning")
    assert (alert_in.name, alert_in.service, alert_in.severity) == (
        FILED["name"],
        "gateway",
        "warning",
    )
    assert alert_in.description == FILED["description"]
    assert alert_in.starts_at == datetime(2026, 12, 7, 10, 0, 0, 250000, tzinfo=UTC)


def test_prometheus_alerts_are_written_byte_for_byte_as_before(tmp_path, monkeypatch):
    plain, added = tmp_path / "plain.json.gz", tmp_path / "added.json.gz"
    monkeypatch.setattr(capture, "first_alert_at", lambda s, e: PROM.active_at)
    capture.capture("r-20261207-002", plain, source=source([PROM]), end=END)
    _, warnings = capture_with_alert.capture_with_alerts(
        "r-20261207-002",
        added,
        source=source([PROM]),
        alerts=[capture_with_alert.to_alert(FILED)],
        end=END,
    )
    assert json.dumps(raw_alerts(added)[0]) == json.dumps(raw_alerts(plain)[0])
    assert set(raw_alerts(added)[1]) == set(
        raw_alerts(plain)[0]
    )  # same fields, no more
    assert "source" not in raw_alerts(plain)[0]["labels"]
    (warning,) = warnings
    assert batch.CAPTURE_WARNING_RE.match(warning) and "LatencyP95High/order" in warning


def test_batch_reads_the_summary_as_a_run_with_an_alert(tmp_path):
    result, _ = capture_with_alert.capture_with_alerts(
        "r-20261207-003",
        tmp_path / "r.json.gz",
        source=source([]),
        alerts=[capture_with_alert.to_alert(FILED)],
        end=END,
    )
    outcome = batch.parse_output(
        batch.Outcome(0, capture.summary(result), 0, 0, tmp_path)
    )
    assert outcome.first_alert == "yes"
    assert outcome.replay_ok and outcome.capture_leak_clean


def test_no_bundle_when_the_alerts_cannot_be_read(tmp_path):
    out = tmp_path / "r.json.gz"
    with pytest.raises(capture.CaptureError, match="cannot read alerts"):
        capture_with_alert.capture_with_alerts(
            "r-20261207-004",
            out,
            source=source(None),
            alerts=[capture_with_alert.to_alert(FILED)],
            end=END,
        )
    assert not out.exists() and list(tmp_path.iterdir()) == []


def test_bad_alert_argument(capsys):
    assert (
        capture_with_alert.main(["--run-id", "r", "--out", "x", "--alert", "{}"]) == 1
    )
    assert "bad --alert" in capsys.readouterr().err
