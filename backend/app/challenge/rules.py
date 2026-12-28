"""The expected signs of each cause. docs/challenge.md gives every sign and its reason;
change it there first.

A rule reads one Evidence and returns a Finding. "found" and "speaks_against" always
carry evidence IDs and missing data is always "no_data" (Finding checks both). No rule
names a service or a version.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from types import MappingProxyType
from typing import Final

from app.ai.verifier import (
    CONFIG_LOG_KEYWORDS,
    DB_CONNECTION_LOG_KEYWORDS,
    DB_WORDS,
    SLOW_QUERY_LOG_KEYWORDS,
    UNREACHABLE_LOG_KEYWORDS,
    VERSION_ERROR_FACTOR,
    VERSION_ERROR_ZERO,
    VERSION_MIN_REQUESTS,
)
from app.challenge.evidence import (
    DATASTORES,
    ERRORS,
    LATENCY,
    MIN_LOG_LINES,
    SLACK,
    TRAFFIC,
    Evidence,
    Item,
    Metric,
    Request,
    fits_before,
    mapping,
    moment,
    number,
    text_of,
)
from app.challenge.schemas import SignState
from app.rca import config as rca_config
from app.telemetry.models import SERVICES
from app.telemetry.probe import HTTP_SERVICES

UNREACHABLE: Final = (
    *UNREACHABLE_LOG_KEYWORDS,
    "unreachable",
    "could not connect",
    "connection error",
    "connection failed",
    "connection reset",
)
# How the client step of an HTTP call is named; any other step is work of its own.
OUTGOING_CALL = re.compile(
    r"(?:HTTP )?(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)", re.IGNORECASE
)
TIMED_OUT: Final = ("timeout", "timed out", "deadline exceeded")
NO_DB_CONNECTION: Final = (*DB_CONNECTION_LOG_KEYWORDS, *UNREACHABLE)
OUT_OF_MEMORY = re.compile(r"OOMKill", re.IGNORECASE)
CRASH_LOOP = re.compile(
    r"CrashLoopBackOff|back-?off restarting|will be restarted", re.IGNORECASE
)
PROBE_FAILED = re.compile(r"unhealthy|probe failed", re.IGNORECASE)
NOT_RUNNING = re.compile(
    r"FailedScheduling|Evicted|ImagePullBackOff|ErrImagePull", re.IGNORECASE
)
# "." for the name after "env.".
DB_SETTING = re.compile(r"pool|database|(?:^|[_.])db(?:_|$)", re.IGNORECASE)
# SIGKILL (by the memory limit or by a failed probe), a clean end, a requested stop.
NO_OWN_ERROR: Final = (None, 137, 0, 143)
STOPPED_SHARE = 0.1  # of the usual traffic: "stopped arriving"
SERVED_SHARE = 0.5


@dataclass(frozen=True)
class Finding:
    state: SignState
    detail: str
    ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.state in ("found", "speaks_against") and not self.ids:
            raise ValueError(f"{self.state} needs evidence IDs")
        if self.state == "no_data" and self.ids:
            raise ValueError("no_data has no evidence IDs")


@dataclass(frozen=True)
class Sign:
    """`text` and `why` may use {service}."""

    key: str
    text: str
    why: str
    check: Callable[[Evidence, str], Finding]


def _ids(found: Iterable[Item | Request | Metric]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(x.id for x in found))


def found(detail: str, items: Iterable[Item | Request | Metric]) -> Finding:
    return Finding("found", detail, _ids(items))


def against(detail: str, items: Iterable[Item | Request | Metric]) -> Finding:
    return Finding("speaks_against", detail, _ids(items))


def not_seen(detail: str, items: Iterable[Item | Request | Metric] = ()) -> Finding:
    return Finding("not_seen", detail, _ids(items))


def no_data(detail: str) -> Finding:
    return Finding("no_data", detail)


def absent(known: bool, not_stored: str, missing: str) -> Finding:
    return not_seen(not_stored) if known else no_data(missing)


def _has(text: str, words: Iterable[str]) -> bool:
    return any(
        re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", text, re.IGNORECASE)
        for w in words
    )


def _reported(logs: list[Item], detail: str) -> Finding:
    """An error log sign: a few stray lines, as every restart leaves, are no sign."""
    lines = _line_count(logs)
    if lines >= MIN_LOG_LINES:
        return found(detail, logs)
    return not_seen(
        f"Only {lines} such log {'line is' if lines == 1 else 'lines are'} stored: too "
        "few to count.",
        logs,
    )


def _ends_early(name: str, service: str) -> str:
    return f"The stored {name} of {service} covers too little of the incident to tell."


def _unclear(name: str, services: Iterable[str], metrics: Iterable[Metric]) -> Finding:
    metrics = list(metrics)
    if any(m.brief for m in metrics):
        what = "was abnormal for a moment only, too short to count as a change"
    else:
        what = "moved, but not clearly up"
    return not_seen(f"The {name} of {_names(services)} {what}.", metrics)


def _names(services: Iterable[str]) -> str:
    return " and ".join(services)


# ------------------------------------------------------------------ changes


def _new_image(item: Item) -> bool:
    old, new = item.data.get("from"), item.data.get("to")
    return item.data.get("kind") == "rollout" and new is not None and old != new


def _env_change(item: Item) -> bool:
    """A Deployment that kept its image and changed an env variable ("env.NAME")."""
    data = item.data
    return (
        data.get("kind") == "rollout"
        and data.get("from") == data.get("to")
        and any(str(k).startswith("env.") for k in mapping(data.get("keys")))
    )


def _setting(item: Item) -> bool:
    return item.data.get("kind") == "configmap" or _env_change(item)


def _changes(
    ev: Evidence, service: str, wanted: Callable[[Item], bool]
) -> tuple[list[Item], list[Item], list[Item]]:
    """Changes of that kind: those that fit before the trouble, those after it began,
    and all."""
    every = [c for c in ev.of("change", service) if wanted(c) and c.at is not None]
    onsets = ev.trouble_onsets(service)
    if not onsets:
        return [], [], every
    fitting = [c for c in every if fits_before(c.at, min(onsets))]
    # After every onset: a weak first one can be a blip before the real trouble.
    return fitting, [c for c in every if c.at > max(onsets) + SLACK], every


def _change_before(
    what: str, wanted: Callable[[Item], bool]
) -> Callable[[Evidence, str], Finding]:
    def check(ev: Evidence, service: str) -> Finding:
        fitting, after, every = _changes(ev, service, wanted)
        if fitting:
            return found(
                f"A {what} of {service} is on record, shortly before the trouble began.",
                fitting,
            )
        if every and ev.trouble_start(service) is None:
            if all(ev.metric(service, s) for s in (ERRORS, LATENCY)):
                return not_seen(
                    f"A {what} of {service} is on record, but no trouble after it.",
                    every,
                )
            return no_data(
                f"A {what} of {service} is on record, but the stored evidence does not "
                "say when the trouble began."
            )
        if every and len(after) == len(every):
            return against(
                f"A {what} of {service} is on record, but only after the trouble began.",
                after,
            )
        if every:
            return not_seen(
                f"A {what} of {service} is on record, but not in the 15 minutes before "
                "the first sign of trouble.",
                every,
            )
        return absent(
            ev.knows_changes,
            f"No {what} of {service} is in the stored evidence.",
            "No change of any service was recorded, so we cannot tell whether changes "
            "were being watched.",
        )

    return check


def _worse_after(
    what: str, wanted: Callable[[Item], bool]
) -> Callable[[Evidence, str], Finding]:
    def check(ev: Evidence, service: str) -> Finding:
        metrics = [ev.metric(service, s) for s in (ERRORS, LATENCY)]
        stored = [m for m in metrics if m is not None]
        rose = [m for m in stored if m.rose]
        if not rose:
            if len(stored) < len(metrics):
                return no_data(
                    f"The error share and response time of {service} are not both "
                    "stored."
                )
            if not all(m.complete for m in stored):
                return no_data(_ends_early("error share or response time", service))
            if not all(m.calm for m in stored):
                return _unclear("error share or response time", [service], stored)
            return against(
                f"The error share and response time of {service} stayed normal.", stored
            )
        changes = [
            c for c in ev.of("change", service) if wanted(c) and c.at is not None
        ]
        first = min(rose, key=lambda m: m.onset)  # later it was already in trouble
        if fitting := [c for c in changes if fits_before(c.at, first.onset)]:
            return found(
                f"{service} got worse within 15 minutes after the {what}.",
                [*fitting, first],
            )
        if changes:
            return not_seen(
                f"{service} got worse, but not in the 15 minutes after the {what}.",
                [*changes, *rose],
            )
        return absent(
            ev.knows_changes,
            f"{service} got worse, but no {what} is in the stored evidence.",
            f"{service} got worse, but no change of any service was recorded, so there "
            "is nothing to compare with.",
        )

    return check


def _errors_on_new_version(ev: Evidence, service: str) -> Finding:
    _, after, rollouts = _changes(ev, service, _new_image)
    splits = ev.of("version_split", service)
    if not splits:
        return absent(
            not rollouts
            and ev.knows_versions
            and ev.metric(service, TRAFFIC) is not None,
            f"No second version of {service} is in the stored evidence.",
            f"No comparison of two versions of {service} is stored.",
        )
    split = splits[0]
    sides = {}
    for version, stats in split.data.items():
        requests = number(mapping(stats).get("requests"))
        ratio = number(mapping(stats).get("ratio_5xx"))
        if requests is not None and ratio is not None:
            sides[version] = (requests, ratio)
    # A rollout after all the trouble is likely a rollback: not the version in question.
    releases = [c for c in rollouts if c not in after]
    latest = max(releases, key=lambda c: c.at, default=None)
    image = text_of(latest.data.get("to")) if latest else ""
    new = next(
        (
            v
            for v in sorted(sides, key=len, reverse=True)
            if image == v or re.search(rf"[-:v]{re.escape(v)}$", image)
        ),
        None,
    )
    if new is None:
        return no_data(f"We cannot tell which version of {service} is the new one.")
    requests, ratio = sides.pop(new)
    old_requests = sum(r for r, _ in sides.values())
    if min(requests, old_requests) < VERSION_MIN_REQUESTS:
        return no_data("Too few requests to compare the old and the new version.")
    old_ratio = sum(r * e for r, e in sides.values()) / old_requests
    if ratio > VERSION_ERROR_ZERO and (
        old_ratio <= VERSION_ERROR_ZERO or ratio >= VERSION_ERROR_FACTOR * old_ratio
    ):
        worse = (
            f"Requests fail far more often on the new version of {service} than on the "
            "old one"
        )
        passing = ev.failed([service])
        if len(passing) >= rca_config.MIN_ERROR_TRACES and not any(
            _fails_in(ev, r, service) for r in passing
        ):
            return not_seen(
                f"{worse}, but the stored failed requests fail at something it calls. "
                "The old version may have served only before the trouble.",
                [split, *passing],
            )
        return found(f"{worse}.", [split])
    detail = f"The new version of {service} does not fail more often than the old one."
    errors, latency = ev.metric(service, ERRORS), ev.metric(service, LATENCY)
    failing = errors is not None and errors.rose
    if not failing and (latency is None or latency.rose):
        # The comparison knows errors only: a new version can be slow without failing.
        return not_seen(
            f"{detail} How fast each version answers is not recorded.", [split]
        )
    return against(detail, [split])


def _config_logs(ev: Evidence, service: str) -> Finding:
    said = [i for i in ev.logs(service) if _has(i.text, CONFIG_LOG_KEYWORDS)]
    sick = _sick_callees(ev, service)
    logs = [
        i
        for i in said
        if not (_has(i.text, TIMED_OUT) and _speaks_about(i.text, service) in sick)
    ]
    if said and not logs:
        return not_seen(
            f"Error logs of {service} mention a time limit only for calls to "
            f"{_names(sorted(sick))}, which became slower or cannot be reached.",
            said,
        )
    if logs:
        return _reported(
            logs, f"Error logs of {service} mention a setting or a time limit."
        )
    return absent(
        ev.covers("logs", service),
        f"No stored error log of {service} mentions a setting or a time limit.",
        f"We have no complete error logs of {service}.",
    )


# ------------------------------------------------------------------ shared signs


def _unanswered_call(r: Request) -> bool:
    """It ends with an outgoing call: a service's own step, then a step of the same
    service that nothing answered."""
    last = r.steps[-1]
    return (
        r.failed_at is last
        and len(r.steps) > 1
        and r.steps[-2].service == last.service
        and OUTGOING_CALL.fullmatch(last.operation.strip()) is not None
    )


def _own_database_step(ev: Evidence, service: str) -> bool:
    """A sick database hurts all who use it. If the others are known to be calm, the
    failing step is this service's own."""
    others = {c for d in ev.databases_of(service) for c in ev.callers(d)} - {service}
    metrics = [ev.metric(c, s) for c in others for s in (ERRORS, LATENCY)]
    return bool(metrics) and all(m is not None and m.calm for m in metrics)


