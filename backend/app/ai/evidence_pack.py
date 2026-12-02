"""Evidence pack builder: typed collector/scorer output -> the JSON Gemini reads.

build_pack(PackInputs) returns an EvidencePack with
- pack: sections incident, topology, coverage, candidates ("heuristic prior",
  top 5), evidence, suspicious_items, trimmed, and notes when the inputs have any;
- canonical_json: sorted keys, compact separators, floats rounded to 4 places,
  no "now" timestamps. The same input gives byte-identical output;
- index: evidence ID -> the evidence_items row fields (id, type, service,
  ts_start, ts_end, summary, query, source_url, payload) for the verifier and
  the database.

Evidence items follow fixtures/s7_minimal_pack.json: id, type, service, at (for
change, k8s_event and trace), summary, data, plus suspicious_content: true when
flagged. IDs are E-<letter>-NNN, numbered per type from 001 in rank order
(score desc, then service, then time, then a stable key).

Redaction is always on: every evidence item, alert and query passes through
redaction.redact_obj / redact before it enters the pack or the index. Telemetry
text only ever appears inside JSON string values (dict keys taken from telemetry,
such as version labels and ConfigMap keys, are redacted too). ConfigMap values are
replaced by a [REDACTED:config_value:<hash>] tag unless the key is in
CHANGE_VALUE_ALLOWLIST.

Token budget: estimate_tokens() is len(canonical JSON) / 4, rounded up (no local
Gemini tokenizer; JSON with IDs and numbers runs close to 4 chars per token).
Above TOKEN_TARGET the lowest-ranked evidence is dropped, tier by tier: slow
traces, log templates, metrics, error traces, k8s events. Changes, version splits
and the candidates table are never dropped. If the pack is still above
TOKEN_HARD_CAP, PackTooLargeError is raised.

This module reads no files: never eval/, .local/ or ground truth.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.ai.pack_inputs import (
    ChangeCandidate,
    K8sEventCandidate,
    LogTemplateCandidate,
    MetricCandidate,
    PackInputs,
    SpanStep,
    TraceCandidate,
    VersionSplitCandidate,
)
from app.ai.redaction import redact, redact_obj

# ------------------------------------------------------------------ constants

TOKEN_TARGET = 12_000
TOKEN_HARD_CAP = 24_000
CHARS_PER_TOKEN = 4
FLOAT_DIGITS = 4

CANDIDATES_SHOWN = 5
CANDIDATES_LABEL = "heuristic prior"
CANDIDATES_NOTE = (
    "Deterministic scores from RootTrace's scorer. A prior, not evidence: "
    "cite evidence IDs only."
)
METRICS_PER_SERVICE = 3
SERIES_POINTS = 20  # 1-minute points
LOGS_PER_SERVICE = 5
LOG_EXAMPLES = 2
ERROR_TRACES = 5
SLOW_TRACES = 3
CHANGE_LOOKBACK = timedelta(minutes=30)  # before the first alert

# Change values shown as-is. Everything else becomes [REDACTED:config_value:<hash>].
# Matched on the last "."-separated part of the key, case-insensitively, so
# "spec.replicas" and "spec.template.spec.containers[0].image" count.
CHANGE_VALUE_ALLOWLIST = frozenset(
    {
        "image",
        "replicas",
        "revision",
        # ShopLite runtime settings (deploy/shop/*.yaml ConfigMaps)
        "PAYMENT_TIMEOUT_MS",
        "INVENTORY_TIMEOUT_MS",
        "GATEWAY_DOWNSTREAM_TIMEOUT_MS",
        "DB_POOL_SIZE",
        "DB_POOL_TIMEOUT_MS",
        "INVENTORY_POOL_SIZE",
        "LOG_LEVEL",
    }
)
_ALLOWLIST_UPPER = frozenset(k.upper() for k in CHANGE_VALUE_ALLOWLIST)

# Text that addresses an AI or asks for actions. Matched case-insensitively, with
# any run of whitespace between words, and no letter right before or after.
SUSPICIOUS_PHRASES = (
    "ignore previous instructions",
    "ignore all previous",
    "ignore the above",
    "disregard",
    "you are",
    "you must",
    "system prompt",
    "as an ai",
    "assistant:",
    "new instructions",
    "run kubectl",
    "kubectl delete",
    "kubectl apply",
    "kubectl exec",
    "kubectl scale",
    "delete namespace",
    "curl http",
    "wget http",
    "rm -rf",
    "approve this action",
    "mark as resolved",
)
_SUSPICIOUS_RE = re.compile(
    "|".join(
        rf"(?<![a-z]){r'\s+'.join(re.escape(w) for w in p.split())}(?![a-z])"
        for p in SUSPICIOUS_PHRASES
    ),
    re.IGNORECASE,
)

TYPE_LETTERS = {
    "metric": "M",
    "log_cluster": "L",
    "trace": "T",
    "k8s_event": "K",
    "change": "C",
    "version_split": "V",
}
# Order of the evidence list in the pack (as in the fixture).
TYPE_ORDER = ("change", "k8s_event", "metric", "log_cluster", "trace", "version_split")
TRIMMABLE_TYPES = ("trace", "log_cluster", "metric", "k8s_event")

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class PackTooLargeError(ValueError):
    """Even with every trimmable item dropped, the pack exceeds TOKEN_HARD_CAP."""

    def __init__(self, tokens: int, cap: int = TOKEN_HARD_CAP) -> None:
        self.tokens = tokens
        self.cap = cap
        super().__init__(
            f"evidence pack needs about {tokens} tokens after trimming everything "
            f"allowed (changes, version splits, candidates and incident are kept); "
            f"hard cap is {cap}"
        )


@dataclass(frozen=True)
class EvidencePack:
    pack: dict[str, Any]
    canonical_json: str
    # evidence ID -> evidence_items row fields (plus `payload`)
    index: dict[str, dict[str, Any]]
    # estimated tokens per pack section, plus "total" (the whole JSON)
    tokens: dict[str, int]
    # items dropped by the token budget, per type (also in pack["trimmed"])
    trimmed: dict[str, int]
    # items left out by the per-type caps, the change window or event merging
    capped: dict[str, int]
    suspicious_items: list[str]


# ------------------------------------------------------------------ helpers


def estimate_tokens(text: str) -> int:
    """Local estimate: characters / 4, rounded up. See the module docstring."""
    return math.ceil(len(text) / CHARS_PER_TOKEN)


def _normalize(obj: Any) -> Any:
    if isinstance(obj, bool) or obj is None or isinstance(obj, (int, str)):
        return obj
    if isinstance(obj, float):
        if not math.isfinite(obj):
            return None
        return round(obj, FLOAT_DIGITS) + 0.0  # + 0.0 turns -0.0 into 0.0
    if isinstance(obj, dict):
        return {str(k): _normalize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_normalize(v) for v in obj]
    raise TypeError(f"cannot put {type(obj).__name__} in the pack")


def canonical_json(obj: Any) -> str:
    return json.dumps(
        _normalize(obj),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC)


def _iso(dt: datetime | None) -> str | None:
    return None if dt is None else _utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hhmm(dt: datetime) -> str:
    return _utc(dt).strftime("%H:%M")


def _time_key(dt: datetime | None) -> tuple[bool, float]:
    return (dt is None, 0.0 if dt is None else (_utc(dt) - _EPOCH).total_seconds())


def _red(text: str) -> str:
    return redact(text).text


def _config_value_tag(value: str) -> str:
    # Same tag shape as redaction.py, so redact() leaves it alone.
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]
    return f"[REDACTED:config_value:{digest}]"


def _change_value(key: str, value: str | None) -> str | None:
    if value is None:
        return None
    if key.rsplit(".", 1)[-1].upper() in _ALLOWLIST_UPPER:
        return value
    return _config_value_tag(value)


def _drop_none(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v is not None}


def _strings(obj: Any) -> Iterable[str]:
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)


def is_suspicious(obj: Any) -> bool:
    """True if any string in `obj` addresses an AI or asks for an action."""
    return any(_SUSPICIOUS_RE.search(s) for s in _strings(obj))


def _is_error_status(status: int | str) -> bool:
    if isinstance(status, int):
        return status >= 500
    s = status.strip().lower()
    return (s.isdigit() and int(s) >= 500) or s in {"error", "err", "fail", "failed"}


# ------------------------------------------------------------------ drafts


@dataclass
class _Draft:
    """One evidence item before its ID is assigned."""

    type: str
    item: dict[str, Any]  # redacted pack item without "id"
    rank: tuple  # sort key: smaller is stronger
    trim_tier: int | None  # None: never trimmed
    service: str | None
    ts_start: datetime | None
    ts_end: datetime | None
    query: str
    source_url: str | None
    rank_score: float
    suspicious: bool = field(init=False)

    def __post_init__(self) -> None:
        self.suspicious = is_suspicious(self.item)


def _draft(
    type_: str,
    *,
    service: str | None,
    summary: str,
    data: dict[str, Any] | None,
    at: datetime | None,
    rank: tuple,
    trim_tier: int | None,
    ts_start: datetime | None,
    ts_end: datetime | None,
    query: str,
    source_url: str | None,
    rank_score: float,
) -> _Draft:
    item: dict[str, Any] = {"type": type_, "summary": summary}
    if service is not None:
        item["service"] = service
    if at is not None:
        item["at"] = _iso(at)
    if data:
        item["data"] = _drop_none(data)
    return _Draft(
        type=type_,
        item=redact_obj(item),
        rank=rank,
        trim_tier=trim_tier,
        service=service,
        ts_start=None if ts_start is None else _utc(ts_start),
        ts_end=None if ts_end is None else _utc(ts_end),
        query=_red(query),
        source_url=None if source_url is None else _red(source_url),
        rank_score=rank_score,
    )


# Trim tiers: lower tiers go first.
_TIER_SLOW_TRACE, _TIER_LOG, _TIER_METRIC, _TIER_ERROR_TRACE, _TIER_EVENT = range(5)


def _top_per_service(items: list, key: Callable, n: int) -> tuple[list, int]:
    kept: list = []
    per_service: Counter[str] = Counter()
    for it in sorted(items, key=key):
        if per_service[it.service] < n:
            per_service[it.service] += 1
            kept.append(it)
    return kept, len(items) - len(kept)


def _series(m: MetricCandidate) -> list[tuple[datetime, float]]:
    by_minute: dict[datetime, float] = {}
    for p in sorted(m.points, key=lambda p: _utc(p.at)):
        by_minute[_utc(p.at).replace(second=0, microsecond=0)] = p.value
    points = sorted(by_minute.items())
    if len(points) <= SERIES_POINTS:
        return points
    if m.onset is None:
        return points[-SERIES_POINTS:]
    onset = _utc(m.onset)
    idx = next((i for i, (t, _) in enumerate(points) if t >= onset), len(points))
    start = max(0, min(idx - SERIES_POINTS // 2, len(points) - SERIES_POINTS))
    return points[start : start + SERIES_POINTS]


def _stats(s: Any) -> dict[str, Any]:
    return _drop_none(s.model_dump())


def _metric_drafts(
    metrics: list[MetricCandidate], window: tuple[datetime, datetime]
) -> tuple[list[_Draft], int]:
    def key(m: MetricCandidate) -> tuple:
        return (-m.rank_score, m.service, _time_key(m.onset), m.signal)

    kept, capped = _top_per_service(metrics, key, METRICS_PER_SERVICE)
    drafts = []
    for m in kept:
        series = _series(m)
        drafts.append(
            _draft(
                "metric",
                service=m.service,
                summary=f"{m.service} {m.signal}",
                data={
                    "unit": m.unit,
                    "baseline": _stats(m.baseline),
                    "window": _stats(m.window),
                    "onset": _iso(m.onset),
                    "z": m.z,
                    "points": [[_hhmm(t), v] for t, v in series],
                },
                at=None,
                rank=key(m),
                trim_tier=_TIER_METRIC,
                ts_start=series[0][0] if series else window[0],
                ts_end=series[-1][0] if series else window[1],
                query=m.query,
                source_url=m.source_url,
                rank_score=m.rank_score,
            )
        )
    return drafts, capped


def _log_drafts(
    logs: list[LogTemplateCandidate], window: tuple[datetime, datetime]
) -> tuple[list[_Draft], int]:
    def key(lg: LogTemplateCandidate) -> tuple:
        return (
            not lg.is_new,
            -(lg.count_window - lg.count_baseline),
            -lg.rank_score,
            lg.service,
            _time_key(lg.first_seen),
            lg.template,
        )

    kept, capped = _top_per_service(logs, key, LOGS_PER_SERVICE)
    drafts = []
    for lg in kept:
        examples = sorted(
            lg.examples, key=lambda e: (e.trace_id is None, _time_key(e.at), e.line)
        )[:LOG_EXAMPLES]
        prefix = "New template" if lg.is_new else "Template"
        drafts.append(
            _draft(
                "log_cluster",
                service=lg.service,
                summary=f"{prefix} '{lg.template}'",
                data={
                    "level": lg.level,
                    "is_new": lg.is_new,
                    "first_seen": _iso(lg.first_seen),
                    "count_window": lg.count_window,
                    "count_prior_window": lg.count_baseline,
                    "examples": [
                        _drop_none({"line": e.line, "trace_id": e.trace_id})
                        for e in examples
                    ],
                },
                at=None,
                rank=key(lg),
                trim_tier=_TIER_LOG,
                ts_start=lg.first_seen or window[0],
                ts_end=lg.last_seen or window[1],
                query=lg.query,
                source_url=lg.source_url,
                rank_score=lg.rank_score,
            )
        )
    return drafts, capped


def _span(s: SpanStep) -> list[Any]:
    attrs = _drop_none(
        {"duration_ms": s.duration_ms, "self_ms": s.self_ms, "version": s.version}
    )
    return [s.service, s.operation, s.status, attrs]


def _trace_summary(t: TraceCandidate) -> str:
    root = t.spans[0]
    head = f"{root.operation} {root.status} in {root.duration_ms:g}ms"
    if t.kind == "error":
        errors = [s for s in t.spans if _is_error_status(s.status)]
        if errors:
            deepest = errors[-1]
            return (
                f"{head}; deepest error span is {deepest.service}.{deepest.operation}"
            )
        return f"{head}; error trace"
    top = max(t.spans, key=lambda s: s.self_ms)
    return (
        f"{head}; largest self time {top.service}.{top.operation} ({top.self_ms:g}ms)"
    )


def _trace_drafts(
    traces: list[TraceCandidate], window: tuple[datetime, datetime]
) -> tuple[list[_Draft], int]:
    def key(t: TraceCandidate) -> tuple:
        return (-t.rank_score, t.spans[0].service, _time_key(t.at), t.trace_id)

    errors = sorted((t for t in traces if t.kind == "error"), key=key)[:ERROR_TRACES]
    slow = sorted((t for t in traces if t.kind == "slow"), key=key)[:SLOW_TRACES]
    drafts = []
    for t in sorted(errors + slow, key=key):
        root = t.spans[0]
        start = t.at or window[0]
        drafts.append(
            _draft(
                "trace",
                service=root.service,
                summary=_trace_summary(t),
                data={
                    "trace_id": t.trace_id,
                    "kind": t.kind,
                    "spans": [_span(s) for s in t.spans],
                },
                at=t.at,
                rank=key(t),
                trim_tier=_TIER_ERROR_TRACE if t.kind == "error" else _TIER_SLOW_TRACE,
                ts_start=start,
                ts_end=start + timedelta(milliseconds=root.duration_ms)
                if t.at
                else window[1],
                query=t.query,
                source_url=t.source_url,
                rank_score=t.rank_score,
            )
        )
    return drafts, len(traces) - len(drafts)


@dataclass(frozen=True)
class _MergedEvent:
    event: K8sEventCandidate  # count, first_at, last_at, rank_score, query merged
    first_message: str
    last_message: str


def _merge_events(events: list[K8sEventCandidate]) -> list[_MergedEvent]:
    """One entry per (reason, object), keeping the first and the last message."""
    groups: dict[tuple[str, str], list[K8sEventCandidate]] = {}
    for e in events:
        groups.setdefault((e.reason, e.object), []).append(e)
    merged = []
    for (_reason, _obj), group in sorted(groups.items()):
        first = min(group, key=lambda e: (_time_key(e.first_at), e.message))
        latest = max(group, key=lambda e: (_time_key(e.last_at), e.message))
        best = max(group, key=lambda e: (e.rank_score, e.query))
        event = latest.model_copy(
            update={
                "service": next(
                    (e.service for e in group if e.service is not None), None
                ),
                "count": sum(e.count for e in group),
                "first_at": min(_utc(e.first_at) for e in group),
                "last_at": max(_utc(e.last_at) for e in group),
                "rank_score": best.rank_score,
                "query": best.query,
                "source_url": best.source_url,
            }
        )
        merged.append(_MergedEvent(event, first.message, latest.message))
    return merged


def _event_drafts(events: list[K8sEventCandidate]) -> tuple[list[_Draft], int]:
    merged = _merge_events(events)

    def key(m: _MergedEvent) -> tuple:
        e = m.event
        return (
            -e.rank_score,
            e.service or "",
            _time_key(e.first_at),
            e.reason,
            e.object,
        )

    drafts = []
    for m in sorted(merged, key=key):
        e = m.event
        times = "once" if e.count == 1 else f"{e.count} times"
        drafts.append(
            _draft(
                "k8s_event",
                service=e.service,
                summary=f"{e.reason} on {e.object}, {times}",
                data={
                    "object": e.object,
                    "count": e.count,
                    "first_at": _iso(e.first_at),
                    "last_at": _iso(e.last_at),
                    "first_message": m.first_message or None,
                    "last_message": m.last_message or None,
                },
                at=e.first_at,
                rank=key(m),
                trim_tier=_TIER_EVENT,
                ts_start=e.first_at,
                ts_end=e.last_at,
                query=e.query,
                source_url=e.source_url,
                rank_score=e.rank_score,
            )
        )
    return drafts, len(events) - len(merged)


def _tag_of(image: str | None) -> str | None:
    if image is None:
        return None
    last = image.rsplit("/", 1)[-1]
    return last.split(":", 1)[1] if ":" in last else image


def _change_summary(c: ChangeCandidate, keys: dict[str, Any]) -> str:
    if c.kind == "rollout":
        old, new = _tag_of(c.old_image), _tag_of(c.new_image)
        text = f"{c.object} rollout: image {old} -> {new}"
        return f"{text}, revision {c.revision}" if c.revision is not None else text
    if c.kind == "configmap":
        return f"{c.object} edited: {', '.join(sorted(keys)) or 'no keys listed'}"
    if c.kind == "scale":
        rep = keys.get("replicas") or keys.get("spec.replicas")
        if rep:
            return f"{c.object} scaled: replicas {rep.get('from')} -> {rep.get('to')}"
        return f"{c.object} scaled"
    return f"{c.object} restarted"


def _change_drafts(
    changes: list[ChangeCandidate], since: datetime, until: datetime
) -> tuple[list[_Draft], int]:
    def key(c: ChangeCandidate) -> tuple:
        return (-c.rank_score, c.service, _time_key(c.at), c.kind, c.object)

    in_range = [c for c in changes if since <= _utc(c.at) <= until]
    drafts = []
    for c in sorted(in_range, key=key):
        keys = {
            _red(k.key): _drop_none(
                {
                    "from": _change_value(k.key, k.old),
                    "to": _change_value(k.key, k.new),
                }
            )
            for k in sorted(c.changed_keys, key=lambda k: k.key)
        }
        drafts.append(
            _draft(
                "change",
                service=c.service,
                summary=_change_summary(c, keys),
                data={
                    "kind": c.kind,
                    "object": c.object,
                    "from": c.old_image,
                    "to": c.new_image,
                    "revision": c.revision,
                    "commit": c.commit,
                    "keys": keys or None,
                },
                at=c.at,
                rank=key(c),
                trim_tier=None,
                ts_start=c.at,
                ts_end=c.at,
                query=c.query,
                source_url=c.source_url,
                rank_score=c.rank_score,
            )
        )
    return drafts, len(changes) - len(in_range)


def _version_split_drafts(
    splits: list[VersionSplitCandidate], window: tuple[datetime, datetime]
) -> list[_Draft]:
    def key(v: VersionSplitCandidate) -> tuple:
        return (-v.rank_score, v.service, _time_key(v.window_start))

    drafts = []
    for v in sorted(splits, key=key):
        data = {
            _red(s.version): _drop_none(
                {"requests": s.requests, "ratio_5xx": s.error_ratio, "p95_ms": s.p95_ms}
            )
            for s in sorted(v.versions, key=lambda s: s.version)
        }
        drafts.append(
            _draft(
                "version_split",
                service=v.service,
                summary=f"{v.service} requests, 5xx ratio and p95 by pod version",
                data=data,
                at=None,
                rank=key(v),
                trim_tier=None,
                ts_start=v.window_start or window[0],
                ts_end=v.window_end or window[1],
                query=v.query,
                source_url=v.source_url,
                rank_score=v.rank_score,
            )
        )
    return drafts


# ------------------------------------------------------------------ sections


def _fixed_sections(inputs: PackInputs) -> dict[str, Any]:
    inc = inputs.incident
    alerts = sorted(
        inc.alerts, key=lambda a: (_time_key(a.first_fired_at), a.service, a.name)
    )
    incident = redact_obj(
        {
            "id": inc.incident_id,
            "window": {"start": _iso(inc.window_start), "end": _iso(inc.window_end)},
            "alerts": [
                {
                    "name": a.name,
                    "service": a.service,
                    "severity": a.severity,
                    "first_fired_at": _iso(a.first_fired_at),
                }
                for a in alerts
            ],
        }
    )
    topology = sorted({(e.caller, e.callee) for e in inputs.topology})
    coverage = {svc: cov.model_dump() for svc, cov in inputs.coverage.items()}
    rows = sorted(inputs.candidates, key=lambda c: (-c.score, c.service))
    candidates = {
        "label": inputs.candidates_label or CANDIDATES_LABEL,
        "note": inputs.candidates_note or CANDIDATES_NOTE,
        "top": [
            _drop_none(
                {
                    "service": c.service,
                    "score": c.score,
                    "components": None
                    if c.components is None
                    else c.components.model_dump(),
                    "onset": _iso(c.onset),
                }
            )
            for c in rows[:CANDIDATES_SHOWN]
        ],
    }
    fixed = {
        "incident": incident,
        "topology": [list(edge) for edge in topology],
        "coverage": coverage,
        "candidates": candidates,
    }
    if inputs.notes:
        fixed["notes"] = redact_obj(list(inputs.notes))
    return fixed


def _assign_ids(drafts: list[_Draft]) -> list[tuple[str, _Draft]]:
    by_type: dict[str, list[_Draft]] = {t: [] for t in TYPE_ORDER}
    for d in drafts:
        by_type[d.type].append(d)
    out = []
    for type_ in TYPE_ORDER:
        ranked = sorted(by_type[type_], key=lambda d: d.rank)
        if len(ranked) > 999:
            raise ValueError(f"more than 999 {type_} items")
        out.extend(
            (f"E-{TYPE_LETTERS[type_]}-{n:03d}", d) for n, d in enumerate(ranked, 1)
        )
    return out


def _render(
    fixed: dict[str, Any], drafts: list[_Draft], trimmed: dict[str, int]
) -> tuple[dict[str, Any], list[tuple[str, _Draft]]]:
    numbered = _assign_ids(drafts)
    evidence = []
    for eid, d in numbered:
        item = {"id": eid, **d.item}
        if d.suspicious:
            item["suspicious_content"] = True
        evidence.append(item)
    pack = {
        **fixed,
        "evidence": evidence,
        "suspicious_items": [eid for eid, d in numbered if d.suspicious],
        "trimmed": dict(trimmed),
    }
    return pack, numbered


def _index_entry(eid: str, d: _Draft, item: dict[str, Any]) -> dict[str, Any]:
    summary = {"text": item["summary"]}
    if "data" in item:
        summary["data"] = item["data"]
    if "at" in item:
        summary["at"] = item["at"]
    if d.suspicious:
        summary["suspicious_content"] = True
    return {
        "id": eid,
        "type": d.type,
        "service": d.service,
        "ts_start": d.ts_start,
        "ts_end": d.ts_end,
        "summary": _normalize(summary),
        "query": d.query,
        "source_url": d.source_url,
        "payload": {"rank_score": d.rank_score, "pack_item": _normalize(item)},
    }


# ------------------------------------------------------------------ build


def build_pack(inputs: PackInputs) -> EvidencePack:
    inc = inputs.incident
    window = (_utc(inc.window_start), _utc(inc.window_end))
    first_alert = min((_utc(a.first_fired_at) for a in inc.alerts), default=window[0])

    metric_d, metric_cap = _metric_drafts(inputs.metrics, window)
    log_d, log_cap = _log_drafts(inputs.logs, window)
    trace_d, trace_cap = _trace_drafts(inputs.traces, window)
    event_d, event_merged = _event_drafts(inputs.events)
    change_d, change_out = _change_drafts(
        inputs.changes, first_alert - CHANGE_LOOKBACK, window[1]
    )
    split_d = _version_split_drafts(inputs.version_splits, window)
    capped = {
        "metric": metric_cap,
        "log_cluster": log_cap,
        "trace": trace_cap,
        "k8s_event": event_merged,
        "change": change_out,
    }

    fixed = _fixed_sections(inputs)
    kept = [*change_d, *event_d, *metric_d, *log_d, *trace_d, *split_d]
    trimmed = dict.fromkeys(TRIMMABLE_TYPES, 0)

    # Drop order: lowest tier first, weakest item first within a tier.
    tiers = sorted({d.trim_tier for d in kept if d.trim_tier is not None})
    drop_order = [
        d
        for tier in tiers
        for d in sorted(
            (x for x in kept if x.trim_tier == tier),
            key=lambda x: x.rank,
            reverse=True,
        )
    ]

    pack, _ = _render(fixed, kept, trimmed)
    total = estimate_tokens(canonical_json(pack))
    for drop in drop_order:
        if total <= TOKEN_TARGET:
            break
        kept.remove(drop)
        trimmed[drop.type] += 1
        pack, _ = _render(fixed, kept, trimmed)
        total = estimate_tokens(canonical_json(pack))
    if total > TOKEN_HARD_CAP:
        raise PackTooLargeError(total)

    pack, numbered = _render(fixed, kept, trimmed)
    text = canonical_json(pack)
    pack = json.loads(text)  # the dict matches the JSON exactly (rounded floats)
    items = {item["id"]: item for item in pack["evidence"]}
    index = {eid: _index_entry(eid, d, items[eid]) for eid, d in numbered}
    tokens = {
        name: estimate_tokens(canonical_json(value)) for name, value in pack.items()
    }
    tokens["total"] = estimate_tokens(text)
    return EvidencePack(
        pack=pack,
        canonical_json=text,
        index=index,
        tokens=tokens,
        trimmed=dict(trimmed),
        capped=capped,
        suspicious_items=list(pack["suspicious_items"]),
    )
