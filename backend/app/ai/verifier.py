"""Deterministic verifier of a Gemini InvestigationResult (rules V1 to V6).

verify(result, pack, rca_output, scoring_start=...) -> VerifiedResult. Pure: no I/O,
no database, no clock; the same input gives the same output.

"Verified" means the cited evidence exists and is consistent with the claim, not
that the claim is true. Nothing is executed here, and the human review states are
never set here. The rules and the choices behind them are in ai/README.md.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Any, Final, Literal

from app.ai import confidence as conf
from app.ai.evidence_pack import EvidencePack
from app.ai.pack_collect import MIN_GAP_SAMPLES
from app.ai.redaction import TAG_RE, redact
from app.ai.schemas import Hypothesis, InvestigationResult
from app.rca import config as rca_config
from app.rca.anomaly import floor_minute
from app.rca.types import RcaResult
from app.telemetry.topology import static_edges

# ------------------------------------------------------------------ constants

REMOVED_ID = "[removed ID]"
NOT_ASSESSED_VERDICT: Final = "insufficient_evidence"  # the enum has no "not assessed"
NOT_ASSESSED_REASON: Final = "not assessed by the model"

# V2: words in a log template that make it config-related (whole words; "_" and
# digits count as boundaries, so PAYMENT_TIMEOUT_MS matches and "inventory" does not).
CONFIG_LOG_KEYWORDS: Final = (
    "timeout",
    "timeouts",
    "timed out",
    "config",
    "configuration",
    "env",
    "environment variable",
    "setting",
    "settings",
    "invalid value",
    "missing value",
)
UNREACHABLE_LOG_KEYWORDS: Final = ("connection refused", "no such host", "unavailable")
DB_CONNECTION_LOG_KEYWORDS: Final = (
    "pool exhausted",
    "could not connect",
    "connection refused",
    "database unavailable",
    "too many connections",
)
DB_WORDS: Final = ("database", "postgres", "postgresql", "pool", "connections")
SLOW_QUERY_LOG_KEYWORDS: Final = (
    "slow query",
    "slow statement",
    "statement timeout",
    "canceling statement",
    "query took",
    "query exceeded",
)
_DB_OPERATION = re.compile(r"^(select|insert|update|delete|query|db\.)", re.IGNORECASE)

_ROLLOUT_EVENT = re.compile(r"ScalingReplicaSet|roll(ed)? ?out|rollback", re.IGNORECASE)
_OOM_EVENT = re.compile(r"OOMKill", re.IGNORECASE)
_RESTART_EVENT = re.compile(r"CrashLoopBackOff|back-?off|restart", re.IGNORECASE)
_FAILURE_EVENT = re.compile(
    r"CrashLoopBackOff|back-?off|unhealthy|probe failed|FailedScheduling|Evicted"
    r"|OOMKill",
    re.IGNORECASE,
)

SATURATION_Z: Final = rca_config.Z_THRESHOLD  # a resource metric rose abnormally
ANOMALY_A: Final = rca_config.Z_THRESHOLD / rca_config.A_CAP  # V4: A above this
SYMPTOM_SLACK: Final = timedelta(seconds=60)  # V3
# V3, a release that passes V5: the signal kind each alert is about. Platform alerts
# name none. Any other alert could be about anything.
ALERT_KINDS: Final = MappingProxyType(
    {"HighErrorRate": "error", "LatencyP95High": "latency"}
)
PLATFORM_ALERTS: Final = frozenset({"ProbeFailing", "OOMKilled", "CrashLoopBackOff"})
VERSION_ERROR_ZERO: Final = rca_config.EPS["error_ratio_5xx"]  # V5: "about 0"
VERSION_ERROR_FACTOR: Final = 2.0  # V5
VERSION_MIN_REQUESTS: Final = rca_config.MIN_VERSION_SPANS  # V5, per side

ID_IN_TEXT = re.compile(r"\bE-[A-Z]+-\d+\b", re.IGNORECASE)

_UNJUDGED = frozenset({"no_clear_fault"})  # V2 to V5 do not apply
_CONFIGMAP_BY_SERVICE: Final[Mapping[str, str]] = MappingProxyType(
    {
        "catalog": "catalog-config",
        "order": "order-config",
        "payment": "payment-config",
        "inventory": "inventory-config",
    }
)
_SENSITIVE_KEY_RE = re.compile(
    r"(?:^|[._-])("
    r"password|passwd|pwd|secret|token|api[_-]?key|private[_-]?key|"
    r"credential|credentials|signing[_-]?key|auth[_-]?key|client[_-]?secret|"
    r"dsn|connection[_-]?string|cookie|session"
    r")(?:$|[._-])",
    re.IGNORECASE,
)

# ------------------------------------------------------------------ types

Relation = Literal["supports", "contradicts"]
Verification = Literal["verified", "unverified", "hallucinated", "contradicted"]
Status = Literal["evidence_verified", "unsupported"]


@dataclass(frozen=True)
class CheckedCitation:
    """One hypothesis_evidence row. Unique per (evidence_id, relation)."""

    evidence_id: str
    relation: Relation
    verification: Verification
    claim: str
    source: Literal["model", "verifier"]


@dataclass(frozen=True)
class Contradiction:
    """A verified contradiction. evidence_ids can be empty (V4 with no own item)."""

    rule: str  # "V3" | "V4" | "V5" | "model"
    evidence_ids: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class RuleResult:
    rule: str
    passed: bool | None  # None: not applicable
    detail: str


@dataclass(frozen=True)
class CatalogEntry:
    action_id: str
    supported: bool


# Blueprint's four actions; rollback_deployment and revert_configmap are supported.
DEFAULT_CATALOG: Final[Mapping[str, CatalogEntry]] = MappingProxyType(
    {
        name: CatalogEntry(
            name,
            supported=name in ("rollback_deployment", "revert_configmap"),
        )
        for name in (
            "rollback_deployment",
            "restart_deployment",
            "scale_deployment",
            "revert_configmap",
        )
    }
)


@dataclass(frozen=True)
class ActionRequest:
    action_id: str
    target: str
    suspected_service: str
    params: Mapping[str, Any] = field(default_factory=dict)
    fault_category: str | None = None
    hypothesis_status: str | None = None
    corrected_service: str | None = None
    corrected_category: str | None = None


# Hook for MS's policy engine: return a reason to block, or None to allow. It runs
# after the built-in checks and can only block, never allow.
Policy = Callable[[ActionRequest], str | None]


@dataclass(frozen=True)
class ActionVerdict:
    action_id: str
    target: str
    params: Mapping[str, Any]
    status: Literal["proposed", "blocked"]  # actions.status
    reason: str | None  # why it was blocked
    risk: str
    rationale: str
    expected_effect: str


@dataclass(frozen=True)
class VerifiedHypothesis:
    rank: int
    suspected_service: str
    fault_category: str
    status: Status
    status_reason: str | None
    citations: tuple[CheckedCitation, ...]
    dropped_ids: tuple[str, ...]  # invented; for the log and counts, never for the UI
    related_change_ids: tuple[str, ...]
    contradictions: tuple[Contradiction, ...]
    rules: tuple[RuleResult, ...]  # V1 to V6, in order
    missing_evidence: tuple[str, ...]
    llm_confidence: str
    confidence: conf.Confidence  # -> final_score, final_level, confidence_breakdown
    action: ActionVerdict | None  # rank 1 only


@dataclass(frozen=True)
class ChangeVerdict:
    evidence_id: str
    verdict: str
    reason: str
    assessed: bool


@dataclass(frozen=True)
class VerifiedResult:
    hypotheses: tuple[VerifiedHypothesis, ...]
    considered_changes: tuple[ChangeVerdict, ...]  # one per change in the pack
    not_assessed: tuple[str, ...]
    hallucinated_ids: tuple[str, ...]  # unique, whole result; never for the UI
    hallucinated_dropped: int
    misplaced_ids: tuple[str, ...]  # real IDs used where only a change ID fits
    # The answer with invented IDs removed everywhere, ranks 1..n, and a blocked
    # action replaced by "none". Show and store this, not the raw answer.
    result: InvestigationResult


# ------------------------------------------------------------------ pack items

Item = Mapping[str, Any]


def _data(item: Item) -> Mapping[str, Any]:
    return item.get("data") or {}


def _time(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _spans(item: Item) -> list[list[Any]]:
    """Trace spans: [service, operation, status, attrs]."""
    return _data(item).get("spans") or []


def _belongs(item: Item, service: str) -> bool:
    """A trace is filed under its root service, so any of its spans counts."""
    if item.get("service") == service:
        return True
    return item["type"] == "trace" and any(s[0] == service for s in _spans(item))


def _onset(item: Item, since: datetime) -> datetime | None:
    """When what the item shows began. A change has its own time. Traces are samples
    and version splits are totals, so neither has an onset; a log template that is not
    new started earlier, so its first_seen is not one either. Kubernetes reports a
    restart, a back-off or an OOMKilled after the failure, so those have none. Anything observed before
    `since` (the scoring start, to the minute) is baseline and has no onset."""
    kind = item["type"]
    if kind == "change":
        return _time(item.get("at"))
    if kind == "k8s_event":
        text = _event_text(item)
        if _RESTART_EVENT.search(text) or _OOM_EVENT.search(text):
            return None
        at = _time(item.get("at"))
    elif kind == "metric":
        at = _time(_data(item).get("onset"))
    elif kind == "log_cluster" and _data(item).get("is_new"):
        at = _time(_data(item).get("first_seen"))
    else:
        return None
    return None if at is None or at < since else at


def _event_text(item: Item) -> str:
    reason = item.get("summary", "").split(" on ", 1)[0]
    data = _data(item)
    return " ".join(
        [reason, data.get("first_message") or "", data.get("last_message") or ""]
    )


def _has_words(text: str, words: Iterable[str]) -> bool:
    return any(
        re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", text, re.IGNORECASE)
        for w in words
    )


# ------------------------------------------------------------------ rca features


def _gap_rose(rca: RcaResult, service: str) -> bool:
    """Calls into `service` got slower on the path: the median of client minus server
    duration rose by at least rca's noise floor. Medians, because a few stuck calls
    move a mean; too few calls on either side say nothing."""
    for gap in rca.edge_gaps:
        if gap.callee == service:
            if min(gap.n_baseline, gap.n_incident) < MIN_GAP_SAMPLES:
                return False
            before, during = gap.baseline_median_ms, gap.incident_median_ms
            if before is None or during is None:
                return False
            floor = max(
                rca_config.SELF_TIME_MIN_ADDED_MS,
                rca_config.SELF_TIME_MIN_REL * max(before, 0.0),
            )
            return during - before >= floor
    return False


def _self_time_rose(rca: RcaResult, service: str) -> bool:
    return rca.self_time.added_ms.get(service, 0.0) > 0  # noise floor applied by rca


def network_slowed(rca: RcaResult, service: str) -> bool:
    """The test for network_latency, also used by the evaluation's A0: the path into the
    service got slower while the service's own time stayed flat, both by medians."""
    own_time_rose = rca.self_time.added_median_ms.get(service, 0.0) > 0
    return _gap_rose(rca, service) and not own_time_rose


