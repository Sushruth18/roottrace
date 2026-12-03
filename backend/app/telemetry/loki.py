"""Loki HTTP API, read-only (GET /loki/api/v1/query_range, /ready).

Label names (verified live, docs/observability.md): index labels service_name,
k8s_namespace_name, k8s_pod_name, k8s_container_name; structured metadata trace_id,
span_id, level, service_version, ... Loki returns both merged into each stream's labels.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal

import httpx

from app.telemetry.errors import TelemetryUnavailable
from app.telemetry.http import ReadOnlyHTTP
from app.telemetry.models import Health, LogEntry, Series, ShopLiteLine, utc
from app.telemetry.prometheus import parse_series

SOURCE = "loki"
Direction = Literal["forward", "backward"]
# Loki's default max_entries_limit_per_query.
MAX_LIMIT = 5000

# Fields of a ShopLite JSON line that have their own place in ShopLiteLine.
_KNOWN = {"ts", "level", "service", "version", "pod", "message", "trace_id", "span_id"}


def _ns(value: datetime) -> int:
    return int(utc(value).timestamp() * 1_000_000_000)


def parse_streams(data: dict[str, Any]) -> list[LogEntry]:
    """`data` of a streams reply -> entries sorted by (ts, line)."""
    if data.get("resultType") != "streams":
        raise ValueError(
            f"expected a log query (streams), got {data.get('resultType')}"
        )
    entries = []
    for stream in data.get("result") or []:
        labels = dict(stream.get("stream") or {})
        for ts, line, *_ in stream.get("values") or []:
            entries.append(
                LogEntry(
                    ts=datetime.fromtimestamp(int(ts) / 1e9, UTC),
                    labels=labels,
                    line=line,
                )
            )
    return sorted(entries, key=lambda e: (e.ts, e.line))


def parse_shoplite_line(line: str) -> ShopLiteLine | None:
    """A ShopLite JSON line -> fields; None if the line is not a JSON object."""
    try:
        obj = json.loads(line)
    except ValueError:
        return None
    if not isinstance(obj, dict):
        return None
    ts = None
    if isinstance(obj.get("ts"), str):
        try:
            ts = datetime.fromisoformat(obj["ts"]).astimezone(UTC)
        except ValueError:
            ts = None

    def _s(key: str) -> str | None:
        value = obj.get(key)
        return str(value) if value not in (None, "") else None

    extras: dict[str, str | int | float | bool | None] = {}
    for key, value in obj.items():
        if key in _KNOWN:
            continue
        if value is None or isinstance(value, str | int | float | bool):
            extras[key] = value
        else:
            extras[key] = json.dumps(value, sort_keys=True)
    return ShopLiteLine(
        ts=ts,
        level=_s("level"),
        service=_s("service"),
        version=_s("version"),
        pod=_s("pod"),
        message=str(obj.get("message", "")),
        trace_id=_s("trace_id"),
        span_id=_s("span_id"),
        extras=extras,
    )


class LokiClient:
    def __init__(
        self,
        base_url: str,
        timeout_s: float,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.http = ReadOnlyHTTP(SOURCE, base_url, timeout_s, transport=transport)

    def _data(self, params: dict[str, Any]) -> dict[str, Any]:
        path = "/loki/api/v1/query_range"
        _, body = self.http.get_json(path, params, ok_statuses=(200,))
        if not isinstance(body, dict) or body.get("status") != "success":
            raise TelemetryUnavailable(SOURCE, f"GET {path}: not success")
        return body.get("data") or {}

    def query_range(
        self,
        logql: str,
        start: datetime,
        end: datetime,
        limit: int = 1000,
        direction: Direction = "backward",
    ) -> list[LogEntry]:
        """Log lines in [start, end]. `direction` picks which end the `limit` keeps
        (backward: newest); the result is always sorted oldest first."""
        if not 1 <= limit <= MAX_LIMIT:
            raise ValueError(f"limit must be 1..{MAX_LIMIT}")
        data = self._data(
            {
                "query": logql,
                "start": _ns(start),
                "end": _ns(end),
                "limit": limit,
                "direction": direction,
            }
        )
        return parse_streams(data)

    def metric_range(
        self, logql: str, start: datetime, end: datetime, step_s: float
    ) -> list[Series]:
        """A LogQL metric query (count_over_time, rate, ...) -> series."""
        data = self._data(
            {"query": logql, "start": _ns(start), "end": _ns(end), "step": step_s}
        )
        if data.get("resultType") not in ("matrix", "vector"):
            raise ValueError(f"expected a metric query, got {data.get('resultType')}")
        return parse_series(data)

    def health(self) -> Health:
        try:
            self.http.get("/ready")
        except TelemetryUnavailable:
            return "unreachable"
        return "available"

    def close(self) -> None:
        self.http.close()
