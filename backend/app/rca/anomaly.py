"""Robust z-scores, metric onsets and event onsets (blueprint: Anomaly).

z_t = (x_t - median(x_base)) / (1.4826 * MAD(x_base) + eps), 1-minute UTC grid,
baseline = the 30 min before the window start. Onset = first minute where |z| > 3
for 2 consecutive grid minutes; the reported onset is the first of the two.

Pure and order-independent: inputs are sorted before use, nothing reads the clock,
nothing raises on missing data (a status is returned instead).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from statistics import median

from app.rca import config
from app.rca.types import (
    ErrorEvent,
    OnsetResult,
    ServiceOnset,
    SignalInput,
)
from app.telemetry.errors import TelemetryMissing
from app.telemetry.models import Point

# A Point, or (at, value) where value may be None (a gap).
RawPoint = Point | tuple[datetime, float | None]
GridPoint = tuple[datetime, float]


def floor_minute(ts: datetime) -> datetime:
    """The UTC minute containing ts. Naive datetimes are refused."""
    if ts.tzinfo is None:
        raise ValueError("naive datetime: pass timezone-aware UTC times")
    return ts.astimezone(UTC).replace(second=0, microsecond=0)


def to_grid(points: Iterable[RawPoint]) -> list[GridPoint]:
    """Resample to a 1-minute UTC grid, sorted by minute.

    None and non-finite values are dropped (a gap is not zero, and stays a gap).
    Several points in one minute: the latest one wins; points are sorted by
    (at, value) first so the result does not depend on input order.
    """
    clean: list[tuple[datetime, float]] = []
    for p in points:
        at, value = (p.at, p.value) if isinstance(p, Point) else p
        if value is None or not math.isfinite(value):
            continue
        if at.tzinfo is None:
            raise ValueError("naive datetime: pass timezone-aware UTC times")
        clean.append((at.astimezone(UTC), value))
    grid: dict[datetime, float] = {}
    for at, value in sorted(clean):
        grid[floor_minute(at)] = value
    return sorted(grid.items())


def robust_z(
    points: Iterable[RawPoint], baseline: Iterable[RawPoint], eps: float
) -> list[GridPoint]:
    """(minute, z) for every grid point of `points`, against `baseline`.

    MAD 0 (flat baseline) divides by eps alone. Empty baseline: [] (no z exists).
    """
    base = [v for _, v in to_grid(baseline)]
    if not base:
        return []
    med = median(base)
    mad = median(abs(v - med) for v in base)
    denom = config.MAD_SCALE * mad + eps
    return [(t, (v - med) / denom) for t, v in to_grid(points)]


def _first_run(zs: Sequence[GridPoint]) -> GridPoint | None:
    """First point starting CONSECUTIVE_POINTS adjacent grid minutes above threshold."""
    n = config.CONSECUTIVE_POINTS
    for i in range(len(zs) - n + 1):
        run = zs[i : i + n]
        adjacent = all(
            run[k + 1][0] - run[k][0] == config.GRID_STEP for k in range(n - 1)
        )
        if adjacent and all(abs(z) > config.Z_THRESHOLD for _, z in run):
            return run[0]
    return None


def detect_onset(signal: SignalInput, window_start: datetime) -> OnsetResult:
    """Metric onset of one signal. Never raises on missing data."""
    head = {"service": signal.service, "signal": signal.signal}
    if isinstance(signal.series, TelemetryMissing):
        return OnsetResult(**head, status="missing", note=signal.series.reason)

    ws = floor_minute(window_start)
    grid = to_grid(signal.series.points)
    before = [g for g in grid if g[0] < ws]
    window = [g for g in grid if g[0] >= ws]
    if grid and not before:
        return OnsetResult(**head, status="series_starts_in_window")
    baseline = [g for g in before if g[0] >= ws - config.BASELINE]
    if len(baseline) < config.MIN_BASELINE_POINTS:
        return OnsetResult(
            **head,
            status="insufficient_baseline",
            note=f"{len(baseline)} baseline points",
        )
    if not window:
        return OnsetResult(**head, status="missing", note="no points in the window")

    zs = robust_z(window, baseline, config.EPS[signal.signal])
    peak = max(zs, key=lambda tz: (abs(tz[1]), -tz[0].timestamp()))
    hit = _first_run(zs)
    if hit is None:
        return OnsetResult(
            **head,
            status="no_anomaly",
            max_abs_z=abs(peak[1]),
            direction="up" if peak[1] > 0 else "down" if peak[1] < 0 else None,
        )
    return OnsetResult(
        **head,
        status="ok",
        onset_ts=hit[0],
        onset_source="metric",
        max_abs_z=abs(peak[1]),
        direction="up" if hit[1] > 0 else "down",
    )


def event_onset(
    events: Iterable[ErrorEvent],
    service: str,
    start: datetime | None = None,
    end: datetime | None = None,
) -> ErrorEvent | None:
    """First error event of `service` in [start, end] followed by at least
    EVENT_FOLLOWERS more of its errors within EVENT_FOLLOW_WINDOW.

    A stray error is skipped and the next candidate is tried. Followers are counted
    over all of the service's events, not only those inside [start, end].
    """
    own = sorted(
        (e for e in events if e.service == service), key=lambda e: (e.at, e.source)
    )
    for i, cand in enumerate(own):
        if start is not None and cand.at < start:
            continue
        if end is not None and cand.at > end:
            break
        limit = cand.at + config.EVENT_FOLLOW_WINDOW
        followers = 0
        for later in own[i + 1 :]:
            if later.at > limit:
                break
            followers += 1
        if followers >= config.EVENT_FOLLOWERS:
            return cand
    return None


_NO_BASELINE = ("series_starts_in_window", "insufficient_baseline", "missing")


def _refine(events: list[ErrorEvent], service: str, metric: datetime):
    """The service's event onset around a metric onset, or None."""
    return event_onset(
        events,
        service,
        metric - config.REFINE_BEFORE,
        metric + config.REFINE_AFTER,
    )