# ------------------------------------------------------------------ V2


@dataclass(frozen=True)
class _Claim:
    service: str
    cited: tuple[Item, ...]  # supporting items that passed V1, any service
    own: tuple[Item, ...]  # those that belong to the service
    callers: frozenset[str]  # direct callers in the pack's topology
    rca: RcaResult

    def own_of(self, kind: str) -> list[Item]:
        return [i for i in self.own if i["type"] == kind]

    def event(self, pattern: re.Pattern[str]) -> list[str]:
        return [
            i["id"] for i in self.own_of("k8s_event") if pattern.search(_event_text(i))
        ]

    def log(self, words: Iterable[str]) -> list[str]:
        return [
            i["id"]
            for i in self.own_of("log_cluster")
            if _has_words(i["summary"], words)
        ]

    def caller_logs(self, words: Iterable[str]) -> list[Item]:
        return [
            i
            for i in self.cited
            if i["type"] == "log_cluster"
            and i.get("service") in self.callers
            and _has_words(i["summary"], words)
        ]

    def saturated(self, signal: str) -> list[str]:
        return [
            i["id"]
            for i in self.own_of("metric")
            if signal in i["summary"].lower()
            and (_data(i).get("z") or 0.0) > SATURATION_Z
        ]


def _deployment_regression(c: _Claim) -> list[str]:
    changed = [
        i["id"]
        for i in c.own_of("change")
        if _data(i).get("kind") == "rollout"
        and _data(i).get("to") is not None
        and _data(i).get("from") != _data(i).get("to")
    ]
    return changed + c.event(_ROLLOUT_EVENT)


