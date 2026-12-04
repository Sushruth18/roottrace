"""A fake TelemetrySource that answers prom_alerts() from a file of polls.

The files in fixtures/alerts/ are lists of Prometheus /api/v1/alerts replies, each
with "polled_at" added (scripts/record_prom_alerts.py writes the same shape).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from app.telemetry import TelemetryMissing
from app.telemetry.prometheus import parse_alerts

FIXTURES = Path(__file__).parent / "fixtures" / "alerts"


def load(name: str) -> list[dict]:
    return json.loads((FIXTURES / name).read_text())


def polled_at(poll: dict) -> datetime:
    return datetime.fromisoformat(poll["polled_at"])


class ReplaySource:
    """Each call to `advance` selects the poll that prom_alerts() answers with."""

    mode = "live"

    def __init__(self) -> None:
        self.poll: dict = {}
        self.calls = 0

    def advance(self, poll: dict) -> datetime:
        self.poll = poll
        return polled_at(poll)

    def now(self) -> datetime:
        return polled_at(self.poll)

    def prom_alerts(self):
        self.calls += 1
        if "data" not in self.poll:  # "error": no reply was recorded
            return TelemetryMissing(
                source="prometheus",
                key="prom_alerts {}",
                reason="ConnectError on GET /api/v1/alerts",
            )
        # The same parsing as the live client.
        return parse_alerts(self.poll["data"])
