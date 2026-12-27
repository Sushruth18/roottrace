"""One investigation's stored evidence, read tolerantly for the rules. No I/O.

Items may be evidence_items rows, their dicts or the API's evidence items. Older
investigations lack newer fields and item kinds: whatever cannot be read counts as
absent, never as an error. docs/challenge.md says what absence means.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.ai.pack_collect import MIN_GAP_SAMPLES
from app.rca import config as rca_config
from app.telemetry.models import SERVICES
from app.telemetry.probe import HTTP_SERVICES
from app.telemetry.topology import static_edges

# Services that answer no HTTP requests: seen only through their callers.
DATASTORES = frozenset(SERVICES) - frozenset(HTTP_SERVICES)

ERRORS, LATENCY, TRAFFIC = "5xx ratio", "p95 latency", "request rate"
MIN_LOG_LINES = rca_config.EVENT_FOLLOWERS + 1  # fewer lines are stray errors

_TIME_LOST = "time lost between caller and service"  # prompt rule 17
_OWN_WORK = re.compile(
    r"own work (-?\d+(?:\.\d+)?) ms before, (-?\d+(?:\.\d+)?) ms during"
)
_STOPPED = re.compile(r"last stopped: (\w+)")
_DB_STEP = re.compile(
    r"^(?:select|insert|update|delete|query|connect)\b(?!\s*/)|^db\.", re.IGNORECASE
)


@dataclass(frozen=True)
class Item:
    id: str
    type: str
    service: str | None
    text: str
    data: Mapping[str, Any]
    at: datetime | None
    ended: datetime | None = None  # the last moment the item covers


@dataclass(frozen=True)
class Step:
    service: str
    operation: str
    is_error: bool
    self_ms: float | None
    lost_ms: float | None

    @property
    def is_db(self) -> bool:
        return bool(_DB_STEP.search(self.operation))


@dataclass(frozen=True)
class Request:
    """A stored failed or slow request: its steps from the root down."""

    id: str
    kind: str
    steps: tuple[Step, ...]

    def reaches(self, services: Iterable[str]) -> bool:
        wanted = set(services)
        return any(s.service in wanted for s in self.steps)

    @property
    def failed_at(self) -> Step | None:
        return next((s for s in reversed(self.steps) if s.is_error), None)

    @property
    def slowest(self) -> Step | None:
        known = [s for s in self.steps if s.self_ms is not None]
        return max(known, key=lambda s: s.self_ms, default=None)


@dataclass(frozen=True)
class Metric:
    id: str
    z: float
    onset: datetime | None
    baseline_mean: float | None
    window_mean: float | None
    points: tuple[tuple[datetime | None, float], ...]
    complete: bool  # enough of the incident is in it; a vanished service's stops early

    @property
    def rose(self) -> bool:
        return self.onset is not None and self.z > rca_config.Z_THRESHOLD

    @property
    def fell(self) -> bool:
        return self.onset is not None and self.z < -rca_config.Z_THRESHOLD

    @property
    def brief(self) -> bool:
        """Abnormal, but for too few minutes to be an onset: a stray spike, or trouble
        that had only just begun when the evidence was collected."""
        return self.onset is None and abs(self.z) > rca_config.Z_THRESHOLD

    @property
    def calm(self) -> bool:
        """It never moved. Not the same as "did not rise": z is the first direction."""
        return self.onset is None and not self.brief and self.complete


@dataclass(frozen=True)
class CallTime:
    """The "time lost" item of a called service, medians per call in ms."""

    id: str
    lost_before: float
    lost_during: float
    own_before: float | None
    own_during: float | None

    @property
    def lost_rose(self) -> bool:
        return duration_rose(self.lost_before, self.lost_during)

    @property
    def own_rose(self) -> bool | None:
        if self.own_before is None or self.own_during is None:
            return None
        return duration_rose(self.own_before, self.own_during)


def duration_rose(before: float, during: float) -> bool:
    """rca's noise floor for added time."""
    floor = max(
        rca_config.SELF_TIME_MIN_ADDED_MS,
        rca_config.SELF_TIME_MIN_REL * max(before, 0.0),
    )
    return during - before >= floor


# ------------------------------------------------------------------ tolerant readers


def number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return float(value) if math.isfinite(value) else None
    except OverflowError:
        return None