def _fails_in(ev: Evidence, r: Request, service: str) -> bool:
    """In the service itself, not in its call to another service or a sick database."""
    step = r.failed_at
    if step.service != service or _unanswered_call(r):
        return False
    return not step.is_db or _own_database_step(ev, service)


def _line_count(logs: Iterable[Item]) -> int:
    return sum(int(number(i.data.get("count_window")) or 0) for i in logs)


def _slower(ev: Evidence, service: str) -> bool:
    """Per call when that is stored: a p95 can move without a call taking longer."""
    if calls := ev.call_time(service):
        return bool(calls.own_rose or calls.lost_rose)
    latency = ev.metric(service, LATENCY)
    return latency is not None and latency.rose


def _complaints(ev: Evidence, service: str, other: str, words: tuple) -> list[Item]:
    return [
        i
        for i in ev.logs(service)
        if _has(i.text, words) and _speaks_about(i.text, service) == other
    ]


def _waits_for(ev: Evidence, service: str) -> tuple[str, list[Item]] | None:
    """A service that became slower and that most error logs of this one say it cannot
    reach or waits too long for."""
    total = _line_count(ev.logs(service))
    for other in SERVICES:
        logs = _complaints(ev, service, other, (*UNREACHABLE, *TIMED_OUT))
        lines = _line_count(logs)
        if lines >= MIN_LOG_LINES and 2 * lines >= total and _slower(ev, other):
            return other, logs
    return None