def _memory_exhaustion(c: _Claim) -> list[str]:
    return c.event(_OOM_EVENT) + c.saturated("memory")


def _changed_env(item: Item) -> bool:
    """A rollout that lists an env variable added, removed or changed ("env.NAME")."""
    return _data(item).get("kind") == "rollout" and any(
        key.startswith("env.") for key in _data(item).get("keys") or {}
    )


def _config_error(c: _Claim) -> list[str]:
    changed = [
        i["id"]
        for i in c.own_of("change")
        if _data(i).get("kind") == "configmap" or _changed_env(i)
    ]
    return changed + c.log(CONFIG_LOG_KEYWORDS)


def _network_latency(c: _Claim) -> list[str]:
    # A single trace has no baseline, so the rca feature is the test.
    if network_slowed(c.rca, c.service):
        return ["client-server gap rose, self-time flat"]
    return []


def _cpu_saturation(c: _Claim) -> list[str]:
    return c.saturated("cpu")


def _scaled_to_zero(item: Item) -> bool:
    keys = _data(item).get("keys") or {}
    return _data(item).get("kind") == "scale" and any(
        str(keys.get(k, {}).get("to")) == "0" for k in ("replicas", "spec.replicas")
    )


def _dependency_unavailable(c: _Claim) -> list[str]:
    scaled = [i["id"] for i in c.own_of("change") if _scaled_to_zero(i)]
    # The one exception to "belongs to the service": a caller's log that names it.
    named = [
        i["id"]
        for i in c.caller_logs(UNREACHABLE_LOG_KEYWORDS)
        if _has_words(i["summary"], (c.service,))
    ]
    return c.event(_FAILURE_EVENT) + scaled + named


def _database_connectivity(c: _Claim) -> list[str]:
    users = {e.caller for e in static_edges() if e.callee == "postgres"}
    if c.service != "postgres" and c.service not in users:
        return []  # no database to lose the connection to
    found = c.log(DB_CONNECTION_LOG_KEYWORDS)
    if c.service == "postgres":
        found += [
            i["id"]
            for i in c.caller_logs(DB_CONNECTION_LOG_KEYWORDS)
            if _has_words(i["summary"], DB_WORDS)
        ]
        found += c.event(_FAILURE_EVENT)
    return found


def _slowest_span_is_db(item: Item, service: str) -> bool:
    spans = _spans(item)
    if not spans:
        return False
    top = max(spans, key=lambda s: s[3].get("self_ms", 0.0))
    if service == "postgres" and top[0] == "postgres":
        return True
    return top[0] == service and bool(_DB_OPERATION.search(top[1]))


def _database_slow_query(c: _Claim) -> list[str]:
    traces = [i["id"] for i in c.own_of("trace") if _slowest_span_is_db(i, c.service)]
    return c.log(SLOW_QUERY_LOG_KEYWORDS) + traces


def _pod_failure(c: _Claim) -> list[str]:
    return c.event(_RESTART_EVENT)


# Keyed by every category in core/domain.py. None: the rule does not apply.
# Each check returns what backs the claim; an empty list fails.
V2_RULES: Final[Mapping[str, tuple[Callable[[_Claim], list[str]] | None, str]]] = (
    MappingProxyType(
        {
            "deployment_regression": (
                _deployment_regression,
                "a rollout of the service",
            ),
            "config_error": (
                _config_error,
                "a ConfigMap or env change, or a config-related log template of the service",
            ),
            "memory_exhaustion": (
                _memory_exhaustion,
                "an OOMKilled event or abnormal memory growth of the service",
            ),
            "cpu_saturation": (_cpu_saturation, "abnormal CPU growth of the service"),
            "network_latency": (
                _network_latency,
                "calls into the service slower while its self-time stays flat",
            ),
            "dependency_unavailable": (
                _dependency_unavailable,
                "a failure event or scale to 0 of the service, or a caller's log naming it",
            ),
            "database_connectivity": (
                _database_connectivity,
                "a database connection error of a service with a database",
            ),
            "database_slow_query": (
                _database_slow_query,
                "a slow-query log or a trace dominated by a database span",
            ),
            "pod_failure": (
                _pod_failure,
                "a CrashLoopBackOff, BackOff or restart event of the service",
            ),
            "no_clear_fault": (None, ""),
            "unknown": (None, ""),
        }
    )
)


