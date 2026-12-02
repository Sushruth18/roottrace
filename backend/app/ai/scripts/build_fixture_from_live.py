"""FIXTURE BUILDER (dev tool). Not RootTrace's collectors and not its scorer.

Reads Prometheus, Loki, Jaeger and Kubernetes (namespace shop) for one time window,
read-only, fills the evidence pack builder's input models (app/ai/pack_inputs.py),
builds the pack and saves both as fixtures. The product's collectors are SK's
(app/telemetry/, Dec 3-4) and the scorer is TG's rca/ (Dec 3); the baselines,
median/MAD z-scores, onsets and the candidate order computed here are a fixture
approximation, and the pack says so in its `notes`.

The window comes from the command line. This script reads nothing from eval/ or
.local/. Every string taken from telemetry passes through app/ai/redaction.py before
it is stored, so the saved inputs hold no raw secrets either. Nothing missing is
invented: a store that has nothing for the window is marked "missing" in coverage
and listed in the report.

Run from backend/ (needs the kind cluster, the host ports and kubectl):
    uv run python -m app.ai.scripts.build_fixture_from_live \\
        --start 2026-12-02T14:36:11Z --end 2026-12-02T14:46:45Z --tag 2026-12-02
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import subprocess
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.ai.canaries import scan_for_canaries
from app.ai.evidence_pack import build_pack, canonical_json
from app.ai.pack_inputs import (
    AlertInfo,
    CandidateScore,
    ChangeCandidate,
    Edge,
    IncidentInfo,
    K8sEventCandidate,
    LogExample,
    LogTemplateCandidate,
    MetricCandidate,
    MetricPoint,
    MetricStats,
    PackInputs,
    ServiceCoverage,
    SpanStep,
    TraceCandidate,
    VersionSplitCandidate,
    VersionStats,
)
from app.ai.redaction import TAG_RE, redact

PROMETHEUS = "http://localhost:9090"
LOKI = "http://localhost:3100"
JAEGER = "http://localhost:16686"
KUBE_CONTEXT = "kind-roottrace"
NAMESPACE = "shop"
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

HTTP_SERVICES = ("gateway", "auth", "catalog", "order", "payment", "inventory")
ALL_SERVICES = (*HTTP_SERVICES, "postgres")
INCIDENT_ID = "INC-0001"

# Fixture approximation of the scorer's anomaly test.
Z_THRESHOLD = 3.0
ONSET_POINTS = 2
MAD_TO_SIGMA = 1.4826
SCALE_FLOOR = {"ratio": 0.005, "ms": 5.0}  # flat baselines would give infinite z
LOG_LIMIT = 5000
STARTUP_LOOKBACK = timedelta(minutes=10)
# ShopLite's one-off start-up lines (apps/shoplite/shoplite/startup_notices.py).
STARTUP_PATTERN = (
    "connecting to order database|forwarding upstream requests|"
    "payment processor client initialised"
)
ERROR_TRACES = 5
SLOW_TRACES = 3
OTLP_STATUS_ERROR = 2
SPAN_KIND_CLIENT = 3

NOTES = [
    (
        "Built by a fixture tool, not RootTrace's collectors. Metric baselines (minutes "
        "before the first rollout in the window), median/MAD z-scores and onsets "
        "(|z| > 3 for 2 points) are a fixture approximation; real scoring is rca/ (Dec 3)."
    ),
    (
        "Log templates group lines by masking digits, hex and UUIDs; real clustering "
        "(Drain3) comes later."
    ),
]
CANDIDATES_LABEL = "heuristic prior (placeholder)"
CANDIDATES_NOTE = (
    "Placeholder ranking, not the scorer: earliest 5xx onset first, then largest 5xx "
    "increase. Scores only encode that order. Cite evidence IDs only."
)

ERROR_RATIO_Q = (
    '(sum by (service_name) (rate(http_server_request_duration_seconds_count{{service_name=~"{svc}", '
    'http_response_status_code=~"5.."}}[1m])) or sum by (service_name) '
    '(rate(http_server_request_duration_seconds_count{{service_name=~"{svc}"}}[1m])) * 0) '
    "/ sum by (service_name) "
    '(rate(http_server_request_duration_seconds_count{{service_name=~"{svc}"}}[1m]))'
)
P95_Q = (
    "histogram_quantile(0.95, sum by (service_name, le) "
    '(rate(http_server_request_duration_seconds_bucket{{service_name=~"{svc}"}}[1m]))) * 1000'
)
VERSION_REQ_Q = (
    "sum by (service_version) (increase(http_server_request_duration_seconds_count"
    '{{service_name="{svc}"}}[{secs}s]))'
)
VERSION_5XX_Q = (
    "sum by (service_version) (increase(http_server_request_duration_seconds_count"
    '{{service_name="{svc}", http_response_status_code=~"5.."}}[{secs}s]))'
)
VERSION_P95_Q = (
    "histogram_quantile(0.95, sum by (service_version, le) (increase("
    'http_server_request_duration_seconds_bucket{{service_name="{svc}"}}[{secs}s]))) * 1000'
)


# ------------------------------------------------------------------ plumbing


@dataclass
class Report:
    missing: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _get(base: str, path: str, params: dict[str, Any] | None = None) -> Any:
    """Read-only GET to a local store."""
    url = base + path + ("?" + urllib.parse.urlencode(params) if params else "")
    with urllib.request.urlopen(url, timeout=90) as resp:
        return json.load(resp)


def _kubectl_json(*args: str) -> dict[str, Any]:
    """Read-only kubectl (get only)."""
    cmd = [
        "kubectl",
        "--context",
        KUBE_CONTEXT,
        "-n",
        NAMESPACE,
        "get",
        *args,
        "-o",
        "json",
    ]
    out = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=60)
    return json.loads(out.stdout)


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


def _rfc3339(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _from_unix(value: float) -> datetime:
    return datetime.fromtimestamp(float(value), UTC)


def _red(text: str) -> str:
    return redact(text).text


_UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b")
_HEX_RE = re.compile(r"\b(?=[0-9a-fA-F]*\d)[0-9a-fA-F]{8,}\b")
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def template_of(message: str) -> str:
    """Redact first, then mask UUIDs, hex and numbers outside redaction tags."""
    text = _red(message)
    parts, tags = TAG_RE.split(text), TAG_RE.findall(text)
    out = []
    for i, part in enumerate(parts):
        part = _UUID_RE.sub("<*>", part)
        part = _HEX_RE.sub("<*>", part)
        out.append(_NUM_RE.sub("<*>", part))
        if i < len(tags):
            out.append(tags[i])
    return "".join(out)


def _prom_range(
    query: str, start: datetime, end: datetime, step: int = 60
) -> dict[tuple, list[tuple[datetime, float]]]:
    data = _get(
        PROMETHEUS,
        "/api/v1/query_range",
        {
            "query": query,
            "start": start.timestamp(),
            "end": end.timestamp(),
            "step": step,
        },
    )
    series: dict[tuple, list[tuple[datetime, float]]] = {}
    for s in data["data"]["result"]:
        key = tuple(sorted(s["metric"].items()))
        pts = [
            (_from_unix(t), float(v)) for t, v in s["values"] if math.isfinite(float(v))
        ]
        series[key] = pts
    return series


def _prom_instant(query: str, at: datetime) -> list[dict[str, Any]]:
    data = _get(PROMETHEUS, "/api/v1/query", {"query": query, "time": at.timestamp()})
    return data["data"]["result"]


# ------------------------------------------------------------------ sections


def collect_alerts(start: datetime, end: datetime) -> list[AlertInfo]:
    series = _prom_range('ALERTS{alertstate="firing"}', start, end, step=15)
    alerts = []
    for key, pts in series.items():
        labels = dict(key)
        service = labels.get("service_name") or labels.get("service")
        if service not in ALL_SERVICES or not pts:
            continue
        alerts.append(
            AlertInfo(
                name=labels.get("alertname", "unknown"),
                service=service,
                severity=labels.get("severity", "unknown"),
                first_fired_at=min(t for t, _ in pts),
            )
        )
    return alerts


@dataclass
class _RS:
    name: str
    app: str
    revision: int
    image: str
    commit: str | None
    created: datetime


def _replica_sets() -> list[_RS]:
    out = []
    for item in _kubectl_json("replicasets")["items"]:
        meta = item["metadata"]
        tmpl = item["spec"]["template"]
        out.append(
            _RS(
                name=meta["name"],
                app=meta.get("labels", {}).get("app", ""),
                revision=int(
                    meta.get("annotations", {}).get(
                        "deployment.kubernetes.io/revision", 0
                    )
                ),
                image=tmpl["spec"]["containers"][0]["image"],
                commit=(tmpl["metadata"].get("annotations") or {}).get(
                    "roottrace.io/commit"
                )
                or meta.get("annotations", {}).get("roottrace.io/commit"),
                created=_parse_ts(meta["creationTimestamp"]),
            )
        )
    return out


def _first_new_pod_line(
    rs_name: str, after: datetime, end: datetime
) -> datetime | None:
    """First log line of a pod of `rs_name` that first logged after `after` (Loki).

    Pods that were already running before `after` are ignored: a rollback starts new
    pods. Per-pod first minute from count_over_time, then the exact first line.
    """
    lookback = after - timedelta(minutes=15)
    data = _get(
        LOKI,
        "/loki/api/v1/query_range",
        {
            "query": (
                "sum by (k8s_pod_name) (count_over_time("
                f'{{k8s_namespace_name="{NAMESPACE}", k8s_pod_name=~"{rs_name}-.*"}}[1m]))'
            ),
            "start": _rfc3339(lookback),
            "end": _rfc3339(end + timedelta(minutes=1)),
            "step": 60,
        },
    )
    firsts = []
    for s in data["data"]["result"]:
        seen = [_from_unix(t) for t, v in s["values"] if float(v) > 0]
        if not seen or min(seen) - timedelta(minutes=1) < after:
            continue
        pod = s["metric"]["k8s_pod_name"]
        lines = _get(
            LOKI,
            "/loki/api/v1/query_range",
            {
                "query": f'{{k8s_namespace_name="{NAMESPACE}", k8s_pod_name="{pod}"}}',
                "start": _rfc3339(min(seen) - timedelta(minutes=1)),
                "end": _rfc3339(min(seen)),
                "limit": 1,
                "direction": "forward",
            },
        )
        times = [int(ts) for st in lines["data"]["result"] for ts, _ in st["values"]]
        if times:
            firsts.append(datetime.fromtimestamp(min(times) / 1e9, UTC))
    return min(firsts) if firsts else None


def collect_changes(
    since: datetime, end: datetime, report: Report
) -> list[ChangeCandidate]:
    """Rollouts from ReplicaSets: a new RS created in [since, end], or an older RS whose
    revision was bumped after it (a rollback). A reused RS keeps its old
    creationTimestamp, so a rollback is dated by the first log line of a new pod."""
    by_app: dict[str, list[_RS]] = defaultdict(list)
    for rs in _replica_sets():
        by_app[rs.app].append(rs)
    changes = []
    for app, sets in sorted(by_app.items()):
        if app not in ALL_SERVICES:
            continue
        sets.sort(key=lambda r: r.revision)
        created_in_range = [r for r in sets if since <= r.created <= end]
        for rs in sets:
            if rs not in created_in_range and rs.created < since:
                report.notes.append(
                    f"{app}: ReplicaSet revision {rs.revision} created "
                    f"{_rfc3339(rs.created)}, before the window, not a change in it"
                )
        for rs in created_in_range:
            older = [r for r in sets if r.created < rs.created and r is not rs]
            prev = max(older, key=lambda r: r.created) if older else None
            changes.append(
                ChangeCandidate(
                    service=app,
                    kind="rollout",
                    at=rs.created,
                    object=f"Deployment/{app}",
                    old_image=prev.image if prev else None,
                    new_image=rs.image,
                    revision=rs.revision,
                    commit=_red(rs.commit) if rs.commit else None,
                    rank_score=0.5,
                    query=f"kubectl -n {NAMESPACE} get rs {rs.name}: creationTimestamp, revision, image",
                )
            )
            for back in sets:
                if back.revision <= rs.revision or back.created >= rs.created:
                    continue
                at = _first_new_pod_line(back.name, rs.created, end)
                if at is None:
                    report.missing.append(
                        f"{app}: revision {back.revision} ({back.image}) follows the rollout "
                        "but its time is unknown (reused ReplicaSet, no pod log in window)"
                    )
                    continue
                changes.append(
                    ChangeCandidate(
                        service=app,
                        kind="rollout",
                        at=at,
                        object=f"Deployment/{app}",
                        old_image=rs.image,
                        new_image=back.image,
                        revision=back.revision,
                        commit=_red(back.commit) if back.commit else None,
                        rank_score=0.5,
                        query=(
                            f"kubectl -n {NAMESPACE} get rs {back.name}: revision {back.revision} "
                            f"> {rs.revision}; time = first Loki line of a {back.name} pod"
                        ),
                    )
                )
                report.notes.append(
                    f"{app} revision {back.revision} reuses an older ReplicaSet; dated by its "
                    f"first pod log line ({_rfc3339(at)})"
                )
    return changes


def _robust_z(
    pts: list[tuple[datetime, float]], baseline_end: datetime, unit: str
) -> tuple[list[float], list[float], list[float], float, float]:
    base = [v for t, v in pts if t < baseline_end]
    window = [v for t, v in pts if t >= baseline_end]
    med = statistics.median(base)
    mad = statistics.median([abs(v - med) for v in base])
    scale = max(MAD_TO_SIGMA * mad, SCALE_FLOOR[unit])
    return base, window, [(v - med) / scale for _, v in pts], med, scale


def _metric(
    service: str,
    signal: str,
    unit: str,
    query: str,
    pts: list[tuple[datetime, float]],
    baseline_end: datetime,
) -> MetricCandidate | None:
    if not pts:
        return None
    base, window, zs, med, _scale = _robust_z(pts, baseline_end, unit)
    if not base or not window:
        return None
    onset = None
    for i in range(len(pts) - ONSET_POINTS + 1):
        if pts[i][0] < baseline_end:
            continue
        if all(abs(zs[i + k]) > Z_THRESHOLD for k in range(ONSET_POINTS)):
            onset = pts[i][0]
            break
    win_z = [z for (t, _), z in zip(pts, zs, strict=True) if t >= baseline_end]
    z = max(win_z, key=abs)
    return MetricCandidate(
        service=service,
        signal=signal,
        unit=unit,
        rank_score=round(abs(z) / (abs(z) + 10), 4),
        query=query,
        baseline=MetricStats(mean=statistics.fmean(base), median=med, max=max(base)),
        window=MetricStats(mean=statistics.fmean(window), max=max(window)),
        onset=onset,
        z=round(z, 2),
        points=[MetricPoint(at=t, value=v) for t, v in pts],
    )


def collect_metrics(
    start: datetime, end: datetime, baseline_end: datetime
) -> list[MetricCandidate]:
    svc_re = "|".join(HTTP_SERVICES)
    grid_start = start.replace(second=0, microsecond=0) + timedelta(minutes=1)
    grid_end = end.replace(second=0, microsecond=0)
    out = []
    for signal, unit, template in (
        ("5xx ratio (1m rate)", "ratio", ERROR_RATIO_Q),
        ("p95 latency (ms)", "ms", P95_Q),
    ):
        query = template.format(svc=svc_re)
        for key, pts in _prom_range(query, grid_start, grid_end).items():
            service = dict(key).get("service_name")
            if service not in HTTP_SERVICES:
                continue
            m = _metric(
                service, signal, unit, template.format(svc=service), pts, baseline_end
            )
            if m is not None:
                out.append(m)
    return out


def _loki_lines(query: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
    data = _get(
        LOKI,
        "/loki/api/v1/query_range",
        {
            "query": query,
            "start": _rfc3339(start),
            "end": _rfc3339(end),
            "limit": LOG_LIMIT,
            "direction": "forward",
        },
    )
    lines = []
    for st in data["data"]["result"]:
        labels = st["stream"]
        for ts, raw in st["values"]:
            try:
                body = json.loads(raw)
            except json.JSONDecodeError:
                body = {"message": raw}
            lines.append(
                {
                    "at": datetime.fromtimestamp(int(ts) / 1e9, UTC),
                    "service": labels.get("service_name") or body.get("service"),
                    "level": labels.get("level") or body.get("level"),
                    "trace_id": labels.get("trace_id") or body.get("trace_id") or None,
                    "message": str(body.get("message", raw)),
                }
            )
    return lines


def _templates(
    lines: list[dict[str, Any]], baseline_end: datetime, query: str, startup: bool
) -> list[LogTemplateCandidate]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for line in lines:
        if line["service"] in ALL_SERVICES:
            groups[(line["service"], template_of(line["message"]))].append(line)
    out = []
    for (service, template), group in sorted(groups.items()):
        group.sort(key=lambda g: (g["at"], g["message"]))
        base = sum(1 for g in group if g["at"] < baseline_end)
        win = len(group) - base
        with_trace = [g for g in group if g["trace_id"]] or group
        delta = win - base
        out.append(
            LogTemplateCandidate(
                service=service,
                template=template,
                level=group[0]["level"],
                count_baseline=base,
                count_window=win,
                is_new=base == 0 and win > 0,
                first_seen=group[0]["at"],
                last_seen=group[-1]["at"],
                examples=[
                    LogExample(
                        line=_red(g["message"]), trace_id=g["trace_id"], at=g["at"]
                    )
                    for g in with_trace[:2]
                ],
                rank_score=0.05
                if startup
                else round(max(delta, 0) / (max(delta, 0) + 100), 4),
                query=query.replace("$service", service),
            )
        )
    return out


def collect_logs(
    start: datetime, end: datetime, baseline_end: datetime, report: Report
) -> tuple[list[LogTemplateCandidate], set[str]]:
    templates: list[LogTemplateCandidate] = []
    services_with_logs: set[str] = set()
    for service in ALL_SERVICES:
        query = (
            f'{{k8s_namespace_name="{NAMESPACE}", service_name="{service}"}} '
            '| level=~"ERROR|CRITICAL"'
        )
        lines = _loki_lines(query, start, end)
        if len(lines) >= LOG_LIMIT:
            report.notes.append(f"{service}: ERROR lines hit the {LOG_LIMIT} limit")
        templates += _templates(
            lines, baseline_end, query.replace(service, "$service"), startup=False
        )
    volume = _get(
        LOKI,
        "/loki/api/v1/query",
        {
            "query": (
                f'sum by (service_name) (count_over_time({{k8s_namespace_name="{NAMESPACE}"}}'
                f"[{int((end - start).total_seconds())}s]))"
            ),
            "time": end.timestamp(),
        },
    )
    for s in volume["data"]["result"]:
        if float(s["value"][1]) > 0:
            services_with_logs.add(s["metric"].get("service_name"))
    startup_q = f'{{k8s_namespace_name="{NAMESPACE}"}} |~ "{STARTUP_PATTERN}"'
    startup = _loki_lines(startup_q, start - STARTUP_LOOKBACK, end)
    if startup:
        templates += _templates(startup, baseline_end, startup_q, startup=True)
        report.notes.append(
            f"{len(startup)} start-up notice line(s) included as log items"
        )
    else:
        report.missing.append("no start-up notice lines in or just before the window")
    return templates, services_with_logs


def _attrs(items: list[dict[str, Any]] | None) -> dict[str, Any]:
    out = {}
    for a in items or []:
        value = a.get("value", {})
        out[a["key"]] = next(iter(value.values()), None) if value else None
    return out


def _span_path(trace: dict[str, Any], kind: str) -> list[SpanStep]:
    spans = {}
    for rs in trace["result"]["resourceSpans"]:
        res = _attrs(rs["resource"].get("attributes"))
        for ss in rs["scopeSpans"]:
            for sp in ss["spans"]:
                dur = (int(sp["endTimeUnixNano"]) - int(sp["startTimeUnixNano"])) / 1e6
                attrs = _attrs(sp.get("attributes"))
                code = attrs.get("http.response.status_code")
                is_err = (sp.get("status") or {}).get("code") == OTLP_STATUS_ERROR
                spans[sp["spanId"]] = {
                    "id": sp["spanId"],
                    "parent": sp.get("parentSpanId") or None,
                    "service": res.get("service.name"),
                    "version": res.get("service.version"),
                    "name": sp["name"],
                    "kind": sp.get("kind"),
                    "dur": dur,
                    "status": int(code)
                    if code is not None
                    else ("error" if is_err else "ok"),
                    "error": is_err or (code is not None and int(code) >= 500),
                    "children": [],
                }
    for s in spans.values():
        if s["parent"] in spans:
            spans[s["parent"]]["children"].append(s)
    root = next(s for s in spans.values() if s["parent"] not in spans)

    def depth_first(s, depth=0):
        yield s, depth
        for c in s["children"]:
            yield from depth_first(c, depth + 1)

    if kind == "error":
        errors = [(s, d) for s, d in depth_first(root) if s["error"]]
        target = max(errors, key=lambda sd: sd[1])[0] if errors else root
        chain = [target]
        while chain[-1]["parent"] in spans:
            chain.append(spans[chain[-1]["parent"]])
        chain.reverse()
    else:
        chain = [root]
        while chain[-1]["children"]:
            chain.append(max(chain[-1]["children"], key=lambda c: c["dur"]))
    steps = []
    for s in chain:
        if s["kind"] == SPAN_KIND_CLIENT and s["children"]:
            continue  # the callee's server span follows
        if s["service"] not in ALL_SERVICES:
            continue
        self_ms = max(0.0, s["dur"] - sum(c["dur"] for c in s["children"]))
        steps.append(
            SpanStep(
                service=s["service"],
                operation=_red(s["name"]),
                status=s["status"],
                duration_ms=round(s["dur"], 2),
                self_ms=round(self_ms, 2),
                version=s["version"],
            )
        )
    return steps


def collect_traces(
    start: datetime, end: datetime, report: Report
) -> tuple[list[TraceCandidate], set[str]]:
    base = {
        "query.serviceName": "gateway",
        "query.startTimeMin": _rfc3339(start),
        "query.startTimeMax": _rfc3339(end),
    }
    all_sums = _get(
        JAEGER, "/api/v3/trace-summaries", {**base, "query.searchDepth": "1000"}
    )
    summaries = all_sums.get("summaries") or []
    if not summaries:
        report.missing.append(
            "traces: Jaeger has no gateway traces in the window (in-memory store keeps "
            "the last 30,000 traces, about 30 minutes)"
        )
        return [], set()
    errs = (
        _get(
            JAEGER,
            "/api/v3/trace-summaries",
            {**base, "query.attributes": '{"error":"true"}', "query.searchDepth": "20"},
        ).get("summaries")
        or []
    )
    error_ids = [s["traceId"] for s in errs][:ERROR_TRACES]

    def dur(s: dict[str, Any]) -> int:
        return int(s["maxEndTimeUnixNano"]) - int(s["minStartTimeUnixNano"])

    slow_ids = [
        s["traceId"]
        for s in sorted(summaries, key=dur, reverse=True)
        if s["traceId"] not in error_ids
    ][:SLOW_TRACES]
    out, seen_services = [], set()
    for kind, ids in (("error", error_ids), ("slow", slow_ids)):
        for n, tid in enumerate(ids):
            trace = _get(JAEGER, f"/api/v3/traces/{tid}")
            steps = _span_path(trace, kind)
            if not steps:
                continue
            seen_services |= {s.service for s in steps}
            first = min(
                int(sp["startTimeUnixNano"])
                for rs in trace["result"]["resourceSpans"]
                for ss in rs["scopeSpans"]
                for sp in ss["spans"]
            )
            out.append(
                TraceCandidate(
                    trace_id=tid,
                    kind=kind,
                    at=datetime.fromtimestamp(first / 1e9, UTC),
                    spans=steps,
                    rank_score=round(1 - n / 10, 2)
                    if kind == "error"
                    else round(0.3 - n / 20, 2),
                    query=f"jaeger GET /api/v3/traces/{tid}",
                    source_url=f"{JAEGER}/trace/{tid}",
                )
            )
    return out, seen_services


def collect_events(
    start: datetime, end: datetime, report: Report
) -> list[K8sEventCandidate]:
    out = []
    for e in _kubectl_json("events")["items"]:
        first = e.get("firstTimestamp") or e.get("eventTime")
        last = e.get("lastTimestamp") or first
        if not first:
            continue
        first_at, last_at = _parse_ts(first), _parse_ts(last)
        if last_at < start or first_at > end:
            continue
        obj = e["involvedObject"]
        service = next(
            (s for s in ALL_SERVICES if obj.get("name", "").startswith(s)), None
        )
        out.append(
            K8sEventCandidate(
                service=service,
                reason=e.get("reason", ""),
                object=f"{obj.get('kind')}/{obj.get('name')}",
                count=int(e.get("count") or 1),
                first_at=first_at,
                last_at=last_at,
                message=_red(e.get("message", "")),
                rank_score=0.5,
                query=f"kubectl -n {NAMESPACE} get events (window filter)",
            )
        )
    if not out:
        report.missing.append(
            "k8s events: none left for the window (Kubernetes keeps events about 1 h)"
        )
    return out


def collect_version_splits(
    start: datetime, end: datetime
) -> list[VersionSplitCandidate]:
    secs = int((end - start).total_seconds())
    out = []
    for service in HTTP_SERVICES:
        req = _prom_instant(VERSION_REQ_Q.format(svc=service, secs=secs), end)
        if len(req) < 2:
            continue
        err = {
            r["metric"].get("service_version"): float(r["value"][1])
            for r in _prom_instant(VERSION_5XX_Q.format(svc=service, secs=secs), end)
        }
        p95 = {
            r["metric"].get("service_version"): float(r["value"][1])
            for r in _prom_instant(VERSION_P95_Q.format(svc=service, secs=secs), end)
        }
        versions = []
        for r in sorted(req, key=lambda r: r["metric"].get("service_version", "")):
            v = r["metric"].get("service_version", "unknown")
            n = float(r["value"][1])
            p = p95.get(v)
            versions.append(
                VersionStats(
                    version=_red(v),
                    requests=round(n),
                    error_ratio=round(err.get(v, 0.0) / n, 4) if n else 0.0,
                    p95_ms=round(p, 1) if p is not None and math.isfinite(p) else None,
                )
            )
        out.append(
            VersionSplitCandidate(
                service=service,
                versions=versions,
                window_start=start,
                window_end=end,
                rank_score=0.9,
                query=VERSION_REQ_Q.format(svc=service, secs=secs),
            )
        )
    return out


def collect_topology(start: datetime, end: datetime, report: Report) -> list[Edge]:
    window_ms = int((end - start).total_seconds() * 1000)
    deps = _get(
        JAEGER,
        "/api/dependencies",
        {"endTs": int(end.timestamp() * 1000), "lookback": window_ms},
    )
    data = deps.get("data") or []
    if not data:
        now = datetime.now(UTC)
        lookback = int((now - start).total_seconds() * 1000)
        data = (
            _get(
                JAEGER,
                "/api/dependencies",
                {"endTs": int(now.timestamp() * 1000), "lookback": lookback},
            ).get("data")
            or []
        )
        if data:
            report.notes.append(
                "topology: /api/dependencies is empty for the window itself; edges taken "
                "from window start to now (same service graph)"
            )
    edges = {
        (d["parent"], d["child"])
        for d in data
        if d["parent"] in ALL_SERVICES and d["child"] in ALL_SERVICES
    }
    if not edges:
        report.missing.append("topology: Jaeger /api/dependencies returned no edges")
    return [Edge(caller=a, callee=b) for a, b in sorted(edges)]


def placeholder_candidates(metrics: list[MetricCandidate]) -> list[CandidateScore]:
    rows = []
    for m in metrics:
        if m.unit != "ratio" or m.onset is None:
            continue
        rows.append(
            (m.onset, -(m.window.max or 0) + (m.baseline.median or 0), m.service)
        )
    rows.sort()
    return [
        CandidateScore(service=svc, score=round(1 - i / 10, 2), onset=onset)
        for i, (onset, _neg_increase, svc) in enumerate(rows)
    ]


# ------------------------------------------------------------------ main


def build_inputs(start: datetime, end: datetime, report: Report) -> PackInputs:
    alerts = collect_alerts(start, end)
    # Only changes inside the window (the 30-minute lookback would add the initial deploy).
    changes = collect_changes(start, end, report)
    in_window = sorted(c.at for c in changes if start <= c.at <= end)
    baseline_end = in_window[0] if in_window else start + (end - start) / 3
    report.notes.append(f"baseline = {_rfc3339(start)} .. {_rfc3339(baseline_end)}")
    metrics = collect_metrics(start, end, baseline_end)
    logs, services_with_logs = collect_logs(start, end, baseline_end, report)
    traces, trace_services = collect_traces(start, end, report)
    events = collect_events(start, end, report)
    splits = collect_version_splits(start, end)
    topology = collect_topology(start, end, report)
    metric_services = {m.service for m in metrics}
    coverage = {
        s: ServiceCoverage(
            metrics="available" if s in metric_services else "missing",
            logs="available" if s in services_with_logs else "missing",
            traces="available" if s in trace_services else "missing",
            events="available" if events else "missing",
        )
        for s in ALL_SERVICES
    }
    for s in ALL_SERVICES:
        if s not in metric_services:
            report.missing.append(f"metrics: no HTTP request metrics for {s}")
    return PackInputs(
        incident=IncidentInfo(
            incident_id=INCIDENT_ID, window_start=start, window_end=end, alerts=alerts
        ),
        notes=NOTES,
        candidates_label=CANDIDATES_LABEL,
        candidates_note=CANDIDATES_NOTE,
        topology=topology,
        coverage=coverage,
        candidates=placeholder_candidates(metrics),
        metrics=metrics,
        logs=logs,
        traces=traces,
        events=events,
        changes=changes,
        version_splits=splits,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", required=True, help="window start, RFC 3339 UTC")
    parser.add_argument("--end", required=True, help="window end, RFC 3339 UTC")
    parser.add_argument("--tag", required=True, help="date tag for the file names")
    args = parser.parse_args()
    start, end = _parse_ts(args.start), _parse_ts(args.end)

    report = Report()
    inputs = build_inputs(start, end, report)
    result = build_pack(inputs)

    inputs_text = (
        json.dumps(inputs.model_dump(mode="json"), indent=1, sort_keys=True) + "\n"
    )
    pack_text = (
        json.dumps(result.pack, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    )
    for name, text in (("inputs", inputs_text), ("pack", pack_text)):
        if scan_for_canaries(text):
            print(f"refusing to save: canary found in {name}", file=sys.stderr)
            return 1
    inputs_path = FIXTURES / f"s7_live_inputs_{args.tag}.json"
    pack_path = FIXTURES / f"s7_live_pack_{args.tag}.json"
    inputs_path.write_text(inputs_text, encoding="utf-8")
    pack_path.write_text(pack_text, encoding="utf-8")

    counts: dict[str, int] = defaultdict(int)
    for item in result.pack["evidence"]:
        counts[item["type"]] += 1
    print(f"window:        {_rfc3339(start)} .. {_rfc3339(end)}")
    print(f"evidence:      {dict(sorted(counts.items()))}")
    print(f"tokens:        {result.tokens}")
    print(f"trimmed:       {result.trimmed}")
    print(f"capped:        {result.capped}")
    print(f"canonical:     {len(canonical_json(result.pack))} chars")
    for line in report.missing:
        print(f"MISSING:       {line}")
    for line in report.notes:
        print(f"note:          {line}")
    print(f"saved:         {inputs_path.name}, {pack_path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