def _sick_callees(ev: Evidence, service: str) -> set[str]:
    """Services whose slowness or absence explains this service's timeouts."""
    return {
        other
        for other in SERVICES
        if other != service
        and (
            _slower(ev, other)
            or _line_count(_complaints(ev, service, other, UNREACHABLE))
            >= MIN_LOG_LINES
        )
    }


def _starts_here(ev: Evidence, service: str) -> Finding:
    passing = ev.failed([service])
    here = [r for r in passing if _fails_in(ev, r, service)]
    deeper = [r for r in passing if r.failed_at.service != service]
    calls = ev.call_time(service)
    waits = _waits_for(ev, service) if here else None
    if waits and not (calls and calls.own_rose):
        other, logs = waits
        return not_seen(
            f"Failed requests end in {service}, but its error logs say that it waits for "
            f"{other}, which became slower.",
            [*here, *logs],
        )
    if here and 2 * len(here) >= len(passing):
        return found(
            f"In {len(here)} of {len(passing)} stored failed requests through "
            f"{service}, the deepest error is in {service}.",
            here,
        )
    if calls and calls.own_rose:
        return found(f"The own work of {service} became slower.", [calls])
    if len(passing) >= rca_config.MIN_ERROR_TRACES and len(deeper) == len(passing):
        return against(
            f"All {len(passing)} stored failed requests through {service} fail deeper, "
            "in another service.",
            passing,
        )
    if passing:
        return not_seen(
            f"{len(here)} of {len(passing)} stored failed requests through "
            f"{service} have their deepest error in it; the rest fail deeper, or at a "
            f"call that {service} makes.",
            passing,
        )
    return absent(
        ev.covers("traces", service),
        f"No failed request through {service} is in the stored evidence.",
        f"We have no complete request records for {service}.",
    )


def _reported_by_name(text: str, speaker: str | None) -> list[tuple[int, str]]:
    """Services named as such: "b: refused" or "calling b". Some names are also plain
    words of the shop."""
    return [
        (m.start(), s)
        for s in SERVICES
        if s != speaker
        for m in re.finditer(
            rf"(?:^|[:'\"]\s*){re.escape(s)}\s*:|\bcalling {re.escape(s)}(?![a-z])",
            text,
            re.IGNORECASE,
        )
    ]


