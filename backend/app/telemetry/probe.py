"""Telemetry probe: per-source health and a short summary of the last N minutes.

    cd backend
    uv run python -m app.telemetry.probe --minutes 10
    uv run python -m app.telemetry.probe --minutes 10 --record .local/bundles/probe-1.json.gz
    uv run python -m app.telemetry.probe --minutes 10 --source bundle:probe-1

Everything goes through the TelemetrySource seam, and the window comes from the
source's now(), so a replay of a recorded bundle prints the same report (only the
mode line differs). Relative --record paths and RT_BUNDLE_DIR are taken from the
repo root. Output order is deterministic. Read-only.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

from app.config import REPO_ROOT, get_settings
from app.telemetry.bundle import RUN_ID_RE, get_telemetry_source
from app.telemetry.errors import SOURCES, TelemetryMissing
from app.telemetry.jaeger import error_origin, span_path
from app.telemetry.models import SERVICES, Series, Trace
from app.telemetry.source import RecordingTelemetrySource, TelemetrySource

HTTP_SERVICES = [s for s in SERVICES if s != "postgres"]
COUNT = "http_server_request_duration_seconds_count"
ERROR_RATIO_Q = (
    f'(sum by (service_name) (rate({COUNT}{{http_response_status_code=~"5.."}}[1m])) '
    f"or sum by (service_name) (rate({COUNT}[1m])) * 0) "
    f"/ sum by (service_name) (rate({COUNT}[1m]))"
)
P95_Q = (
    "histogram_quantile(0.95, sum by (service_name, le) "
    "(rate(http_server_request_duration_seconds_bucket[1m]))) * 1000"
)
# Spans reach Jaeger in batches a few seconds late: leave the newest seconds out.
TRACE_SETTLE = timedelta(seconds=15)


def _t(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if value else "-"


def _missing(result: object) -> str | None:
    return (
        f"MISSING ({result.reason})" if isinstance(result, TelemetryMissing) else None
    )


def _last_by_service(series: list[Series]) -> dict[str, float]:
    return {
        s.labels.get("service_name", ""): s.last.value
        for s in series
        if s.last is not None
    }


def _trace_line(trace: Trace) -> list[str]:
    root = trace.root
    origin = error_origin(trace)
    path = span_path(trace, "error" if origin else "slow")
    services = " > ".join(f"{s.service}({s.self_ms:.1f} ms self)" for s in path)
    code = root.http_status if root.http_status is not None else root.status
    lines = [
        (
            f"  {trace.trace_id}  {_t(trace.start)}  {root.service} {root.name!r} "
            f"{root.duration_ms:.1f} ms  status={code}  spans={len(trace.spans)}"
        )
    ]
    if origin is None:
        lines.append(f"    slowest path: {services}; no error")
    else:
        callee = origin.attributes.get("server.address")
        exc = origin.events[0].exception_type if origin.events else None
        detail = ", ".join(
            x
            for x in (
                f"calls {callee}" if callee and origin.kind == "client" else None,
                f"error.type={origin.attributes['error.type']}"
                if "error.type" in origin.attributes
                else None,
                f"exception={exc}" if exc else None,
            )
            if x
        )
        lines.append(
            f"    path: {services}; error origin: {origin.service} {origin.kind} "
            f"{origin.name!r}" + (f" ({detail})" if detail else "")
        )
    return lines


def report(src: TelemetrySource, minutes: int) -> tuple[list[str], datetime, datetime]:
    end = src.now()
    start = end - timedelta(minutes=minutes)
    out = [f"window: {_t(start)} .. {_t(end)} ({minutes} min)", "", "== health"]
    health = src.health()
    out += [f"  {name:<11} {health.get(name, 'unreachable')}" for name in SOURCES]

    out += ["", "== 5xx ratio and p95 per service (last value in the window)"]
    ratio = src.prom_query_range(ERROR_RATIO_Q, start, end, 60)
    p95 = src.prom_query_range(P95_Q, start, end, 60)
    if _missing(ratio) or _missing(p95):
        out.append(f"  {_missing(ratio) or _missing(p95)}")
    else:
        r, p = _last_by_service(ratio), _last_by_service(p95)
        out.append(f"  {'service':<10} {'5xx ratio':>9} {'p95 ms':>8}")
        for svc in HTTP_SERVICES:
            rv = f"{r[svc]:.3f}" if svc in r else "-"
            pv = f"{p[svc]:.1f}" if svc in p else "-"
            out.append(f"  {svc:<10} {rv:>9} {pv:>8}")

    out += ["", "== active alerts"]
    alerts = src.prom_alerts()
    if _missing(alerts):
        out.append(f"  {_missing(alerts)}")
    elif not alerts:
        out.append("  none")
    else:
        for a in alerts:
            svc = a.labels.get("service_name", "-")
            out.append(f"  {a.name} service={svc} {a.state} since {_t(a.active_at)}")

    out += ["", f"== Loki ERROR lines per service (last {minutes} min)"]
    errors = src.loki_metric_range(
        'sum by (service_name) (count_over_time({k8s_namespace_name="shop"} '
        f'| level="ERROR" [{minutes}m]))',
        end,
        end,
        60,
    )
    if _missing(errors):
        out.append(f"  {_missing(errors)}")
    else:
        counts = _last_by_service(errors)
        out.append(
            "  "
            + "  ".join(f"{svc}={int(counts.get(svc, 0))}" for svc in HTTP_SERVICES)
        )

    out += ["", "== Jaeger services"]
    services = src.jaeger_services()
    out.append(f"  {_missing(services) or ', '.join(services) or 'none'}")

    out += ["", "== traces (up to 3; failed first) with error origin"]
    t_end = end - TRACE_SETTLE
    failed = src.jaeger_find_traces("gateway", start, t_end, 3, {"error": "true"})
    recent = src.jaeger_find_traces("gateway", t_end - timedelta(minutes=1), t_end, 3)
    if _missing(failed) or _missing(recent):
        out.append(f"  {_missing(failed) or _missing(recent)}")
    else:
        picked = list(reversed(failed))[:3]  # newest failures
        seen = {t.trace_id for t in picked}
        picked += [t for t in reversed(recent) if t.trace_id not in seen][
            : 3 - len(picked)
        ]
        if not picked:
            out.append("  none in the window")
        for trace in picked:
            out += _trace_line(trace)

    topo = src.topology(start, end)
    out += ["", f"== topology (source: {topo.source})", f"  {topo.note}"]
    out.append("  " + ", ".join(f"{e.caller}->{e.callee}" for e in topo.edges))

    out += ["", "== pods with restarts"]
    pods = src.k8s_pods()
    if _missing(pods):
        out.append(f"  {_missing(pods)}")
    else:
        restarted = [p for p in pods if p.restarts]
        out.append(f"  {len(pods)} pods, {len(restarted)} with restarts")
        for p in restarted:
            last = [
                f"{c.name}:{c.last_terminated_reason}/{c.last_exit_code}"
                for c in p.containers
                if c.last_terminated_reason
            ]
            out.append(
                f"  {p.name:<28} restarts={p.restarts} last termination: "
                f"{', '.join(last) or '-'}"
            )

    out += ["", "== replicasets (image, commit annotation)"]
    rss = src.k8s_replicasets()
    if _missing(rss):
        out.append(f"  {_missing(rss)}")
    else:
        for rs in rss:
            out.append(
                f"  {rs.name:<22} rev={rs.revision} replicas={rs.replicas} "
                f"{rs.image}  {rs.commit or '-'}"
            )

    out += ["", f"== Kubernetes events (last seen in the last {minutes} min)"]
    events = src.k8s_events(start)
    if _missing(events):
        out.append(f"  {_missing(events)}")
    else:
        warnings = sum(1 for e in events.events if e.type == "Warning")
        out.append(
            f"  {len(events.events)} events ({warnings} Warning); "
            f"dropped as experiment tooling: {events.dropped}"
        )
    return out, start, end


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--minutes", type=int, default=10)
    parser.add_argument(
        "--source", help="live | bundle:<run_id> (default RT_TELEMETRY_SOURCE)"
    )
    parser.add_argument(
        "--record", type=Path, help="write a bundle (gzip JSON) of this run"
    )
    args = parser.parse_args(argv)
    if not 1 <= args.minutes <= 180:
        parser.error("--minutes must be 1..180")

    settings = get_settings()
    if args.source:
        # get_telemetry_source() validates the value.
        settings = settings.model_copy(update={"telemetry_source": args.source})
    src = get_telemetry_source(settings)
    if args.record and src.mode != "live":
        parser.error("--record needs a live source")
    record_path = None
    if args.record:
        record_path = (
            args.record if args.record.is_absolute() else REPO_ROOT / args.record
        )
        run_id = record_path.name.removesuffix(".gz").removesuffix(".json")
        if not RUN_ID_RE.fullmatch(run_id):
            parser.error("--record file name must be <run_id>.json.gz")
        src = RecordingTelemetrySource(src)

    lines, start, end = report(src, args.minutes)
    mode = (
        f"mode: bundle ({settings.telemetry_source.removeprefix('bundle:')})"
        if src.mode == "bundle"
        else "mode: live"
    )
    print("RootTrace telemetry probe")
    print(mode)
    print("\n".join(lines))
    if record_path is not None:
        assert isinstance(src, RecordingTelemetrySource)
        src.write_bundle(record_path, run_id, start, end)
        size = record_path.stat().st_size
        print(f"recorded {record_path} ({size} bytes)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
