"""The service's real log lines, behind the one Loki call the code reader makes."""

from __future__ import annotations

import json
import re
from datetime import datetime

from app.telemetry.models import LogEntry

_QUERY = re.compile(
    r'\{service_name="(?P<service>[^"]+)"\} \| json \| version="(?P<version>[^"]+)"'
    r' \| exception (?:(?P<failing>!= "")|= "" \| level=~"(?P<levels>[A-Z|]+)")'
)


class UnknownQuery(Exception):
    """The reader asked something new. Teach this module; never answer with nothing."""


class RealLines:
    mode = "bundle"

    def __init__(self, log_lines: list[str]) -> None:
        self._lines = [(json.loads(text), text) for text in log_lines]

    def span(self) -> tuple[datetime, datetime]:
        times = [datetime.fromisoformat(body["ts"]) for body, _ in self._lines]
        return min(times), max(times)

    def loki_query_range(
        self,
        logql: str,
        start: datetime,
        end: datetime,
        limit: int = 1000,
        direction: str = "backward",
    ) -> list[LogEntry]:
        query = _QUERY.fullmatch(logql)
        if query is None or direction != "backward":
            raise UnknownQuery(logql)
        found = []
        for body, text in self._lines:
            at = datetime.fromisoformat(body["ts"])
            if (
                body["service"] == query["service"]
                and body["version"] == query["version"]
                and start <= at < end
                and (
                    body.get("exception", "") != ""
                    if query["failing"]
                    else body.get("exception", "") == ""
                    and body["level"] in query["levels"].split("|")
                )
            ):
                labels = {"service_name": body["service"]}
                found.append(LogEntry(ts=at, labels=labels, line=text))
        return sorted(found, key=lambda e: e.ts, reverse=True)[:limit]