def _speaks_about(text: str, speaker: str | None) -> str | None:
    """A message can pass on another one ("a failed: b: timeout calling c"): the service
    named last is the one the failing call was for."""
    named = _reported_by_name(text, speaker) or [
        (m.start(), s)
        for s in SERVICES
        if s != speaker
        for m in re.finditer(rf"(?<![a-z]){re.escape(s)}(?![a-z])", text, re.IGNORECASE)
    ]
    return max(named)[1] if named else None


def _callers_lose_contact(ev: Evidence, service: str) -> Finding:
    callers = ev.callers(service)
    if not callers:
        return no_data(f"No service in the shop calls {service}.")
    logs = [
        i
        for c in callers
        for i in ev.logs(c)
        if _has(i.text, UNREACHABLE) and _speaks_about(i.text, c) == service
    ]
    if logs:
        who = _names(sorted({i.service for i in logs}))
        return _reported(
            logs, f"Error logs of {who} say that {service} cannot be reached."
        )
    return absent(
        all(ev.covers("logs", c) for c in callers),
        f"No stored error log of {_names(callers)} says that {service} cannot be "
        "reached.",
        f"The error logs of {_names(callers)} are not complete.",
    )


def _restarted(ev: Evidence, service: str) -> Finding:
    records = [
        i
        for i in ev.container_records(service)
        if CRASH_LOOP.search(ev.event_text(i))
        # The count covers the pod's whole life, so it needs a time (prompt rule 18).
        or (i.data.get("last_at") and (number(i.data.get("restart_count")) or 0) > 0)
    ]
    if records:
        return found(f"Kubernetes recorded restarts of {service}.", records)
    return absent(
        ev.covers("events", service),
        f"No restart of {service} near the trouble is in the stored evidence.",
        f"We have no Kubernetes records for {service}.",
    )


def _metric_rose(signal: str, name: str) -> Callable[[Evidence, str], Finding]:
    def check(ev: Evidence, service: str) -> Finding:
        m = ev.metric(service, signal)
        if m is None:
            return no_data(f"The {name} of {service} is not stored.")
        if m.rose:
            return found(f"The {name} of {service} rose.", [m])
        if not m.complete:
            return no_data(_ends_early(name, service))
        if not m.calm:
            return _unclear(name, [service], [m])
        return against(f"The {name} of {service} did not rise.", [m])

    return check


def _never_collected(signal: str, name: str) -> Callable[[Evidence, str], Finding]:
    rose = _metric_rose(signal, name)

    def check(ev: Evidence, service: str) -> Finding:
        if ev.metric(service, signal) is None:
            return no_data(f"RootTrace does not collect the {name} of services.")
        return rose(ev, service)

    return check


def _any_rose(ev: Evidence, services: Iterable[str], signal: str, name: str) -> Finding:
    services = list(services)
    if not services:
        return no_data("No service in the shop calls it.")
    stored = {s: m for s in services if (m := ev.metric(s, signal)) is not None}
    if rose := {s: m for s, m in stored.items() if m.rose}:
        return found(f"The {name} of {_names(rose)} rose.", rose.values())
    if len(stored) < len(services):
        return no_data(f"The {name} of {_names(services)} is not completely stored.")
    if early := [s for s, m in stored.items() if not m.complete]:
        return no_data(_ends_early(name, _names(early)))
    if not all(m.calm for m in stored.values()):
        return _unclear(name, services, stored.values())
    return against(f"The {name} of {_names(services)} did not rise.", stored.values())


# ------------------------------------------------------------------ memory, crashes


def _out_of_memory(ev: Evidence, service: str) -> Finding:
    if killed := ev.events(service, OUT_OF_MEMORY):
        return found(
            f"Kubernetes stopped a container of {service} for using too much memory.",
            killed,
        )
    other = [i for i, _, code in ev.stops(service) if code not in NO_OWN_ERROR]
    if other:
        return against(
            f"A container of {service} stopped, and the recorded reason is not memory.",
            other,
        )
    return absent(
        ev.knows_pod_status(service),
        f"No stop of {service} for lack of memory near the trouble is in the stored evidence.",
        f"Why containers of {service} stopped was not collected.",
    )


def _other_stop_reason(ev: Evidence, service: str) -> Finding:
    if killed := ev.events(service, OUT_OF_MEMORY):
        return against(f"A container of {service} ran out of memory.", killed)
    stops = [
        i
        for i, reason, code in ev.stops(service)
        if code not in NO_OWN_ERROR and reason != "unknown"
    ]
    rollouts, _, _ = _changes(ev, service, _new_image)
    failing = stops or ev.events(service, CRASH_LOOP)
    if failing and rollouts:
        return against(
            f"A new version of {service} went out shortly before the trouble began.",
            rollouts,
        )
    if stops:
        return found(
            f"A container of {service} stopped with an error of its own, not for lack "
            "of memory.",
            stops,
        )
    return absent(
        ev.knows_pod_status(service),
        f"No reason for a stop of {service} near the trouble is in the stored evidence.",
        f"Why containers of {service} stopped was not collected.",
    )


def _probes_failed(ev: Evidence, service: str) -> Finding:
    grace = rca_config.PROBE_STARTUP_GRACE
    # A ConfigMap edit starts no pod. An env change in a Deployment does.
    starts = [
        c.at
        for c in ev.of("change", service)
        if c.at is not None and c.data.get("kind") != "configmap"
    ]

    def ended(i: Item) -> datetime | None:
        return moment(i.data.get("last_at")) or i.at

    # Judged by its last failure: Kubernetes adds up a pod's failures over its life, and
    # a pod that a rollout starts or stops fails its probes for a moment.
    failed = [
        i
        for i in ev.events(service, PROBE_FAILED)
        if (at := ended(i)) is None
        or not any(s - SLACK <= at <= s + grace for s in starts)
    ]
    if failed:
        return found(f"Health probes of {service} failed.", failed)
    return absent(
        ev.covers("events", service),
        f"No failed health probe of {service} near the trouble is in the stored evidence.",
        f"We have no Kubernetes records for {service}.",
    )