def _error_onset(
    results: Sequence[OnsetResult],
    events: list[ErrorEvent],
    service: str,
    window_start: datetime,
) -> datetime | None:
    """The onset of errors alone, by service_onset's rules applied to the error
    signal."""
    errors = [r for r in results if r.signal == "error_ratio_5xx"]
    metric = min((r.onset_ts for r in errors if r.status == "ok"), default=None)
    if metric is not None:
        ev = _refine(events, service, metric)
        return metric if ev is None else ev.at
    if errors and not any(r.status in _NO_BASELINE for r in errors):
        return None
    ev = event_onset(events, service, start=floor_minute(window_start))
    return None if ev is None else ev.at


def service_onset(
    service: str,
    signals: Iterable[SignalInput],
    error_events: Iterable[ErrorEvent],
    window_start: datetime,
) -> ServiceOnset:
    """Onset of one service from its signals and its OWN error events.

    - An ok metric onset is primary; it is refined to the service's event onset in
      [metric - REFINE_BEFORE, metric + REFINE_AFTER] when one exists.
    - No ok onset and some signal without a usable baseline (series starts in the
      window, insufficient baseline, missing): the event onset in the window alone.
    - All signals no_anomaly: error events are ignored (background noise).
    - missing_data: some signal is missing, or no signal was given.
    A = min(A_CAP, max |z|) / A_CAP over signals with a valid baseline.
    """
    results = tuple(
        sorted(
            (detect_onset(s, window_start) for s in signals if s.service == service),
            key=lambda r: (
                r.signal,
                r.status,
                r.onset_ts or window_start,
                r.max_abs_z or 0.0,
            ),
        )
    )
    events = list(error_events)
    zs = [r.max_abs_z for r in results if r.max_abs_z is not None]
    strength = min(config.A_CAP, max(zs, default=0.0)) / config.A_CAP
    missing = not results or any(r.status == "missing" for r in results)

    metric = min((r.onset_ts for r in results if r.status == "ok"), default=None)
    onset_ts = metric
    source = "metric" if metric is not None else None
    if metric is not None:
        ev = _refine(events, service, metric)
        if ev is not None:
            onset_ts, source = ev.at, ev.source
    elif not results or any(r.status in _NO_BASELINE for r in results):
        ev = event_onset(events, service, start=floor_minute(window_start))
        if ev is not None:
            onset_ts, source = ev.at, ev.source

    return ServiceOnset(
        service=service,
        onset_ts=onset_ts,
        onset_source=source,
        metric_onset_ts=metric,
        error_onset_ts=_error_onset(results, events, service, window_start),
        strength_a=strength,
        missing_data=missing,
        signals=results,
    )
