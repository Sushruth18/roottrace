"""Freeze everything an investigation would read into one bundle, right after an incident.

    uv run python -m app.telemetry.capture --run-id <opaque id> --out <path> [--end now]

It finds the first alert of the current incident in Prometheus' ALERTS history, takes
`window_for_incident(first alert, end)`, runs `collect_raw` through a recording source
and writes the bundle. `--out` is relative to the repo root. It is always live,
whatever RT_TELEMETRY_SOURCE says, and knows nothing about why the alert fired.

The bundle is only kept if the leak scan finds nothing and replaying it gives the same
RawTelemetry. Capture soon: Jaeger keeps about an hour, Kubernetes events too, and the
window starts WINDOW_LOOKBACK (45 minutes) before the first alert.

Exit 0 written, 1 not written (error), 2 not written (the leak scan found something).
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.config import REPO_ROOT, get_settings
from app.telemetry import leakscan
from app.telemetry.bundle import RUN_ID_RE, BundleTelemetrySource, BundleWindow
from app.telemetry.collect import (
    COLLECTOR_VERSION,
    WINDOW_LOOKBACK,
    RawTelemetry,
    collect_raw,
    window_for_incident,
)
from app.telemetry.errors import TelemetryMissing
from app.telemetry.models import utc
from app.telemetry.source import (
    RECORDER_VERSION,
    LiveTelemetrySource,
    RecordingTelemetrySource,
    TelemetrySource,
)

FIRING_Q = 'ALERTS{alertstate="firing"}'
ALERT_LOOKBACK = timedelta(minutes=60)
ALERT_STEP_S = 15
# Alerts closer together than this belong to one incident (as alert grouping does).
QUIET = timedelta(minutes=5)


class CaptureError(Exception):
    """No bundle was written; the message says why."""


class LeakFound(CaptureError):
    def __init__(self, findings: list[leakscan.Finding]) -> None:
        self.findings = findings
        lines = "\n".join(leakscan.report(findings))
        super().__init__(f"LEAK SCAN FAILED: {len(findings)} finding(s)\n{lines}")


@dataclass(frozen=True)
class Captured:
    path: Path
    run_id: str
    window: BundleWindow
    first_alert_at: datetime | None
    raw: RawTelemetry
    size: int
    planted_secret_lines: int


def _labels(labels: dict[str, str]) -> frozenset[tuple[str, str]]:
    return frozenset(
        (k, v) for k, v in labels.items() if k not in ("__name__", "alertstate")
    )


def first_alert_at(src: TelemetrySource, end: datetime) -> datetime | None:
    """When the first alert of the incident that is firing (or just stopped) at `end`
    went pending: the `starts_at` RootTrace's own intake gives it. None if nothing
    fired in the 5 minutes before `end`."""
    firing = src.prom_query_range(FIRING_Q, end - ALERT_LOOKBACK, end, ALERT_STEP_S)
    if isinstance(firing, TelemetryMissing):
        raise CaptureError(f"cannot read ALERTS: {firing.reason}")
    gap = timedelta(seconds=2 * ALERT_STEP_S)
    spans: list[tuple[datetime, datetime, frozenset]] = []
    for series in firing:
        key, times = _labels(series.labels), [p.at for p in series.points]
        if not times:
            continue
        start = previous = times[0]
        for at in times[1:]:
            if at - previous > gap:
                spans.append((start, previous, key))
                start = at
            previous = at
        spans.append((start, previous, key))
    if not spans or max(stop for _, stop, _ in spans) < end - QUIET:
        return None
    # Walk back from the latest alert while the one before it is close enough.
    begin = max(spans, key=lambda s: s[1])[0]
    while earlier := [a for a, b, _ in spans if a < begin and b >= begin - QUIET]:
        begin = min(earlier)
    keys = {key for _, stop, key in spans if stop >= begin}
    state = src.prom_query_range("ALERTS_FOR_STATE", begin, end, ALERT_STEP_S)
    if isinstance(state, TelemetryMissing):
        return begin
    active_at = [
        point.value  # the value is activeAt, in unix seconds
        for series in state
        if _labels(series.labels) in keys
        for point in series.points
        if point.at >= begin
    ]
    return datetime.fromtimestamp(min(active_at), UTC) if active_at else begin


def _differences(a: RawTelemetry, b: RawTelemetry) -> list[str]:
    return [f for f in RawTelemetry.model_fields if getattr(a, f) != getattr(b, f)]


def capture(
    run_id: str,
    out: Path,
    *,
    source: TelemetrySource,
    end: datetime | None = None,
) -> Captured:
    """Write the bundle of the incident ending at `end` (default: now) to `out`."""
    if not RUN_ID_RE.fullmatch(run_id):
        raise CaptureError("run_id must match [A-Za-z0-9][A-Za-z0-9._-]*")
    out = Path(out)
    if "ground_truth" in out.resolve().parts:
        raise CaptureError("a bundle is never written among the run records")
    if out.exists():
        raise CaptureError(f"{out.name} exists already: a bundle is never rewritten")
    end = utc(end) if end else source.now()
    first = first_alert_at(source, end)  # on `source`: not part of the recording
    window = window_for_incident(first or end, end)

    recording = RecordingTelemetrySource(source)
    raw = collect_raw(recording, window)

    unchecked = out.with_name(out.name + ".unchecked")
    try:
        recording.write_bundle(
            unchecked,
            run_id,
            window.start,
            window.end,
            recorder_version=f"{RECORDER_VERSION}+collect.{COLLECTOR_VERSION}",
        )
        data = leakscan.load(unchecked)
        if findings := leakscan.scan_data(data, run_id):
            raise LeakFound(findings)
        replay = BundleTelemetrySource.from_file(unchecked)
        replayed = collect_raw(replay, replay.window())
        if replayed != raw:
            raise CaptureError(
                f"replay differs from the recording in {_differences(raw, replayed)}"
            )
        unchecked.replace(out)
    finally:
        unchecked.unlink(missing_ok=True)
    return Captured(
        path=out,
        run_id=run_id,
        window=window,
        first_alert_at=first,
        raw=raw,
        size=out.stat().st_size,
        planted_secret_lines=leakscan.planted_secret_lines(data),
    )


# ------------------------------------------------------------------ summary


def _t(value: datetime) -> str:
    return utc(value).strftime("%Y-%m-%dT%H:%M:%SZ")


def _per_service(counts: dict[str, int]) -> str:
    return ", ".join(f"{k}={v}" for k, v in counts.items() if v) or "none"


def summary(result: Captured) -> list[str]:
    raw, w = result.raw, result.window
    try:
        shown = result.path.resolve().relative_to(REPO_ROOT)
    except ValueError:
        shown = result.path
    series = [s for by in raw.metrics.values() for found in by.values() for s in found]
    alerts = sorted(
        f"{a.name}/{a.labels.get('service_name', '-')} {a.state}" for a in raw.alerts
    )
    minutes = int((w.end - w.start).total_seconds() // 60)
    first = (
        _t(result.first_alert_at)
        if result.first_alert_at
        else "none (nothing fired: the window is the last "
        f"{int(WINDOW_LOOKBACK.total_seconds() // 60)} minutes)"
    )
    out = [
        f"bundle: {shown} ({result.size} bytes)",
        f"run_id: {result.run_id}",
        f"window: {_t(w.start)} .. {_t(w.end)} ({minutes} min)",
        f"first alert: {first}",
        "health: " + ", ".join(f"{k}={v}" for k, v in sorted(raw.health.items())),
        f"alerts now: {len(raw.alerts)} ({'; '.join(alerts) or 'none'})",
        (
            f"prometheus: {len(series)} metric series, "
            f"{sum(len(s.points) for s in series)} points; "
            f"ALERTS series: {len(raw.alert_series)}; "
            f"ALERTS_FOR_STATE series: {len(raw.alert_for_state)}"
        ),
        "version split: " + (", ".join(raw.version_split) or "none"),
        "loki ERROR/CRITICAL lines: "
        + _per_service({s: len(v) for s, v in raw.error_logs.items()}),
        "loki error counts: "
        + _per_service(
            {s: int(sum(p.value for p in v)) for s, v in raw.error_counts.items()}
        ),
        f"jaeger: {len(raw.jaeger_services)} services, {len(raw.traces)} traces "
        f"({len(raw.slow_trace_ids)} slowest); error traces: "
        + _per_service({s: len(v) for s, v in raw.error_trace_ids.items()}),
        f"topology: {raw.topology.source} ({len(raw.topology.edges)} edges)",
        (
            f"kubernetes: {len(raw.pods)} pods, {len(raw.events)} events "
            f"({raw.events_dropped} dropped), {len(raw.deployments)} deployments, "
            f"{len(raw.replicasets)} replicasets, {len(raw.configmaps)} configmaps"
        ),
        f"changes: {len(raw.changes)}",
    ]
    out += [
        f"  {_t(c.at)} {c.service} {c.kind} revision={c.revision} commit={c.commit}"
        for c in raw.changes
    ]
    out.append("unavailable: " + ", ".join(sorted(raw.unavailable)))
    out.append(f"gaps: {len(raw.gaps)}")
    out += [f"  WARNING {g.field}: {g.source}: {g.reason}" for g in raw.gaps]
    out += [
        f"log lines with planted fake secrets: {result.planted_secret_lines}",
        "leak scan: clean",
        "replay check: collect_raw on the bundle is identical",
        f"raw digest: {raw.digest()}",
    ]
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--end", default="now", help='"now" or an ISO time with zone')
    args = parser.parse_args(argv)
    end = None
    if args.end != "now":
        try:
            end = utc(datetime.fromisoformat(args.end))
        except ValueError:
            parser.error("--end must be 'now' or an ISO time with a time zone")
    out = args.out if args.out.is_absolute() else REPO_ROOT / args.out
    source = LiveTelemetrySource.from_settings(get_settings())
    try:
        result = capture(args.run_id, out, source=source, end=end)
    except LeakFound as exc:
        print(f"capture: {exc}", file=sys.stderr)
        return 2
    except (CaptureError, OSError, ValueError) as exc:
        print(f"capture: {exc}", file=sys.stderr)
        return 1
    finally:
        source.close()
    print(*summary(result), sep="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