# ------------------------------------------------------------------ slow work, connection


def _own_work_slower(ev: Evidence, service: str) -> Finding:
    calls = ev.call_time(service)
    if calls is None or calls.own_rose is None:
        return no_data(f"The own work of {service} per call is not stored.")
    spoken = (
        f"{calls.own_before:.0f} ms per call before, {calls.own_during:.0f} ms during"
    )
    if calls.own_rose:
        return found(f"The own work of {service} became slower: {spoken}.", [calls])
    return against(
        f"The own work of {service} did not become clearly slower: {spoken}.", [calls]
    )


def _largest_part(ev: Evidence, service: str) -> Finding:
    passing = [r for r in ev.slow([service]) if r.slowest is not None]
    here = [r for r in passing if r.slowest.service == service and not r.slowest.is_db]
    if here and 2 * len(here) >= len(passing):
        return found(
            f"In {len(here)} of {len(passing)} stored slow requests, most time is "
            f"spent in {service} itself.",
            here,
        )
    if passing and not here:
        return not_seen(
            f"In none of the {len(passing)} stored slow requests through {service} is "
            "most time spent in it.",
            passing,
        )
    if passing:
        return not_seen(
            f"Only {len(here)} of {len(passing)} stored slow requests spend most time "
            f"in {service}.",
            passing,
        )
    return absent(
        ev.covers("traces", service),
        f"No slow request through {service} is in the stored evidence.",
        f"We have no complete request records for {service}.",
    )


def _time_lost(ev: Evidence, service: str) -> Finding:
    calls = ev.call_time(service)
    if calls is None:
        return no_data(
            f"The time lost on calls to {service} is not stored: too few calls, or an "
            "older investigation."
        )
    spoken = (
        f"{calls.lost_before:.0f} ms per call before, {calls.lost_during:.0f} ms during"
    )
    if calls.lost_rose:
        return found(
            f"Calls to {service} lose more time on the way: {spoken}.", [calls]
        )
    return against(
        f"Calls to {service} do not lose more time on the way: {spoken}.", [calls]
    )


def _fast_while_slow_calls(ev: Evidence, service: str) -> Finding:
    calls = ev.call_time(service)
    if calls is None or calls.own_rose is None:
        return no_data(f"The own work of {service} per call is not stored.")
    if calls.own_rose:
        return against(f"The own work of {service} became slower too.", [calls])
    if calls.lost_rose:
        return found(
            f"Calls to {service} got slower, but its own work stayed as fast.", [calls]
        )
    return not_seen(f"Calls to {service} did not get slower.", [calls])


def _callers_slower(ev: Evidence, service: str) -> Finding:
    return _any_rose(ev, ev.callers(service), LATENCY, "response time")


def _lost_in_requests(ev: Evidence, service: str) -> Finding:
    def lost(r: Request) -> float | None:
        # Below zero the caller had stopped waiting: that call says nothing.
        times = [
            s.lost_ms
            for s in r.steps
            if s.service == service and s.lost_ms is not None and s.lost_ms >= 0
        ]
        return max(times, default=None)

    known = [(r, ms) for r in ev.requests if (ms := lost(r)) is not None]
    if not known:
        return no_data(
            f"No stored request shows the time lost on the way to {service}."
        )
    floor = rca_config.SELF_TIME_MIN_ADDED_MS
    most = [
        r
        for r, ms in known
        if ms >= floor
        and ms > max((s.self_ms or 0.0 for s in r.steps), default=0.0)
        and ms >= max((s.lost_ms or 0.0 for s in r.steps), default=0.0)
    ]
    requests = [r for r, _ in known]
    if most and 2 * len(most) >= len(known):
        return found(
            f"In {len(most)} of {len(known)} stored requests that reach {service}, more "
            "time is lost on the way to it than in any service.",
            most,
        )
    if all(ms < floor for _, ms in known):
        return not_seen(
            f"The {len(known)} stored requests that reach {service} lose almost no time "
            "on the way to it.",
            requests,
        )
    return not_seen(
        f"Most stored requests that reach {service} do not lose most of their time on "
        "the way to it.",
        requests,
    )


# ------------------------------------------------------------------ unreachable


def _traffic_stopped(ev: Evidence, service: str) -> Finding:
    m = ev.metric(service, TRAFFIC)
    if m is None or not m.baseline_mean or m.window_mean is None:
        return no_data(f"The traffic of {service} is not stored.")
    began = min(
        (t for t in (ev.trouble_start(service), m.onset) if t is not None),
        default=None,
    )
    # z is the first direction only, so the points decide.
    low = [
        at
        for at, v in m.points
        if v <= STOPPED_SHARE * m.baseline_mean
        and at is not None
        and began is not None
        and at >= began - SLACK
    ]
    if any(b - a == rca_config.GRID_STEP for a, b in pairwise(low)):
        return found(f"Requests to {service} almost stopped arriving.", [m])
    if not m.complete:
        return no_data(_ends_early("traffic", service))
    if m.calm and m.window_mean >= SERVED_SHARE * m.baseline_mean:
        return against(f"{service} kept receiving requests during the incident.", [m])
    return not_seen(f"The traffic of {service} moved, but it is not seen to stop.", [m])


