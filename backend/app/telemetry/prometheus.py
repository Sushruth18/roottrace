"""Prometheus HTTP API, read-only (GET /api/v1/query, /query_range, /alerts, /rules)."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

import httpx

from app.telemetry.errors import TelemetryUnavailable
from app.telemetry.http import ReadOnlyHTTP
from app.telemetry.models import Alert, Health, Point, Rule, Series, utc

SOURCE = "prometheus"


def _ts(value: float | str) -> datetime:
    return datetime.fromtimestamp(float(value), UTC)


def _iso(value: str | None) -> datetime | None:
    if not value or value.startswith("0001-01-01"):
        return None
    return datetime.fromisoformat(value).astimezone(UTC)


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_series(data: dict[str, Any]) -> list[Series]:
    """`data` of a query or query_range reply -> series, sorted by labels.

    Matrix and vector results become series; a scalar becomes one series with no
    labels. Non-finite values are dropped and counted.
    """
    kind = data.get("resultType")
    result = data.get("result")
    if kind == "scalar" or kind == "string":
        result = [{"metric": {}, "value": result}]
    out = []
    for item in result or []:
        raw = item.get("values") or ([item["value"]] if "value" in item else [])
        points, dropped = [], 0
        for t, v in raw:
            value = float(v)  # Prometheus spells them "NaN", "+Inf", "-Inf"
            if math.isfinite(value):
                points.append(Point(at=_ts(t), value=value))
            else:
                dropped += 1
        out.append(
            Series(
                labels=dict(item.get("metric") or {}),
                points=points,
                dropped_non_finite=dropped,
            )
        )
    return sorted(out, key=lambda s: sorted(s.labels.items()))


def parse_alerts(data: dict[str, Any]) -> list[Alert]:
    alerts = []
    for a in data.get("alerts") or []:
        labels = dict(a.get("labels") or {})
        alerts.append(
            Alert(
                name=labels.get("alertname", ""),
                labels=labels,
                annotations=dict(a.get("annotations") or {}),
                state=a.get("state", ""),
                active_at=_iso(a.get("activeAt")),
                value=_float(a.get("value")),
            )
        )
    return sorted(alerts, key=lambda a: (a.name, sorted(a.labels.items())))


def parse_rules(data: dict[str, Any]) -> list[Rule]:
    rules = []
    for group in data.get("groups") or []:
        for r in group.get("rules") or []:
            rules.append(
                Rule(
                    group=group.get("name", ""),
                    name=r.get("name", ""),
                    type=r.get("type", ""),
                    health=r.get("health", "unknown"),
                    state=r.get("state"),
                    duration_s=_float(r.get("duration")),
                    last_error=r.get("lastError") or None,
                    last_evaluation=_iso(r.get("lastEvaluation")),
                )
            )
    return rules


class PrometheusClient:
    def __init__(
        self,
        base_url: str,
        timeout_s: float,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.http = ReadOnlyHTTP(SOURCE, base_url, timeout_s, transport=transport)

    def _data(self, path: str, params: dict[str, Any] | None = None) -> Any:
        # 400 and 422 carry Prometheus' own error (bad PromQL): report it.
        _, body = self.http.get_json(path, params, ok_statuses=(200, 400, 422))
        if not isinstance(body, dict) or body.get("status") != "success":
            err = body.get("error") if isinstance(body, dict) else None
            raise TelemetryUnavailable(SOURCE, f"GET {path}: {err or 'not success'}")
        return body.get("data")

    def query(self, promql: str, at: datetime) -> list[Series]:
        """Instant query: one point per series."""
        data = self._data(
            "/api/v1/query", {"query": promql, "time": utc(at).timestamp()}
        )
        return parse_series(data)

    def query_range(
        self, promql: str, start: datetime, end: datetime, step_s: float
    ) -> list[Series]:
        data = self._data(
            "/api/v1/query_range",
            {
                "query": promql,
                "start": utc(start).timestamp(),
                "end": utc(end).timestamp(),
                "step": step_s,
            },
        )
        return parse_series(data)

    def alerts(self) -> list[Alert]:
        """Pending and firing alerts (GET /api/v1/alerts)."""
        return parse_alerts(self._data("/api/v1/alerts"))

    def rules(self) -> list[Rule]:
        """Loaded rules and their health, for the health panel."""
        return parse_rules(self._data("/api/v1/rules"))

    def health(self) -> Health:
        try:
            self.http.get("/-/ready")
        except TelemetryUnavailable:
            return "unreachable"
        return "available"

    def close(self) -> None:
        self.http.close()
