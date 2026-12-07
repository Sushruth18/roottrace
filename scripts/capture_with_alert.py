"""Capture a run whose alert a person filed (POST /api/alerts), which Prometheus never sees.

    uv run --project backend python scripts/capture_with_alert.py --run-id R --out PATH \\
        --alert '{"name": ..., "service": ..., "severity": ..., "description": ..., "starts_at": ...}'

It is app.telemetry.capture (same collection, leak scan, replay check and output) with two
differences: the given alerts are added to the bundle's alerts, and the window is anchored on
the earliest of them instead of on Prometheus' ALERTS history. A run whose alerts are all
Prometheus' own does not come through here (chaos/inject.py).

An added alert has the fields of a Prometheus alert and no others (the bundle model refuses
extra keys); where it came from is the label `source: manual`. state "firing", active_at its
starts_at, the description as annotation, so that replaying the bundle opens the incident from
it (app/ingest/alert_poller.py).

Exit 0 written, 1 not written (error), 2 not written (the leak scan found something).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import get_settings
from app.telemetry import capture as capture_module
from app.telemetry.errors import TelemetryMissing
from app.telemetry.models import Alert, utc
from app.telemetry.source import LiveTelemetrySource, TelemetrySource

FIELDS = {"name", "service", "severity", "description", "starts_at"}


def to_alert(given: dict) -> Alert:
    """The API's request body plus starts_at, as a bundle alert."""
    if set(given) != FIELDS:
        raise ValueError(f"an alert needs exactly {sorted(FIELDS)}")
    return Alert(
        name=given["name"],
        labels={
            "alertname": given["name"],
            "service_name": given["service"],
            "severity": given["severity"],
            "source": "manual",
        },
        annotations={"description": given["description"]},
        state="firing",
        active_at=utc(datetime.fromisoformat(given["starts_at"])),
        value=None,
    )


class WithAlerts:
    """`inner`, whose alert list also holds `added`."""

    def __init__(self, inner: TelemetrySource, added: list[Alert]) -> None:
        self.inner, self.added = inner, added

    def __getattr__(self, name: str):
        return getattr(self.inner, name)

    def prom_alerts(self):
        answer = self.inner.prom_alerts()
        if isinstance(answer, TelemetryMissing):  # never a bundle without them
            raise capture_module.CaptureError(f"cannot read alerts: {answer.reason}")
        return [*answer, *self.added]


def capture_with_alerts(
    run_id: str,
    out: Path,
    *,
    source: TelemetrySource,
    alerts: list[Alert],
    end: datetime | None = None,
) -> tuple[capture_module.Captured, list[str]]:
    """The bundle, and warnings about Prometheus alerts next to the added ones."""
    anchor = min(a.active_at for a in alerts)
    original = capture_module.first_alert_at
    from_prometheus: list[datetime] = []

    def anchored(_source: TelemetrySource, until: datetime) -> datetime:
        if found := original(source, until):
            from_prometheus.append(found)
        return anchor

    capture_module.first_alert_at = anchored
    try:
        result = capture_module.capture(
            run_id, out, source=WithAlerts(source, alerts), end=end
        )
    finally:
        capture_module.first_alert_at = original
    others = [a for a in result.raw.alerts if a.labels.get("source") != "manual"]
    warnings = []
    if others or from_prometheus:
        names = sorted(f"{a.name}/{a.labels.get('service_name', '-')}" for a in others)
        warnings.append(
            "  WARNING alerts: prometheus: alerts of its own around this run, next to the "
            f"one filed by hand ({'; '.join(names) or 'resolved by now'})"
        )
    return result, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--alert", required=True, action="append", help="JSON object; may be repeated"
    )
    args = parser.parse_args(argv)
    out = args.out if args.out.is_absolute() else ROOT / args.out
    try:
        alerts = [to_alert(json.loads(text)) for text in args.alert]
    except (ValueError, TypeError) as exc:
        print(f"capture: bad --alert: {exc}", file=sys.stderr)
        return 1
    source = LiveTelemetrySource.from_settings(get_settings())
    try:
        result, warnings = capture_with_alerts(
            args.run_id, out, source=source, alerts=alerts
        )
    except capture_module.LeakFound as exc:
        print(f"capture: {exc}", file=sys.stderr)
        return 2
    except (capture_module.CaptureError, OSError, ValueError) as exc:
        print(f"capture: {exc}", file=sys.stderr)
        return 1
    finally:
        source.close()
    print(*capture_module.summary(result), *warnings, sep="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