def _ends_before_reaching(ev: Evidence, service: str) -> Finding:
    callers = ev.callers(service)
    if not callers:
        return no_data(f"No service in the shop calls {service}.")

    def ends_at_caller(r: Request) -> bool:
        return _unanswered_call(r) and r.failed_at.service in callers

    passing = ev.failed([*callers, service])
    reached = [r for r in passing if r.reaches([service])]
    ended = [r for r in passing if r not in reached and ends_at_caller(r)]
    if ended and 2 * len(ended) >= len(passing):
        return found(
            f"{len(ended)} of {len(passing)} stored failed requests end at an unanswered "
            f"call of {_names(sorted({r.failed_at.service for r in ended}))}. The record "
            "does not name the service that was called.",
            ended,
        )
    if len(passing) >= rca_config.MIN_ERROR_TRACES and 2 * len(reached) >= len(passing):
        return against(
            f"{len(reached)} of {len(passing)} stored failed requests did reach {service}.",
            reached,
        )
    if reached:
        return not_seen(
            f"{len(reached)} of {len(passing)} stored failed requests did reach "
            f"{service}.",
            reached,
        )
    return absent(
        all(ev.covers("traces", c) for c in callers),
        f"No stored failed request ends on the way to {service}.",
        f"We have no complete request records for the callers of {service}.",
    )


def _scaled_to_zero(ev: Evidence, service: str) -> list[Item]:
    def target(c: Item) -> str:
        keys = mapping(c.data.get("keys"))
        value = mapping(keys.get("spec.replicas") or keys.get("replicas")).get("to")
        return str(value)

    trouble = ev.trouble_start(service)
    before = [
        c
        for c in ev.of("change", service)
        if c.data.get("kind") == "scale"
        and c.at is not None
        and trouble is not None
        and c.at <= trouble + SLACK
    ]
    # Only the last one counts: it may have been scaled up again.
    last = max(before, key=lambda c: c.at, default=None)
    if last is None or target(last) != "0" or not fits_before(last.at, trouble):
        return []
    return [last]


def _gone_records(ev: Evidence, service: str) -> list[Item]:
    probes = _probes_failed(ev, service)
    return [
        *_scaled_to_zero(ev, service),
        *ev.events(service, NOT_RUNNING),
        *(i for i in ev.of("k8s_event", service) if i.id in probes.ids),
    ]


def _why_gone(ev: Evidence, service: str) -> Finding:
    specific = [
        *ev.events(service, OUT_OF_MEMORY),
        *ev.events(service, CRASH_LOOP),
    ]
    if specific:
        return against(
            f"{service} ran out of memory or kept restarting: a more specific cause "
            "fits.",
            specific,
        )
    if gone := _gone_records(ev, service):
        return found(f"The records show why {service} was not running.", gone)
    return absent(
        ev.covers("events", service),
        f"No stored record explains why {service} would be gone.",
        f"We have no Kubernetes records for {service}.",
    )


# ------------------------------------------------------------------ database


def _db_logs(
    words: Iterable[str], topic: str, *, about_db: bool
) -> Callable[[Evidence, str], Finding]:
    def check(ev: Evidence, service: str) -> Finding:
        clients = ev.database_clients(service)
        logs = [
            i
            for c in clients
            for i in ev.logs(c)
            if _has(i.text, words)
            and (not about_db or _has(i.text, DB_WORDS))
            and all(s in DATASTORES for _, s in _reported_by_name(i.text, c))
        ]
        if logs:
            who = _names(sorted({i.service for i in logs}))
            return _reported(logs, f"Error logs of {who} report {topic}.")
        return absent(
            all(ev.covers("logs", c) for c in clients),
            f"No stored error log of {_names(clients)} reports {topic}.",
            f"The error logs of {_names(clients)} are not complete.",
        )

    return check


def _needs_database(
    check: Callable[[Evidence, str], Finding],
) -> Callable[[Evidence, str], Finding]:
    def checked(ev: Evidence, service: str) -> Finding:
        if not ev.databases_of(service):
            return no_data(f"{service} has no database that we know of.")
        return check(ev, service)

    return checked


_no_db_connection = _db_logs(
    NO_DB_CONNECTION, "that the database cannot be reached", about_db=True
)
_slow_query_logs = _db_logs(SLOW_QUERY_LOG_KEYWORDS, "a slow query", about_db=False)


def _fails_at_db(ev: Evidence, service: str) -> Finding:
    clients = ev.database_clients(service)
    passing = ev.failed(clients)
    at_db = [r for r in passing if r.failed_at.is_db and r.failed_at.service in clients]
    if at_db and 2 * len(at_db) >= len(passing):
        return found(
            f"{len(at_db)} of {len(passing)} stored failed requests fail at a database "
            "step.",
            at_db,
        )
    if len(passing) >= rca_config.MIN_ERROR_TRACES and all(
        r.failed_at.service not in clients for r in passing
    ):
        return against(
            f"All {len(passing)} stored failed requests through {_names(clients)} fail "
            "in another service.",
            passing,
        )
    return absent(
        bool(passing) or all(ev.covers("traces", c) for c in clients),
        "Few or no stored failed requests fail at a database step.",
        f"We have no complete request records for {_names(clients)}.",
    )


def _db_errors_rose(ev: Evidence, service: str) -> Finding:
    return _any_rose(ev, ev.database_clients(service), ERRORS, "error share")


def _db_slower(ev: Evidence, service: str) -> Finding:
    return _any_rose(ev, ev.database_clients(service), LATENCY, "response time")


def _why_no_connection(ev: Evidence, service: str) -> Finding:
    databases = ev.databases_of(service)
    records = [
        i
        for d in databases
        for i in (
            *_gone_records(ev, d),
            *ev.events(d, OUT_OF_MEMORY),
            *ev.events(d, CRASH_LOOP),
        )
    ]
    clients = ev.database_clients(service)
    settings = [
        c
        for s in sorted({*databases, *clients})
        for c in _changes(ev, s, _setting)[0]
        if any(DB_SETTING.search(str(k)) for k in mapping(c.data.get("keys")))
    ]
    if records or settings:
        return found(
            "The records show a problem of the database or a changed database setting.",
            [*records, *settings],
        )
    return absent(
        ev.knows_changes and all(ev.covers("events", d) for d in databases),
        "No stored record shows a stopped database or a changed database setting.",
        "We have no complete records of the database container and of changed settings.",
    )