def _check_v2(category: str, claim: _Claim) -> RuleResult:
    check, needs = V2_RULES[category]
    if check is None:
        return RuleResult("V2", None, f"no evidence type is required for {category}")
    found = check(claim)
    if found:
        return RuleResult("V2", True, f"{category}: {', '.join(found)}")
    return RuleResult("V2", False, f"{category} needs {needs}; none is cited or found")


# ------------------------------------------------------------------ V3, V4, V5


def _earliest(items: Iterable[Item], since: datetime) -> tuple[datetime, str] | None:
    timed = [(t, i["id"]) for i in items if (t := _onset(i, since)) is not None]
    return min(timed, default=None)


def _symptom_onset(
    pack: Mapping[str, Any], rca: RcaResult, symptoms: frozenset[str]
) -> datetime | None:
    """Earliest rca onset of the symptom services; else the first alert. rca measures
    from the scoring start, so a stray baseline event cannot become the onset. Its
    value is used as it is: it may sit shortly before the scoring start, where rca
    refines a metric onset to the error burst behind it."""
    observed = [
        o.onset_ts
        for o in rca.onsets
        if o.service in symptoms and o.onset_ts is not None
    ]
    if observed:
        return min(observed)
    alerts = [
        t
        for a in pack.get("incident", {}).get("alerts", [])
        if (t := _time(a.get("first_fired_at"))) is not None
    ]
    return min(alerts, default=None)


def _alert_kinds(pack: Mapping[str, Any]) -> list[str]:
    """The signal kinds the incident's alerts are about; [] when that cannot be told."""
    names = {a.get("name") for a in pack.get("incident", {}).get("alerts", [])}
    names -= PLATFORM_ALERTS
    if not names <= ALERT_KINDS.keys():
        return []
    return sorted(ALERT_KINDS[n] for n in names)


def _kind_onsets(rca: RcaResult, symptoms: frozenset[str], kind: str) -> list[datetime]:
    """The onsets of one signal kind among the symptom services."""
    rows = [o for o in rca.onsets if o.service in symptoms]
    if kind == "error":
        return [o.error_onset_ts for o in rows if o.error_onset_ts is not None]
    return [
        s.onset_ts
        for o in rows
        for s in o.signals
        if s.signal == "latency_p95" and s.onset_ts is not None
    ]


def _alerted_onset(
    pack: Mapping[str, Any], rca: RcaResult, symptoms: frozenset[str]
) -> tuple[datetime, str] | None:
    """(earliest onset of the alerted signal kinds, their names). None unless every
    alerted kind has one, so that missing data never loosens V3."""
    kinds = _alert_kinds(pack)
    found = [_kind_onsets(rca, symptoms, kind) for kind in kinds]
    if not kinds or not all(found):
        return None
    return min(min(times) for times in found), " and ".join(kinds)


def _clock(t: datetime) -> str:
    return t.strftime("%H:%M:%SZ")


def _check_v3(
    own: Iterable[Item],
    symptom: datetime | None,
    since: datetime,
    kinds: str | None = None,
) -> tuple[RuleResult, Contradiction | None]:
    cause = _earliest(own, since)
    if cause is None or symptom is None:
        which = "cause" if cause is None else "symptom"
        return RuleResult("V3", None, f"{which} onset unknown"), None
    detail = f"cause onset {_clock(cause[0])}, symptom onset {_clock(symptom)}"
    if kinds is not None:
        detail += f" ({kinds} onsets)"
    if cause[0] <= symptom + SYMPTOM_SLACK:
        return RuleResult("V3", True, detail), None
    reason = f"the cause starts more than 60 s after the symptoms: {detail}"
    return RuleResult("V3", False, detail), Contradiction("V3", (cause[1],), reason)


def _check_v4(
    service: str, category: str, pack: Mapping[str, Any], rca: RcaResult
) -> tuple[RuleResult, Contradiction | None]:
    row = next((c for c in rca.candidates if c.service == service), None)
    if row is None:
        return RuleResult("V4", None, f"{service} was not scored"), None
    signs = [
        name
        for name, present in (
            ("metric anomaly", row.A > ANOMALY_A),
            ("error origin", row.O > 0),
            ("self-time rose", _self_time_rose(rca, service)),
            ("platform signature", row.K > 0),
            (
                "client-server gap rose",
                category == "network_latency" and _gap_rose(rca, service),
            ),
        )
        if present
    ]
    if signs:
        return RuleResult("V4", True, ", ".join(signs)), None
    ids = tuple(
        i["id"]
        for i in pack["evidence"]
        if i["type"] == "metric" and i.get("service") == service
    )
    reason = f"{service} shows no anomaly in its own signals"
    return RuleResult("V4", False, reason), Contradiction("V4", ids, reason)


@dataclass(frozen=True)
class _Side:
    requests: int
    ratio: float


