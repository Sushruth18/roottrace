"""devrun's alert list (app/ai/bundle_alerts.py) is the evaluation's, on every
practice recording. Two files, because backend code never imports from eval/."""

import pytest
from alerts import derive_alerts
from app.ai import bundle_alerts, devrun
from app.telemetry.bundle import BundleTelemetrySource
from app.telemetry.collect import collect_raw


@pytest.mark.parametrize("run_id", devrun.DEV_RUNS)
def test_same_alerts(run_id):
    source = BundleTelemetrySource.from_file(devrun.BUNDLE_DIR / f"{run_id}.json.gz")
    raw = collect_raw(source, source.window())
    ours = bundle_alerts.alerts_of(source, raw)
    assert ours and ours == list(derive_alerts(source, raw).alerts)