def _time_in_db(ev: Evidence, service: str) -> Finding:
    clients = ev.database_clients(service)
    passing = [r for r in ev.slow(clients) if r.slowest is not None]
    at_db = [r for r in passing if r.slowest.is_db and r.slowest.service in clients]
    if at_db and 2 * len(at_db) >= len(passing):
        return found(
            f"{len(at_db)} of {len(passing)} stored slow requests spend most time in a "
            "database step.",
            at_db,
        )
    if passing and not at_db:
        return not_seen(
            f"None of the {len(passing)} stored slow requests through "
            f"{_names(clients)} spends most time in a database step.",
            passing,
        )
    return absent(
        bool(passing) or all(ev.covers("traces", c) for c in clients),
        "Few or no stored slow requests spend most time in a database step.",
        f"We have no complete request records for {_names(clients)}.",
    )


def _db_answers(ev: Evidence, service: str) -> Finding:
    lost = _no_db_connection(ev, service)
    if lost.state == "found":
        return Finding("speaks_against", lost.detail, lost.ids)
    clients = ev.database_clients(service)
    slower = [m for c in clients if (m := ev.metric(c, LATENCY)) is not None and m.rose]
    answered = [
        r
        for r in ev.requests
        if any(s.is_db and not s.is_error and s.service in clients for s in r.steps)
    ]
    if slower and answered:
        return found(
            "Responses got slower, and stored requests show the database answering.",
            [*slower, *answered],
        )
    return absent(
        all(ev.covers("traces", c) for c in clients),
        "No slower responses with an answering database are in the stored evidence.",
        f"We have no complete request records for {_names(clients)}.",
    )


# ------------------------------------------------------------------ nothing wrong


def _normal_everywhere(
    signal: str, name: str, abnormal: Callable[[Metric], bool], moved: str
) -> Callable[[Evidence, str], Finding]:
    def check(ev: Evidence, _service: str) -> Finding:
        stored = {
            s: m for s in HTTP_SERVICES if (m := ev.metric(s, signal)) is not None
        }
        if bad := {s: m for s, m in stored.items() if abnormal(m)}:
            return against(f"The {name} of {_names(bad)} {moved}.", bad.values())
        if len(stored) < len(HTTP_SERVICES):
            return no_data(f"The {name} is not stored for every service.")
        if early := [s for s, m in stored.items() if not m.complete]:
            return no_data(_ends_early(name, _names(early)))
        if not all(m.calm for m in stored.values()):
            return not_seen(f"The {name} moved somewhere.", stored.values())
        return found(f"The {name} stayed normal in every service.", stored.values())

    return check


def _quiet(ev: Evidence, _service: str) -> Finding:
    services = (*HTTP_SERVICES, *sorted(DATASTORES))
    logs = [i for s in services for i in ev.new_logs(s)]
    failing = [
        i
        for s in services
        for pattern in (OUT_OF_MEMORY, CRASH_LOOP, NOT_RUNNING)
        for i in ev.events(s, pattern)
    ]
    failing += [
        i
        for s in services
        for i in ev.of("k8s_event", s)
        if i.id in _probes_failed(ev, s).ids
    ]
    if logs or failing:
        return against(
            "There are new error messages or failing containers.", logs + failing
        )
    complete = all(
        ev.covers("logs", s) and ev.covers("events", s) for s in HTTP_SERVICES
    )
    messages = ev.of("log_cluster")
    if ev.logs_capped:
        return no_data(
            "Too many error logs to keep them all: a new one can be missing."
        )
    if complete and messages and not any(i.data.get("is_new") for i in messages):
        return found("All stored error messages were there before.", messages)
    return absent(
        complete,
        "No stored item shows this: error messages are few or absent.",
        "We do not have the logs and Kubernetes records of every service.",
    )


# ------------------------------------------------------------------ the signs


_STARTS_HERE = Sign(
    "trouble_starts_here",
    "The trouble starts in {service}, not in a service it calls",
    "A caller of a sick service also shows errors. The deepest error tells them apart.",
    _starts_here,
)
_CONTACT = Sign(
    "callers_lose_contact",
    "Services that call {service} report that they cannot reach it",
    "The callers are the first to notice when a service is gone.",
    _callers_lose_contact,
)
_RESTARTS = Sign(
    "container_restarted",
    "The container of {service} restarted",
    "Kubernetes starts a stopped container again and records it.",
    _restarted,
)