def _versions(
    service: str, pack: Mapping[str, Any], rca: RcaResult
) -> tuple[dict[str, _Side], str | None]:
    """Requests and error ratio per version, and the V item they came from. The pack's
    version split first (its strongest one), else rca's trace split."""
    for item in pack["evidence"]:
        if item["type"] == "version_split" and item.get("service") == service:
            sides = {
                version: _Side(stats["requests"], stats["ratio_5xx"])
                for version, stats in _data(item).items()
                if stats.get("ratio_5xx") is not None
            }
            return sides, item["id"]
    for split in rca.version_splits:
        if split.service == service:
            sides = {
                v.version: _Side(v.span_count, v.error_rate)
                for v in split.versions
                if v.error_rate is not None
            }
            return sides, None
    return {}, None


def _new_version(
    service: str,
    versions: Iterable[str],
    pack: Mapping[str, Any],
    rca: RcaResult,
    symptom: datetime | None,
) -> str | None:
    """The version of the last rollout before the symptoms (so a later rollback is not
    "new"); else the one rca found absent from the baseline."""
    if symptom is not None:
        rollouts = [
            (t, i["id"], _data(i).get("to") or "")
            for i in pack["evidence"]
            if i["type"] == "change"
            and i.get("service") == service
            and _data(i).get("kind") == "rollout"
            and (t := _time(i.get("at"))) is not None
            and t <= symptom + SYMPTOM_SLACK
        ]
        if rollouts:
            image = max(rollouts)[2]
            for v in sorted(versions, key=len, reverse=True):
                if image == v or re.search(rf"[-:v]{re.escape(v)}$", image):
                    return v
    for split in rca.version_splits:
        if split.service == service and split.new_version in versions:
            return split.new_version
    return None


def _check_v5(
    service: str,
    pack: Mapping[str, Any],
    rca: RcaResult,
    symptom: datetime | None,
) -> tuple[RuleResult, str | None, Contradiction | None]:
    """Returns (rule result, supporting V item, contradiction)."""

    def skip(detail: str) -> tuple[RuleResult, None, None]:
        return RuleResult("V5", None, detail), None, None

    sides, item_id = _versions(service, pack, rca)
    if len(sides) < 2:
        return skip("old and new versions are not both present")
    new = _new_version(service, sides, pack, rca, symptom)
    if new is None:
        return skip("new version not identified")
    old = [s for v, s in sides.items() if v != new]
    old_requests = sum(s.requests for s in old)
    if min(old_requests, sides[new].requests) < VERSION_MIN_REQUESTS:
        return skip(f"fewer than {VERSION_MIN_REQUESTS} requests on one side")
    old_ratio = sum(s.ratio * s.requests for s in old) / old_requests
    new_ratio = sides[new].ratio
    detail = f"error share {new_ratio:.4f} on {new}, {old_ratio:.4f} on older versions"
    concentrated = new_ratio > VERSION_ERROR_ZERO and (
        old_ratio <= VERSION_ERROR_ZERO or new_ratio >= VERSION_ERROR_FACTOR * old_ratio
    )
    if concentrated:
        return RuleResult("V5", True, detail), item_id, None
    reason = f"errors do not concentrate on the new version: {detail}"
    ids = () if item_id is None else (item_id,)
    return RuleResult("V5", False, detail), None, Contradiction("V5", ids, reason)


# ------------------------------------------------------------------ V6


def check_action(
    request: ActionRequest,
    *,
    catalog: Mapping[str, CatalogEntry] | None = None,
    policy: Policy | None = None,
) -> str | None:
    """Why the action is blocked, or None. The built-in refusals always apply."""
    catalog = DEFAULT_CATALOG if catalog is None else catalog
    entry = catalog.get(request.action_id)
    if "delete" in request.action_id.lower():
        return "delete actions are refused"
    if entry is None:
        return "not in the action catalog"
    if str(request.params.get("replicas")) == "0":
        return "scaling to 0 is refused"
    if not entry.supported:
        return "not supported in MVP"
    effective_service = (
        request.corrected_service
        if request.hypothesis_status == "human_corrected"
        else request.suspected_service
    )
    effective_category = (
        request.corrected_category
        if request.hypothesis_status == "human_corrected"
        else request.fault_category
    )
    if request.target != effective_service:
        return (
            f"target {request.target} is not the suspected service "
            f"{effective_service}"
        )
    if request.action_id == "revert_configmap":
        if request.hypothesis_status not in (
            "evidence_verified",
            "human_confirmed",
            "human_corrected",
        ):
            return "revert_configmap requires an explicit verified hypothesis status"
        if request.target not in _CONFIGMAP_BY_SERVICE:
            return f"target {request.target} is not allowed for revert_configmap"
        if request.params:
            return "action parameters are not allowed for revert_configmap"
        if effective_category != "config_error":
            return "revert_configmap requires fault_category config_error"
    return None if policy is None else policy(request)


# ------------------------------------------------------------------ V1


