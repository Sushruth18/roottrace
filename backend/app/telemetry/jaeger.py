"""Jaeger 2.23 query API, read-only.

The v1 search API is gone in 2.23 (`/api/services` and `/api/traces?service=` return
404). Verified against the live Jaeger on 2026-12-03:

    GET /api/v3/services                    {"services": [...]}  (includes "jaeger" when
                                            Jaeger traces itself; we drop it)
    GET /api/v3/traces?query.service_name=  search; returns whole traces as OTLP JSON
        &query.start_time_min=<RFC3339>     required (400 without both bounds)
        &query.start_time_max=<RFC3339>
        &query.search_depth=<n>             max traces (default 100; query.num_traces
                                            is an alias)
        &query.duration_min=<Go duration>   e.g. 250ms (verified 2026-12-04)
        &query.attributes=<JSON object>     e.g. {"error":"true"}; values must be JSON
                                            strings. The map form attributes[k]=v is
                                            silently ignored, as are unknown keys
                                            (query.service= returns every service)
        camelCase spellings (query.serviceName, ...) are accepted too.
    GET /api/v3/traces/<32 hex>             one trace, same shape
    404 {"error":{"httpCode":404,"message":"No traces found"}} means "none"
    GET /api/dependencies?endTs=<ms>&lookback=<ms>   {"data":[{parent,child,callCount}]};
        computed from the traces in memory, so empty for windows Jaeger no longer holds.

OTLP JSON: result.resourceSpans[].resource.attributes + scopeSpans[].spans[] with
traceId, spanId, parentSpanId, name, kind (int), startTimeUnixNano,
endTimeUnixNano (strings), attributes, events, status {code, message}.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx

from app.telemetry.errors import TelemetryUnavailable
from app.telemetry.http import ReadOnlyHTTP
from app.telemetry.models import (
    SERVICES,
    Dependency,
    Health,
    PathStep,
    Span,
    SpanEvent,
    SpanKind,
    SpanStatus,
    Trace,
    utc,
)

SOURCE = "jaeger"
TRACE_ID_RE = re.compile(r"^[0-9a-f]{32}$|^[0-9a-f]{16}$")

_KINDS: dict[int, SpanKind] = {
    0: "unspecified",
    1: "internal",
    2: "server",
    3: "client",
    4: "producer",
    5: "consumer",
}
_STATUS: dict[int, SpanStatus] = {0: "unset", 1: "ok", 2: "error"}
# Span and resource attributes kept on normalized spans.
SPAN_ATTRIBUTES = (
    "http.route",
    "http.request.method",
    "http.response.status_code",
    "error.type",
    "server.address",
    "db.system.name",
)
RESOURCE_ATTRIBUTES = ("service.version", "k8s.pod.name")


def _rfc3339(value: datetime) -> str:
    return utc(value).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _attr_value(value: Mapping[str, Any]) -> str | int | float | bool | None:
    if "stringValue" in value:
        return value["stringValue"]
    if "intValue" in value:
        return int(value["intValue"])
    if "doubleValue" in value:
        return float(value["doubleValue"])
    if "boolValue" in value:
        return bool(value["boolValue"])
    return None  # arrays, maps, bytes: not needed


def _attrs(items: list[dict[str, Any]] | None) -> dict[str, Any]:
    return {a["key"]: _attr_value(a.get("value") or {}) for a in items or []}


def _enum(value: Any, table: dict[int, Any], prefix: str, default: Any) -> Any:
    if isinstance(value, int):
        return table.get(value, default)
    if isinstance(value, str):  # protobuf JSON may spell enums by name
        name = value.removeprefix(prefix).lower()
        return name if name in table.values() else default
    return default


def _nanos(value: Any) -> datetime:
    return datetime.fromtimestamp(int(value) / 1e9, UTC)


def parse_traces(body: Mapping[str, Any]) -> list[Trace]:
    """OTLP JSON (`{"result": {"resourceSpans": [...]}}`) -> traces, each sorted.

    One reply may hold several traces, and one trace's spans are spread over several
    resourceSpans (one per service), so spans are grouped by traceId.
    """
    result = body.get("result") or {}
    by_trace: dict[str, list[Span]] = {}
    for rs in result.get("resourceSpans") or []:
        res = _attrs((rs.get("resource") or {}).get("attributes"))
        service = str(res.get("service.name") or "unknown")
        for ss in rs.get("scopeSpans") or []:
            for sp in ss.get("spans") or []:
                attrs = _attrs(sp.get("attributes"))
                kept = {
                    k: attrs[k] for k in SPAN_ATTRIBUTES if attrs.get(k) is not None
                }
                kept.update(
                    {k: res[k] for k in RESOURCE_ATTRIBUTES if res.get(k) is not None}
                )
                events = []
                for ev in sp.get("events") or []:
                    if ev.get("name") != "exception":
                        continue
                    ev_attrs = _attrs(ev.get("attributes"))
                    events.append(
                        SpanEvent(
                            at=_nanos(ev.get("timeUnixNano", sp["startTimeUnixNano"])),
                            name="exception",
                            exception_type=ev_attrs.get("exception.type") or None,
                            exception_message=ev_attrs.get("exception.message") or None,
                        )
                    )
                start = _nanos(sp["startTimeUnixNano"])
                end = _nanos(sp["endTimeUnixNano"])
                status = sp.get("status") or {}
                span = Span(
                    trace_id=sp["traceId"],
                    span_id=sp["spanId"],
                    parent_span_id=sp.get("parentSpanId") or None,
                    service=service,
                    name=sp.get("name", ""),
                    kind=_enum(sp.get("kind"), _KINDS, "SPAN_KIND_", "unspecified"),
                    start=start,
                    end=end,
                    duration_ms=round(
                        (int(sp["endTimeUnixNano"]) - int(sp["startTimeUnixNano"]))
                        / 1e6,
                        3,
                    ),
                    status=_enum(status.get("code"), _STATUS, "STATUS_CODE_", "unset"),
                    status_message=status.get("message") or None,
                    attributes=kept,
                    events=events,
                )
                by_trace.setdefault(span.trace_id, []).append(span)
    traces = [
        Trace(trace_id=tid, spans=sorted(spans, key=lambda s: (s.start, s.span_id)))
        for tid, spans in by_trace.items()
    ]
    return sorted(traces, key=lambda t: (t.start, t.trace_id))


# ------------------------------------------------------------------ helpers


def _children(trace: Trace) -> dict[str, list[Span]]:
    ids = {s.span_id for s in trace.spans}
    kids: dict[str, list[Span]] = {}
    for s in trace.spans:
        if s.parent_span_id in ids:
            kids.setdefault(s.parent_span_id, []).append(s)
    return kids


def _depths(trace: Trace) -> dict[str, int]:
    by_id = {s.span_id: s for s in trace.spans}
    depths: dict[str, int] = {}

    def depth(span: Span) -> int:
        if span.span_id in depths:
            return depths[span.span_id]
        parent = by_id.get(span.parent_span_id or "")
        d = 0 if parent is None or parent is span else depth(parent) + 1
        depths[span.span_id] = d
        return d

    for s in trace.spans:
        depth(s)
    return depths


def self_time(trace: Trace) -> dict[str, float]:
    """span_id -> self time in ms: duration minus the union of its children's
    intervals (clipped to the span), so overlapping parallel calls count once."""
    kids = _children(trace)
    out = {}
    for s in trace.spans:
        intervals = sorted(
            (max(c.start, s.start), min(c.end, s.end))
            for c in kids.get(s.span_id, [])
            if c.end > s.start and c.start < s.end
        )
        covered = timedelta(0)
        cur_start = cur_end = None
        for a, b in intervals:
            if cur_end is None or a > cur_end:
                if cur_end is not None:
                    covered += cur_end - cur_start
                cur_start, cur_end = a, b
            else:
                cur_end = max(cur_end, b)
        if cur_end is not None:
            covered += cur_end - cur_start
        out[s.span_id] = round(
            max(0.0, s.duration_ms - covered.total_seconds() * 1e3), 3
        )
    return out


def error_origin(trace: Trace) -> Span | None:
    """The deepest error span none of whose children is an error (ties: earliest).

    A client span with no children (the callee never answered, e.g. a connect
    timeout) can be the origin: its `server.address` attribute names the callee.
    """
    kids = _children(trace)
    depths = _depths(trace)
    leaves = [
        s
        for s in trace.spans
        if s.is_error and not any(c.is_error for c in kids.get(s.span_id, []))
    ]
    if not leaves:
        return None
    return min(leaves, key=lambda s: (-depths[s.span_id], s.start, s.span_id))


def span_path(trace: Trace, kind: Literal["error", "slow"] = "error") -> list[PathStep]:
    """Root to the error origin (error) or down the longest child (slow), as
    app.ai.pack_inputs.SpanStep fields. A client span with children is skipped (the
    callee's server span follows); spans of services outside the topology are left out."""
    by_id = {s.span_id: s for s in trace.spans}
    kids = _children(trace)
    root = trace.root
    if kind == "error":
        target = error_origin(trace) or root
        chain = [target]
        while chain[-1].parent_span_id in by_id and chain[-1] is not root:
            chain.append(by_id[chain[-1].parent_span_id])
        chain.reverse()
    else:
        chain = [root]
        while kids.get(chain[-1].span_id):
            chain.append(
                max(kids[chain[-1].span_id], key=lambda c: (c.duration_ms, c.span_id))
            )
    selfs = self_time(trace)
    steps = []
    for s in chain:
        if s.kind == "client" and kids.get(s.span_id):
            continue
        if s.service not in SERVICES:
            continue
        code = s.http_status
        version = s.attributes.get("service.version")
        steps.append(
            PathStep(
                service=s.service,
                operation=s.name,
                status=code if code is not None else ("error" if s.is_error else "ok"),
                duration_ms=s.duration_ms,
                self_ms=selfs[s.span_id],
                version=str(version) if version is not None else None,
            )
        )
    return steps


# ------------------------------------------------------------------ client


class JaegerClient:
    def __init__(
        self,
        base_url: str,
        timeout_s: float,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.http = ReadOnlyHTTP(SOURCE, base_url, timeout_s, transport=transport)

    def services(self) -> list[str]:
        """Services with traces, sorted, without Jaeger's own "jaeger" service."""
        _, body = self.http.get_json("/api/v3/services")
        return sorted(s for s in body.get("services") or [] if s != "jaeger")

    def find_traces(
        self,
        service: str,
        start: datetime,
        end: datetime,
        limit: int = 20,
        attributes: Mapping[str, str] | None = None,
        min_duration_ms: int | None = None,
    ) -> list[Trace]:
        """Whole traces with a span of `service` starting in [start, end].
        `attributes={"error": "true"}` keeps traces with an error span;
        `min_duration_ms` keeps those with a `service` span at least that long.
        With more matches than `limit`, Jaeger returns the most recent ones."""
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be 1..1000")
        params: dict[str, str | int] = {
            "query.service_name": service,
            "query.start_time_min": _rfc3339(start),
            "query.start_time_max": _rfc3339(end),
            "query.search_depth": limit,
        }
        if attributes:
            params["query.attributes"] = json.dumps(
                {str(k): str(v) for k, v in attributes.items()}, sort_keys=True
            )
        if min_duration_ms is not None:
            params["query.duration_min"] = f"{int(min_duration_ms)}ms"
        status, body = self.http.get_json(
            "/api/v3/traces", params, ok_statuses=(200, 404)
        )
        if status == 404:
            return []
        return parse_traces(body)

    def get_trace(self, trace_id: str) -> Trace | None:
        """One trace, or None if Jaeger no longer has it."""
        if not TRACE_ID_RE.match(trace_id):
            raise ValueError("trace_id must be 16 or 32 lowercase hex characters")
        status, body = self.http.get_json(
            f"/api/v3/traces/{trace_id}", ok_statuses=(200, 404)
        )
        if status == 404:
            return None
        traces = parse_traces(body)
        return traces[0] if traces else None

    def dependencies(self, end: datetime, lookback: timedelta) -> list[Dependency]:
        """Service call edges seen in traces in [end - lookback, end]."""
        _, body = self.http.get_json(
            "/api/dependencies",
            {
                "endTs": int(utc(end).timestamp() * 1000),
                "lookback": int(lookback.total_seconds() * 1000),
            },
        )
        if body.get("errors"):
            raise TelemetryUnavailable(SOURCE, "GET /api/dependencies returned errors")
        deps = [
            Dependency(
                parent=d["parent"],
                child=d["child"],
                call_count=int(d.get("callCount", 0)),
            )
            for d in body.get("data") or []
        ]
        return sorted(deps, key=lambda d: (d.parent, d.child))

    def health(self) -> Health:
        try:
            self.http.get_json("/api/v3/services")
        except TelemetryUnavailable:
            return "unreachable"
        return "available"

    def close(self) -> None:
        self.http.close()