SIGNS: Final[Mapping[str, tuple[Sign, ...]]] = MappingProxyType(
    {
        "deployment_regression": (
            Sign(
                "new_version_before",
                "A new version of {service} went out shortly before the trouble",
                "Without a new version, a new version cannot be the cause.",
                _change_before("new version", _new_image),
            ),
            Sign(
                "errors_on_new_version",
                "Errors concentrate on the new version of {service}",
                "The old version still works, so only requests to the new one fail.",
                _errors_on_new_version,
            ),
            _STARTS_HERE,
            Sign(
                "worse_after_release",
                "{service} got worse right after the release",
                "A release of a service that stays healthy is harmless.",
                _worse_after("new version", _new_image),
            ),
        ),
        "config_error": (
            Sign(
                "setting_changed_before",
                "A setting of {service} changed shortly before the trouble",
                "A changed setting is the usual trigger.",
                _change_before("settings change", _setting),
            ),
            Sign(
                "logs_mention_setting",
                "Error logs of {service} mention a setting or a time limit",
                "Code complains about the value it was given.",
                _config_logs,
            ),
            _STARTS_HERE,
            Sign(
                "worse_after_setting",
                "{service} got worse right after the settings change",
                "A setting that harms nothing is not the cause.",
                _worse_after("settings change", _setting),
            ),
        ),
        "memory_exhaustion": (
            Sign(
                "out_of_memory",
                "A container of {service} was stopped for using too much memory",
                "Kubernetes records this reason when the memory limit is reached.",
                _out_of_memory,
            ),
            _RESTARTS,
            Sign(
                "memory_grew",
                "The memory use of {service} grew before that",
                "Memory has to fill up before it runs out.",
                _never_collected("memory", "memory use"),
            ),
            _CONTACT,
        ),
        "cpu_saturation": (
            Sign(
                "cpu_rose",
                "The CPU use of {service} rose",
                "This is what the cause means.",
                _never_collected("cpu", "CPU use"),
            ),
            Sign(
                "own_work_slower",
                "The own work of {service} became slower",
                "Waiting for CPU time stretches its own work, not its calls to others.",
                _own_work_slower,
            ),
            Sign(
                "responses_slower",
                "The response time of {service} rose",
                "Slower work means slower answers.",
                _metric_rose(LATENCY, "response time"),
            ),
            Sign(
                "largest_part_of_slow_requests",
                "Slow requests spend most of their time in {service} itself",
                "The time goes into its own work, not into what it calls.",
                _largest_part,
            ),
        ),
        "network_latency": (
            Sign(
                "time_lost_on_calls",
                "Calls to {service} lose more time on the way than before",
                "The time is spent between the caller and the service.",
                _time_lost,
            ),
            Sign(
                "fast_while_calls_slow",
                "The own work of {service} stays fast while calls to it get slower",
                "Otherwise the service is slow, not the connection.",
                _fast_while_slow_calls,
            ),
            Sign(
                "callers_slower",
                "Services that call {service} answer more slowly",
                "They wait for the slow connection.",
                _callers_slower,
            ),
            Sign(
                "requests_lose_time",
                "Single requests lose more time on the way to {service} than in any service",
                "The same loss should show in one request.",
                _lost_in_requests,
            ),
        ),
        "dependency_unavailable": (
            _CONTACT,
            Sign(
                "traffic_stopped",
                "Requests stop arriving at {service}",
                "If it cannot be reached at all, nothing gets through.",
                _traffic_stopped,
            ),
            Sign(
                "requests_end_before",
                "Failed requests end at a caller, without reaching {service}",
                "The call never arrives.",
                _ends_before_reaching,
            ),
            Sign(
                "reason_it_is_gone",
                "The records explain why {service} is gone",
                "It was stopped, not started or taken out of service, and no more "
                "specific cause fits.",
                _why_gone,
            ),
        ),
        "database_connectivity": (
            Sign(
                "no_database_connection",
                "Error logs say that the database cannot be reached",
                "The services that use the database notice it first.",
                _needs_database(_no_db_connection),
            ),
            Sign(
                "requests_fail_at_database",
                "Failed requests fail at a database step",
                "The connection to the database is what breaks.",
                _needs_database(_fails_at_db),
            ),
            Sign(
                "database_users_fail",
                "Requests that need the database fail more often",
                "Without a connection there is no answer.",
                _needs_database(_db_errors_rose),
            ),
            Sign(
                "reason_no_connection",
                "The records explain why connections are lost",
                "The database stopped, or a database setting changed.",
                _needs_database(_why_no_connection),
            ),
        ),
        "database_slow_query": (
            Sign(
                "slow_query_logs",
                "Error logs mention a slow query",
                "Databases and their clients report queries over the time limit.",
                _needs_database(_slow_query_logs),
            ),
            Sign(
                "time_in_database",
                "Slow requests spend most of their time in a database step",
                "The query is where the time goes.",
                _needs_database(_time_in_db),
            ),
            Sign(
                "database_users_slower",
                "Responses that need the database got slower",
                "They wait for the query.",
                _needs_database(_db_slower),
            ),
            Sign(
                "database_still_answers",
                "The database still answers while responses are slow",
                "If it did not answer at all, it would be a connection problem.",
                _needs_database(_db_answers),
            ),
        ),
        "pod_failure": (
            _RESTARTS,
            Sign(
                "no_other_reason_for_stop",
                "The container of {service} stopped for a reason other than memory or "
                "a new version",
                "Otherwise one of those more specific causes fits.",
                _other_stop_reason,
            ),
            Sign(
                "probes_failed",
                "The health probes of {service} failed",
                "Kubernetes checks from outside whether the container still works.",
                _probes_failed,
            ),
            _CONTACT,
        ),
        "no_clear_fault": (
            Sign(
                "errors_normal",
                "Error shares stay normal in the whole shop",
                "If nothing is wrong, no service fails more often than before.",
                _normal_everywhere(ERRORS, "error share", lambda m: m.rose, "rose"),
            ),
            Sign(
                "latency_normal",
                "Response times stay normal in the whole shop",
                "If nothing is wrong, no service gets slower.",
                _normal_everywhere(LATENCY, "response time", lambda m: m.rose, "rose"),
            ),
            Sign(
                "traffic_normal",
                "Traffic stays normal in the whole shop",
                "An outage also shows as missing requests.",
                _normal_everywhere(TRAFFIC, "traffic", lambda m: m.fell, "fell"),
            ),
            Sign(
                "nothing_new_reported",
                "No new error messages and no failing containers",
                "A fault usually leaves at least one of them.",
                _quiet,
            ),
        ),
        "unknown": (),
    }
)