def _strings(obj: Any) -> Iterable[str]:
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for value in obj.values():
            yield from _strings(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _strings(value)


def _invented_ids(result: InvestigationResult, known: Mapping[str, Item]) -> set[str]:
    """Every ID the answer uses, in ID fields or in prose, that the pack lacks."""
    used: set[str] = set()
    for hyp in result.hypotheses:
        used.update(c.evidence_id for c in hyp.supporting_evidence)
        used.update(c.evidence_id for c in hyp.contradicting_evidence)
        used.update(hyp.related_change_ids)
    used.update(c.evidence_id for c in result.considered_changes)
    for text in _strings(result.model_dump()):
        used.update(ID_IN_TEXT.findall(text))
    return used - known.keys()


def _scrub(obj: Any, known: Mapping[str, Item]) -> Any:
    if isinstance(obj, str):
        return ID_IN_TEXT.sub(
            lambda m: m[0] if m[0] in known else REMOVED_ID,
            obj,
        )
    if isinstance(obj, dict):
        return {k: _scrub(v, known) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scrub(v, known) for v in obj]
    return obj


def _clean(result: InvestigationResult, known: Mapping[str, Item]) -> dict[str, Any]:
    """The answer as a dict with invented IDs gone, citations deduplicated, change
    fields holding change IDs only, and hypotheses in rank order numbered from 1."""

    def is_change(eid: str) -> bool:
        return eid in known and known[eid]["type"] == "change"

    def dedupe(rows: list[dict], keep: Callable[[str], bool]) -> list[dict]:
        out: dict[str, dict] = {}
        for row in rows:
            if keep(row["evidence_id"]):
                out.setdefault(row["evidence_id"], row)
        return list(out.values())

    raw = result.model_dump(mode="json")
    raw["hypotheses"].sort(key=lambda h: h["rank"])  # stable: ties keep their order
    for rank, hyp in enumerate(raw["hypotheses"], 1):
        hyp["rank"] = rank
        for key in ("supporting_evidence", "contradicting_evidence"):
            hyp[key] = dedupe(hyp[key], known.__contains__)
        hyp["related_change_ids"] = [
            i for i in dict.fromkeys(hyp["related_change_ids"]) if is_change(i)
        ]
    raw["considered_changes"] = dedupe(raw["considered_changes"], is_change)
    return _scrub(raw, known)


def _misplaced(result: InvestigationResult, known: Mapping[str, Item]) -> set[str]:
    ids = {c.evidence_id for c in result.considered_changes}
    for hyp in result.hypotheses:
        ids.update(hyp.related_change_ids)
    return {i for i in ids if i in known and known[i]["type"] != "change"}


# ------------------------------------------------------------------ verify


def _cited_ids(hyp: Hypothesis) -> list[str]:
    return [
        *(c.evidence_id for c in hyp.supporting_evidence),
        *(c.evidence_id for c in hyp.contradicting_evidence),
        *hyp.related_change_ids,
    ]


def _verify_hypothesis(
    raw: Hypothesis,
    hyp: Hypothesis,
    *,
    pack: Mapping[str, Any],
    items: Mapping[str, Item],
    rca: RcaResult,
    symptoms: frozenset[str],
    since: datetime,
) -> VerifiedHypothesis:
    """`raw` is the model's hypothesis, `hyp` the same one after _clean. Without the
    action, which needs the status first."""
    service, category = hyp.suspected_service, hyp.fault_category

    dropped = tuple(sorted({i for i in _cited_ids(raw) if i not in items}))
    v1 = RuleResult(
        "V1",
        not dropped,
        f"{len(dropped)} invented ID(s) dropped" if dropped else "all cited IDs exist",
    )

    support = tuple(items[c.evidence_id] for c in hyp.supporting_evidence)
    own = tuple(i for i in support if _belongs(i, service))
    callers = frozenset(
        caller for caller, callee in pack.get("topology", []) if callee == service
    )
    v2 = _check_v2(category, _Claim(service, support, own, callers, rca))

    symptom = _symptom_onset(pack, rca, symptoms - {service})
    v3 = RuleResult("V3", None, f"not applicable to {category}")
    v4 = RuleResult("V4", None, f"not applicable to {category}")
    v5 = RuleResult("V5", None, "deployment regressions only")
    c3 = c4 = c5 = None
    split_item = None
    if category == "deployment_regression":
        v5, split_item, c5 = _check_v5(service, pack, rca, symptom)
    if category not in _UNJUDGED:
        # A release whose errors sit on the new version is timed against the signals
        # that alerted: something else moving earlier does not rule it out.
        alerted = _alerted_onset(pack, rca, symptoms - {service}) if v5.passed else None
        onset, kinds = alerted or (symptom, None)
        v3, c3 = _check_v3(own, onset, since, kinds)
        v4, c4 = _check_v4(service, category, pack, rca)
    contradictions = [c for c in (c3, c4, c5) if c is not None]

    citations: dict[tuple[str, str], CheckedCitation] = {}

    def cite(
        eid: str,
        relation: Relation,
        verification: Verification,
        claim: str,
        source: str,
    ) -> None:
        citations[(eid, relation)] = CheckedCitation(
            eid, relation, verification, claim, source
        )

    for c in hyp.supporting_evidence:
        verification = "unverified" if v2.passed is False else "verified"
        cite(c.evidence_id, "supports", verification, c.claim, "model")
    if split_item is not None and (split_item, "supports") not in citations:
        claim = f"errors concentrate on the new version: {v5.detail}"
        cite(split_item, "supports", "verified", claim, "verifier")

    chain = {service, *symptoms}
    for c in hyp.contradicting_evidence:
        counts = any(_belongs(items[c.evidence_id], s) for s in chain)
        verification = "contradicted" if counts else "unverified"
        cite(c.evidence_id, "contradicts", verification, c.claim, "model")
        if counts:
            contradictions.append(Contradiction("model", (c.evidence_id,), c.claim))
    for contradiction in contradictions:
        if contradiction.rule == "model":
            continue
        for eid in contradiction.evidence_ids:
            existing = citations.get((eid, "contradicts"))
            if existing is None:
                cite(
                    eid, "contradicts", "contradicted", contradiction.reason, "verifier"
                )
            else:  # the model listed it too: keep its claim
                cite(
                    eid, "contradicts", "contradicted", existing.claim, existing.source
                )

    reasons = []
    if not support:
        reasons.append("no valid supporting evidence")
    if category == "unknown":
        reasons.append("unknown names no cause, so there is nothing to verify")
    reasons += [f"{r.rule}: {r.detail}" for r in (v2, v3, v4, v5) if r.passed is False]

    # s: share of the cited supporting IDs that exist; 0 when the claim type does not
    # fit the category, because V2 judges the hypothesis as a whole.
    cited = len({c.evidence_id for c in raw.supporting_evidence})
    share = 0.0 if v2.passed is False or not cited else len(support) / cited
    score = conf.compute(
        verified_share=share,
        scorer_agreement=conf.scorer_agreement(
            service, [c.service for c in rca.candidates]
        ),
        coverage=conf.coverage_share(pack.get("coverage", {}).get(service)),
        model_label=hyp.confidence,
        contradicted=bool(contradictions),
    )
    if reasons:
        score = conf.at_most_low(score)
    return VerifiedHypothesis(
        rank=hyp.rank,
        suspected_service=service,
        fault_category=category,
        status="unsupported" if reasons else "evidence_verified",
        status_reason="; ".join(reasons) or None,
        citations=tuple(citations.values()),
        dropped_ids=dropped,
        related_change_ids=tuple(hyp.related_change_ids),
        contradictions=tuple(contradictions),
        rules=(v1, v2, v3, v4, v5),
        missing_evidence=tuple(hyp.missing_evidence),
        llm_confidence=hyp.confidence,
        confidence=score,
        action=None,
    )


def _configmap_evidence_problem(
    hyp: VerifiedHypothesis,
    items: Mapping[str, Item],
    pack: Mapping[str, Any],
) -> str | None:
    """Require exactly one cited, uncontradicted, safely recorded ConfigMap change."""
    if hyp.suspected_service not in _CONFIGMAP_BY_SERVICE:
        return f"target {hyp.suspected_service} is not allowed for revert_configmap"

    excluded_ids = {
        c.evidence_id
        for c in hyp.citations
        if c.relation == "contradicts"
        or c.verification in ("hallucinated", "contradicted")
        or (c.relation == "supports" and c.verification != "verified")
    } | {eid for contra in hyp.contradictions for eid in contra.evidence_ids}

    cited_ids = list(
        dict.fromkeys(
            eid
            for eid in (
                *(
                    c.evidence_id
                    for c in hyp.citations
                    if c.relation == "supports" and c.verification == "verified"
                ),
                *hyp.related_change_ids,
            )
            if eid in items and eid not in excluded_ids
        )
    )
    cm_items = [
        items[eid]
        for eid in cited_ids
        if items[eid]["type"] == "change"
        and _data(items[eid]).get("kind") == "configmap"
    ]
    if not cm_items:
        return "revert_configmap requires cited ConfigMap change evidence"

    wrong_service = next(
        (cm for cm in cm_items if cm.get("service") != hyp.suspected_service), None
    )
    if wrong_service is not None:
        return (
            f"cited ConfigMap change {wrong_service['id']} belongs to "
            f"{wrong_service.get('service')!r}, not {hyp.suspected_service!r}"
        )

    if len(cm_items) > 1:
        return "multiple ConfigMap changes cited; revert_configmap requires exactly one"

    cm_item = cm_items[0]
    data = _data(cm_item)
    expected_obj = f"ConfigMap/{_CONFIGMAP_BY_SERVICE[hyp.suspected_service]}"
    obj = data.get("object")
    if not isinstance(obj, str) or obj != expected_obj:
        return f"cited ConfigMap change object {obj!r} does not match {expected_obj!r}"
    if data.get("redacted") is True or data.get("incomplete") is True:
        return "cited ConfigMap change history is redacted or incomplete"

    keys = data.get("keys")
    if not isinstance(keys, Mapping) or not keys:
        return "cited ConfigMap change has no recorded key diffs"

    has_diff = False
    for key, diff in keys.items():
        if not isinstance(key, str) or not key or not isinstance(diff, Mapping):
            return "cited ConfigMap change has malformed key diff metadata"
        old_val = diff.get("from")
        new_val = diff.get("to")
        if not isinstance(old_val, str) or not isinstance(new_val, str):
            return (
                f"cited ConfigMap change is missing previous or new value for {key!r}"
            )
        if (
            TAG_RE.search(old_val)
            or TAG_RE.search(new_val)
            or "[REDACTED:" in old_val.upper()
            or "[REDACTED:" in new_val.upper()
        ):
            return f"cited ConfigMap change has redacted history for key {key!r}"
        if (
            _SENSITIVE_KEY_RE.search(key)
            or redact(old_val).counts_by_type
            or redact(new_val).counts_by_type
        ):
            return f"cited ConfigMap change involves sensitive configuration key {key!r}"
        if old_val != new_val:
            has_diff = True

    if not has_diff:
        return "cited ConfigMap change has no altered values to revert"

    cm_keys = set(keys.keys())
    # Mixed ConfigMap + Deployment container env override check: in Kubernetes, container
    # env vars shadow envFrom configMapRef values, so reverting the ConfigMap leaves the
    # container override active unless cleared by a later rollout.
    latest_env_by_leaf: dict[str, tuple[datetime | None, bool, str]] = {}
    for item in pack.get("evidence", []):
        if item["type"] != "change" or item.get("service") != hyp.suspected_service:
            continue
        item_data = _data(item)
        if item_data.get("kind") != "rollout":
            continue
        rollout_keys = item_data.get("keys")
        if not isinstance(rollout_keys, Mapping):
            continue
        item_at = _time(item.get("at"))
        for env_key, env_diff in rollout_keys.items():
            if not isinstance(env_key, str) or not env_key.startswith("env."):
                continue
            leaf = env_key.rsplit(".", 1)[-1]
            if leaf not in cm_keys or not isinstance(env_diff, Mapping):
                continue
            active = env_diff.get("to") is not None
            if item["id"] in cited_ids and active:
                return (
                    f"conflicting Deployment env override for {leaf!r} in {item['id']} "
                    "prevents effective revert_configmap"
                )
            prev = latest_env_by_leaf.get(leaf)
            if prev is None or (
                prev[0] is not None and item_at is not None and item_at >= prev[0]
            ) or (prev[0] is None and item_at is not None):
                latest_env_by_leaf[leaf] = (item_at, active, item["id"])

    for leaf, (_at, active, eid) in sorted(latest_env_by_leaf.items()):
        if active:
            return (
                f"active Deployment env override for {leaf!r} in {eid} "
                "would keep ConfigMap revert ineffective"
            )

    cited_at = _time(cm_item.get("at"))
    if cited_at is not None:
        for other in pack.get("evidence", []):
            if other["id"] == cm_item["id"] or other["type"] != "change":
                continue
            other_data = _data(other)
            if other_data.get("kind") != "configmap":
                continue
            same_target = (
                other.get("service") == hyp.suspected_service
                or other_data.get("object") == expected_obj
            )
            if not same_target:
                continue
            other_at = _time(other.get("at"))
            if other_at is not None and other_at > cited_at:
                return (
                    f"ConfigMap {expected_obj} changed again in {other['id']} after the cited change"
                )
    return None


def _with_action(
    hyp: VerifiedHypothesis,
    proposal: Mapping[str, Any],
    catalog: Mapping[str, CatalogEntry] | None,
    policy: Policy | None,
    *,
    items: Mapping[str, Item] | None = None,
    pack: Mapping[str, Any] | None = None,
) -> VerifiedHypothesis:
    """Adds V6 and the action verdict. The proposal addresses rank 1 only. An
    unsupported hypothesis carries no action, nor does one that says nothing is wrong."""
    action = None
    if hyp.rank != 1:
        v6 = RuleResult("V6", None, "the proposed action applies to rank 1 only")
    elif proposal["action_id"] == "none":
        v6 = RuleResult("V6", None, "no action proposed")
    elif hyp.status != "evidence_verified":
        v6 = RuleResult("V6", False, "an unsupported hypothesis carries no action")
    elif hyp.fault_category == "no_clear_fault":
        v6 = RuleResult("V6", False, "no_clear_fault leaves nothing to act on")
    else:
        request = ActionRequest(
            proposal["action_id"],
            proposal["target"],
            hyp.suspected_service,
            dict(proposal.get("params") or {}),
            fault_category=hyp.fault_category,
            hypothesis_status=hyp.status,
        )
        reason = check_action(request, catalog=catalog, policy=policy)
        if reason is None and request.action_id == "revert_configmap":
            if items is None or pack is None:
                reason = "revert_configmap requires evidence pack context to verify ConfigMap provenance"
            else:
                reason = _configmap_evidence_problem(hyp, items, pack)
        v6 = RuleResult("V6", reason is None, reason or "allowed; needs human approval")
        action = ActionVerdict(
            action_id=request.action_id,
            target=request.target,
            params=dict(request.params),
            status="proposed" if reason is None else "blocked",
            reason=reason,
            risk=proposal["risk"],
            rationale=proposal["rationale"],
            expected_effect=proposal["expected_effect"],
        )
    return replace(hyp, rules=(*hyp.rules, v6), action=action)


def verify(
    result: InvestigationResult,
    pack: EvidencePack,
    rca_output: RcaResult,
    *,
    scoring_start: datetime,
    catalog: Mapping[str, CatalogEntry] | None = None,
    policy: Policy | None = None,
) -> VerifiedResult:
    """Check `result` against the pack it was produced from and the scorer's output.
    `scoring_start` is the window start `rca_output` was computed with."""
    since = floor_minute(scoring_start)  # as rca does
    body = pack.pack
    items = {item["id"]: item for item in body["evidence"]}
    invented = _invented_ids(result, items)
    cleaned = _clean(result, items)
    # The model's hypotheses in the same order as the cleaned ones.
    originals = sorted(result.hypotheses, key=lambda h: h.rank)
    symptoms = frozenset(result.symptom_services)

    hypotheses = []
    for raw, hyp in zip(originals, cleaned["hypotheses"], strict=True):
        checked = _verify_hypothesis(
            raw,
            Hypothesis.model_validate(hyp),
            pack=body,
            items=items,
            rca=rca_output,
            symptoms=symptoms,
            since=since,
        )
        hypotheses.append(
            _with_action(
                checked,
                cleaned["proposed_action"],
                catalog,
                policy,
                items=items,
                pack=body,
            )
        )

    given = {c["evidence_id"]: c for c in cleaned["considered_changes"]}
    changes = tuple(
        ChangeVerdict(eid, given[eid]["verdict"], given[eid]["reason"], True)
        if eid in given
        else ChangeVerdict(eid, NOT_ASSESSED_VERDICT, NOT_ASSESSED_REASON, False)
        for eid in sorted(i for i, item in items.items() if item["type"] == "change")
    )

    action = hypotheses[0].action
    if action is None or action.status == "blocked":
        cleaned["proposed_action"]["action_id"] = "none"

    return VerifiedResult(
        hypotheses=tuple(hypotheses),
        considered_changes=changes,
        not_assessed=tuple(c.evidence_id for c in changes if not c.assessed),
        hallucinated_ids=tuple(sorted(invented)),
        hallucinated_dropped=len(invented),
        misplaced_ids=tuple(sorted(_misplaced(result, items))),
        result=InvestigationResult.model_validate(cleaned),
    )