def moment(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _minute(label: Any, ended: datetime | None) -> datetime | None:
    """A point's "HH:MM", dated by the end of its series."""
    clock = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", text_of(label))
    if clock is None or ended is None:
        return None
    end = ended.astimezone(UTC)
    at = end.replace(hour=int(clock[1]), minute=int(clock[2]), second=0, microsecond=0)
    return at - timedelta(days=1) if at > end else at


def mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def text_of(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _item(raw: Any) -> Item | None:
    def get(name: str) -> Any:
        return raw.get(name) if isinstance(raw, Mapping) else getattr(raw, name, None)

    eid, kind = get("id"), get("type")
    if not isinstance(eid, str) or not isinstance(kind, str):
        return None
    summary = get("summary")
    text = summary if isinstance(summary, str) else mapping(summary).get("text")
    service = get("service")
    return Item(
        id=eid,
        type=kind,
        service=service if isinstance(service, str) else None,
        text=text_of(text),
        data=mapping(mapping(summary).get("data")),
        at=moment(mapping(summary).get("at")),
        ended=moment(get("ts_end")),
    )


def _step(raw: Any) -> Step | None:
    """[service, operation, status, attributes]"""
    if not isinstance(raw, (list, tuple)) or len(raw) < 3:
        return None
    service, operation, status = raw[:3]
    if not isinstance(service, str):
        return None
    attrs = mapping(raw[3]) if len(raw) > 3 else {}
    code = int(status) if str(status).strip().isdecimal() else None
    failed = (
        code >= 500
        if code is not None
        else str(status).strip().lower() in {"error", "err", "fail", "failed"}
    )
    return Step(
        service=service,
        operation=str(operation),
        is_error=failed or attrs.get("error") is True,
        self_ms=number(attrs.get("self_ms")),
        lost_ms=number(attrs.get("lost_from_caller_ms")),
    )


# ------------------------------------------------------------------ the evidence


class Evidence:
    def __init__(
        self,
        items: Iterable[Any],
        coverage: Mapping[str, Any] | None = None,
        data_gaps: Iterable[Any] | None = None,
        until: datetime | None = None,
    ) -> None:
        """`until`: the end of the investigation's window, when it is known."""
        read = [i for raw in items if (i := _item(raw)) is not None]
        self.items = sorted(read, key=lambda i: i.id)
        self._coverage = mapping(coverage)
        gaps = data_gaps if isinstance(data_gaps, (list, tuple)) else ()
        self._gaps = {g for g in gaps if isinstance(g, str)}
        self.requests = [r for i in self.items if (r := self._request(i)) is not None]
        self._until = moment(until)
        self._trouble: datetime | None = None  # read by metric(), so set after it
        self._trouble = self._first_trouble()

    def of(self, kind: str, service: str | None = None) -> list[Item]:
        return [
            i
            for i in self.items
            if i.type == kind and (service is None or i.service == service)
        ]

    # -------------------------------------------------------------- what we had

    def covers(self, kind: str, service: str) -> bool:
        """Whether an absent item means "not in the stored evidence" rather than "no
        data". `kind` is logs, traces or events."""
        state = mapping(self._coverage.get(service)).get(kind)
        if state is not None:
            return state == "available"
        if kind == "traces":
            return any(r.reaches([service]) for r in self.requests)
        return bool(self.of("log_cluster" if kind == "logs" else "k8s_event", service))

    @property
    def logs_capped(self) -> bool:
        return any(g.startswith("error log lines capped") for g in self._gaps)

    def _gap(self, source: str) -> bool:
        return any(g.startswith(f"{source}: ") for g in self._gaps)

    @property
    def knows_changes(self) -> bool:
        """The change watcher was running: it recorded something."""
        return bool(self.of("change")) and not self._gap("changes")

    @property
    def knows_versions(self) -> bool:
        return not any(
            g.startswith("prometheus: ") and "version" in g for g in self._gaps
        )

    def knows_pod_status(self, service: str) -> bool:
        """Pod status came with the time-lost figures; older investigations have
        neither."""
        newer = (
            any(_TIME_LOST in i.text for i in self.of("metric"))
            or any(i.data.get("source") == "pod_status" for i in self.of("k8s_event"))
            or any(s.lost_ms is not None for r in self.requests for s in r.steps)
        )
        return newer and self.covers("events", service) and not self._gap("kubernetes")

    # -------------------------------------------------------------- topology

    def callers(self, service: str) -> list[str]:
        return sorted({e.caller for e in static_edges() if e.callee == service})

    def database_clients(self, service: str) -> list[str]:
        """Whose logs, metrics and requests speak about the database: a database is
        only seen through its callers."""
        return self.callers(service) if service in DATASTORES else [service]

    def databases_of(self, service: str) -> list[str]:
        if service in DATASTORES:
            return [service]
        called = {e.callee for e in static_edges() if e.caller == service}
        return sorted(called & DATASTORES)

    # -------------------------------------------------------------- metrics

    def _covers_trouble(self, item: Item) -> bool:
        """The series runs to the end of the incident, and for long enough after the
        trouble began that a change could show."""
        if item.ended is None:
            return False
        ends = [i.ended for i in self.items if i.ended is not None]
        end = max([*ends, self._until] if self._until else ends)
        needed = (rca_config.CONSECUTIVE_POINTS - 1) * rca_config.GRID_STEP
        began = self._trouble
        return end - item.ended <= 2 * SLACK and (
            began is None or item.ended - began >= needed
        )

    def metric(self, service: str, signal: str) -> Metric | None:
        for item in self.of("metric", service):
            if _TIME_LOST in item.text or signal not in item.text.lower():
                continue
            if (z := number(item.data.get("z"))) is None:
                continue
            points = item.data.get("points")
            pairs = points if isinstance(points, (list, tuple)) else ()
            values = [
                (_minute(p[0], item.ended), number(p[1]))
                for p in pairs
                if isinstance(p, (list, tuple)) and p[1:]
            ]
            return Metric(
                id=item.id,
                z=z,
                onset=moment(item.data.get("onset")),
                baseline_mean=number(mapping(item.data.get("baseline")).get("mean")),
                window_mean=number(mapping(item.data.get("window")).get("mean")),
                points=tuple((at, v) for at, v in values if v is not None),
                complete=self._covers_trouble(item),
            )
        return None

    def call_time(self, service: str) -> CallTime | None:
        for item in self.of("metric", service):
            if _TIME_LOST not in item.text:
                continue
            before = mapping(item.data.get("baseline"))
            during = mapping(item.data.get("window"))
            lost = number(before.get("median")), number(during.get("median"))
            counts = number(before.get("samples")), number(during.get("samples"))
            if None in lost or None in counts or min(counts) < MIN_GAP_SAMPLES:
                continue
            own = _OWN_WORK.search(item.text)
            return CallTime(
                id=item.id,
                lost_before=lost[0],
                lost_during=lost[1],
                own_before=float(own[1]) if own else None,
                own_during=float(own[2]) if own else None,
            )
        return None

    # -------------------------------------------------------------- requests

    def _request(self, item: Item) -> Request | None:
        spans = item.data.get("spans")
        if item.type != "trace" or not isinstance(spans, (list, tuple)):
            return None
        steps = tuple(s for raw in spans if (s := _step(raw)) is not None)
        if not steps:
            return None
        return Request(item.id, text_of(item.data.get("kind")), steps)

    def failed(self, through: Iterable[str]) -> list[Request]:
        """Failed requests that pass through one of the services."""
        wanted = list(through)
        return [
            r
            for r in self.requests
            if r.kind == "error" and r.failed_at is not None and r.reaches(wanted)
        ]

    def slow(self, through: Iterable[str]) -> list[Request]:
        wanted = list(through)
        return [r for r in self.requests if r.kind == "slow" and r.reaches(wanted)]

    # -------------------------------------------------------------- logs, containers

    def logs(self, service: str) -> list[Item]:
        """Log messages seen during the incident, not only before it."""
        return [
            i
            for i in self.of("log_cluster", service)
            if (number(i.data.get("count_window")) or 0) > 0
        ]

    def new_logs(self, service: str) -> list[Item]:
        return [
            i
            for i in self.logs(service)
            if i.data.get("is_new") is True
            and (number(i.data.get("count_window")) or 0) >= MIN_LOG_LINES
        ]

    @staticmethod
    def event_text(item: Item) -> str:
        parts = (
            item.text.split(" on ", 1)[0],
            text_of(item.data.get("first_message")),
            text_of(item.data.get("last_message")),
        )
        return " ".join(parts)

    def container_records(self, service: str) -> list[Item]:
        """Kubernetes records of the service, without those that ended more than 15
        minutes before the trouble: they belong to something else. One without a time
        counts."""
        trouble = self.trouble_start(service)

        def too_old(i: Item) -> bool:
            last = moment(i.data.get("last_at")) or i.at
            return (
                trouble is not None
                and last is not None
                and trouble - last > TRIGGER_WINDOW + SLACK
            )

        return [i for i in self.of("k8s_event", service) if not too_old(i)]

    def events(self, service: str, pattern: re.Pattern[str]) -> list[Item]:
        return [
            i
            for i in self.container_records(service)
            if pattern.search(self.event_text(i))
        ]

    def stops(self, service: str) -> list[tuple[Item, str, float | None]]:
        """Recorded container stops: item, reason, exit code."""
        out = []
        for i in self.container_records(service):
            said = _STOPPED.search(text_of(i.data.get("last_message")))
            if said:
                out.append((i, said[1], number(i.data.get("exit_code"))))
        return out

    # -------------------------------------------------------------- time

    def trouble_start(self, service: str) -> datetime | None:
        """When this service got worse; without an onset of its own, when the first
        service did. New log messages date it only when no metric does: a stray one can
        be older than the trouble."""

        return min(self.trouble_onsets(service), default=None)

    def trouble_onsets(self, service: str) -> list[datetime]:
        """Every onset of the service itself, else the first one in the shop."""
        own = self._measured(service) or self._logged(service)
        return own or [t for t in [self._first_trouble()] if t is not None]

    def _first_trouble(self) -> datetime | None:
        times = [t for s in SERVICES for t in self._measured(s)]
        times = times or [t for s in SERVICES for t in self._logged(s)]
        return min(times, default=None)

    def _measured(self, service: str) -> list[datetime]:
        found = [self.metric(service, s) for s in (ERRORS, LATENCY)]
        return [m.onset for m in found if m is not None and m.rose]

    def _logged(self, service: str) -> list[datetime]:
        seen = [moment(i.data.get("first_seen")) for i in self.new_logs(service)]
        return [t for t in seen if t is not None]


# A change can be the trigger 0 to 15 minutes before the trouble (prompt rule 3).
TRIGGER_WINDOW = timedelta(minutes=15)
SLACK = rca_config.GRID_STEP  # metric onsets are cut to the minute


def fits_before(change: datetime, trouble: datetime) -> bool:
    return -SLACK <= trouble - change <= TRIGGER_WINDOW
