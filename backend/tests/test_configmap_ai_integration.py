"""Phase G tests for revert_configmap AI verification, policy integration, and S6/S8 differentiation."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.actions import (
    ACTION_CATALOG,
    approve_action,
    evaluate_policy,
    queue_dry_run_action,
    resolve_configmap_name,
    verifier_policy_adapter,
)
from app.actions.service import ActionReasonGoneError
from app.ai import investigator, verifier as vf
from app.ai.evidence_pack import build_pack
from app.ai.gemini_client import GeminiClient, TransportResult
from app.ai.llm_config import GeminiSettings
from app.ai.llm_policy import CircuitBreaker, RateLimiter
from app.ai.pack_inputs import PackInputs
from app.ai.prompting import CONTENTS_PREFIX, PROMPT_VERSION, load_prompt, payload_problems
from app.ai.schemas import InvestigationResult
from app.core import domain
from app.db.models import (
    Action,
    ChangeEvent,
    ConsideredChange,
    Hypothesis,
    HypothesisEvidence,
    Investigation,
    User,
)
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.investigations.service import start_investigation
from app.rca.types import (
    CandidateScore,
    OnsetResult,
    OnsetSource,
    OriginShares,
    RcaResult,
    SelfTimeShares,
    ServiceOnset,
)
from app.telemetry.changes import Change, ChangeStore, to_pack_change
from app.telemetry.errors import TelemetryMissing
from app.telemetry.models import Alert, Point, Series
from app.telemetry.topology import topology_from
from app.workers.handlers import (
    Registry,
    dry_run_action_handler,
    investigate_handler,
)
from app.workers.loop import claim_job, run_job
from executor.audit import DbAuditSink
from executor.service import Executor
from executor.tests.fakes import FakeKube
from tests.test_configmap_policy_and_approval import SERVICES

T0 = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)


def _ts(minutes: float = 0, seconds: float = 0) -> str:
    return (T0 + timedelta(minutes=minutes, seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _scores(
    service: str,
    *,
    onset_ts: datetime | None = None,
    onset_source: OnsetSource | None = None,
    **components: float,
) -> CandidateScore:
    vals = dict.fromkeys(("A", "O", "T", "E", "K", "C", "D", "score"), 0.0)
    return CandidateScore(
        service=service,
        onset_ts=onset_ts,
        onset_source=onset_source,
        flags=(),
        **{**vals, **components},
    )


def _rca(service: str = "order", *, added_ms: dict[str, float] | None = None) -> RcaResult:
    onset_at = T0 + timedelta(minutes=8)
    gateway_onset = ServiceOnset(
        service="gateway",
        onset_ts=onset_at,
        onset_source="metric",
        metric_onset_ts=onset_at,
        strength_a=0.8,
        missing_data=False,
        signals=(
            OnsetResult(
                service="gateway",
                signal="error_ratio_5xx",
                status="ok",
                onset_ts=onset_at,
                onset_source="metric",
                max_abs_z=8.0,
                direction="up",
            ),
        ),
    )
    if service == "gateway":
        onsets: tuple[ServiceOnset, ...] = (gateway_onset,)
    else:
        target_onset = ServiceOnset(
            service=service,
            onset_ts=onset_at,
            onset_source="metric",
            metric_onset_ts=onset_at,
            strength_a=0.95,
            missing_data=False,
            signals=(
                OnsetResult(
                    service=service,
                    signal="error_ratio_5xx",
                    status="ok",
                    onset_ts=onset_at,
                    onset_source="metric",
                    max_abs_z=9.5,
                    direction="up",
                ),
            ),
        )
        onsets = (gateway_onset, target_onset)
    added = dict(added_ms or {})
    return RcaResult(
        candidates=(
            _scores(
                service,
                onset_ts=onset_at,
                onset_source="metric",
                A=0.95,
                O=1.0,
                C=1.0,
                score=0.9,
            ),
        ),
        onsets=onsets,
        origin=OriginShares(
            shares={service: 1.0}, n_error_traces=5, n_traces_seen=10, low_sample=False
        ),
        self_time=SelfTimeShares(
            shares={},
            added_ms=added,
            added_median_ms=added,
            total_added_ms=sum(added.values()),
            new_operations_count=0,
            baseline_traces_missing=False,
        ),
        edge_gaps=(),
        version_splits=(),
        considered_changes=(),
        platform_signatures=(),
        log_signatures=(),
    )


def _build_configmap_pack(
    *,
    service: str = "order",
    cm_name: str | None = None,
    key: str = "PAYMENT_TIMEOUT_MS",
    old_val: str | None = "1500",
    new_val: str | None = "40",
    kind: str = "configmap",
    at_minutes: float = 7.0,
    extra_changes: list[Change] | None = None,
) -> vf.EvidencePack:
    cm = cm_name or resolve_configmap_name(service) or f"{service}-config"
    changes = [
        Change(
            id=str(uuid.uuid4()),
            service=service,
            kind=kind,
            at=T0 + timedelta(minutes=at_minutes),
            object_kind="ConfigMap" if kind == "configmap" else "Deployment",
            object_name=cm if kind == "configmap" else service,
            old={"data": ({} if old_val is None else {key: old_val})},
            new={"data": ({} if new_val is None else {key: new_val}), "changed_keys": [key]},
        )
    ]
    if extra_changes:
        changes.extend(extra_changes)
    return build_pack(
        PackInputs(
            incident={
                "incident_id": "INC-0001",
                "window_start": T0,
                "window_end": T0 + timedelta(minutes=15),
                "alerts": [
                    {
                        "name": "HighErrorRate",
                        "service": "gateway",
                        "severity": "critical",
                        "first_fired_at": T0 + timedelta(minutes=9),
                    }
                ],
            },
            changes=[to_pack_change(c) for c in changes],
        )
    )


def _cm_answer(
    *,
    service: str = "order",
    action_id: str = "revert_configmap",
    target: str | None = None,
    category: str = "config_error",
    support: tuple[str, ...] = ("E-C-001",),
    against: tuple[str, ...] = (),
    related: list[str] | None = None,
    considered: list[dict] | None = None,
) -> InvestigationResult:
    return InvestigationResult.model_validate(
        {
            "summary": f"{service} config issue",
            "symptom_services": ["gateway"],
            "hypotheses": [
                {
                    "rank": 1,
                    "suspected_service": service,
                    "fault_category": category,
                    "mechanism": f"changed config on {service} caused failures",
                    "supporting_evidence": [
                        {"evidence_id": eid, "claim": f"{eid} shows it"}
                        for eid in support
                    ],
                    "contradicting_evidence": [
                        {"evidence_id": eid, "claim": f"{eid} contradicts"}
                        for eid in against
                    ],
                    "related_change_ids": list(support) if related is None else related,
                    "causality_note": "precedes symptom onset",
                    "confidence": "high",
                    "confirm_by": f"check {service} configmap",
                }
            ],
            "considered_changes": (
                [
                    {
                        "evidence_id": "E-C-001",
                        "verdict": "likely_causal",
                        "reason": "precedes errors",
                    }
                ]
                if considered is None
                else considered
            ),
            "uncertainty": "could be coincidental",
            "recommended_next_step": "review revert",
            "proposed_action": {
                "action_id": action_id,
                "target": target or service,
                "rationale": "restore previous config value",
                "expected_effect": "errors stop",
                "risk": "medium",
            },
        }
    )


def _verify(pack, answer, *, service: str = "order", policy=None, catalog=None) -> vf.VerifiedResult:
    return vf.verify(
        answer,
        pack,
        _rca(service),
        scoring_start=T0,
        catalog=catalog,
        policy=policy if policy is not None else verifier_policy_adapter(),
    )


def _rule(hyp: vf.VerifiedHypothesis, name: str) -> bool | None:
    return next(r.passed for r in hyp.rules if r.rule == name)


# ------------------------------------------------------------------ A, B, C: Valid S6 ConfigMap remediation across all 4 targets


@pytest.mark.parametrize(
    ("service", "key", "old_val", "new_val"),
    [
        ("order", "PAYMENT_TIMEOUT_MS", "1500", "40"),
        ("catalog", "DB_POOL_SIZE", "5", "1"),
        ("payment", "LOG_LEVEL", "INFO", "TRACE"),
        ("inventory", "INVENTORY_POOL_SIZE", "3", "1"),
    ],
)
def test_a_b_c_valid_configmap_remediation_all_four_targets(
    service, key, old_val, new_val
):
    pack = _build_configmap_pack(
        service=service, key=key, old_val=old_val, new_val=new_val
    )
    ans = _cm_answer(service=service, action_id="revert_configmap", target=service)
    verified = _verify(pack, ans, service=service)
    first = verified.hypotheses[0]
    assert (first.status, first.fault_category) == ("evidence_verified", "config_error")
    assert _rule(first, "V1") is True
    assert _rule(first, "V2") is True
    assert _rule(first, "V3") is True
    assert _rule(first, "V4") is True
    assert _rule(first, "V6") is True
    assert first.action is not None
    assert (first.action.action_id, first.action.target, first.action.status) == (
        "revert_configmap",
        service,
        "proposed",
    )
    assert dict(first.action.params) == {}
    assert verified.result.proposed_action.action_id == "revert_configmap"


# ------------------------------------------------------------------ D, E: S6 vs S8 Deployment env differentiation


def test_d_s8_deployment_env_override_preserves_rollback_and_blocks_revert_configmap():
    before = {"POD_NAME": None}
    after = {**before, "PAYMENT_TIMEOUT_MS": "40"}
    side = {"replicas": 1, "restarted_at": None, "annotations": {}}
    s8_change = Change(
        id=str(uuid.uuid4()),
        service="order",
        kind="rollout",
        at=T0 + timedelta(minutes=7),
        object_kind="Deployment",
        object_name="order",
        old={
            **side,
            "images": {"order": "shoplite:order-2.0.1"},
            "env": {"order": before},
            "template_hash": "a",
        },
        new={
            **side,
            "images": {"order": "shoplite:order-2.0.1"},
            "env": {"order": after},
            "template_hash": "b",
        },
    )
    pack = build_pack(
        PackInputs(
            incident={
                "incident_id": "INC-0001",
                "window_start": T0,
                "window_end": T0 + timedelta(minutes=15),
                "alerts": [
                    {
                        "name": "HighErrorRate",
                        "service": "gateway",
                        "severity": "critical",
                        "first_fired_at": T0 + timedelta(minutes=9),
                    }
                ],
            },
            changes=[to_pack_change(s8_change)],
        )
    )

    # S8 rollback_deployment remains proposed
    rb_verified = _verify(
        pack,
        _cm_answer(service="order", action_id="rollback_deployment", target="order"),
        service="order",
    )
    assert rb_verified.hypotheses[0].action.status == "proposed"
    assert rb_verified.result.proposed_action.action_id == "rollback_deployment"

    # Attempting revert_configmap on S8 env override is blocked even though PAYMENT_TIMEOUT_MS & config_error match
    cm_verified = _verify(
        pack,
        _cm_answer(service="order", action_id="revert_configmap", target="order"),
        service="order",
    )
    first = cm_verified.hypotheses[0]
    assert first.status == "evidence_verified"
    assert _rule(first, "V6") is False
    assert first.action.status == "blocked"
    assert cm_verified.result.proposed_action.action_id == "none"


def test_e_config_error_from_config_logs_without_configmap_blocks_revert_configmap():
    log_only = {
        "id": "E-L-001",
        "type": "log_cluster",
        "service": "order",
        "summary": "PAYMENT_TIMEOUT_MS timeout calling payment",
        "data": {"is_new": True, "first_seen": _ts(7)},
    }
    pack = SimpleNamespace(
        pack={
            "incident": {"alerts": [{"first_fired_at": _ts(9)}]},
            "topology": [["gateway", "order"], ["order", "payment"]],
            "coverage": {
                s: dict.fromkeys(("metrics", "logs", "traces", "events"), "available")
                for s in domain.SERVICES
            },
            "evidence": [log_only],
        }
    )
    ans = _cm_answer(
        service="order",
        action_id="revert_configmap",
        target="order",
        support=("E-L-001",),
        related=[],
        considered=[],
    )
    verified = _verify(pack, ans, service="order")
    first = verified.hypotheses[0]
    assert first.status == "evidence_verified"
    assert _rule(first, "V6") is False
    assert first.action.status == "blocked"
    assert verified.result.proposed_action.action_id == "none"


# ------------------------------------------------------------------ F, G, H, I: Evidence ownership, citations & cardinality


def test_g_considered_but_uncited_configmap_change_blocks_revert_configmap():
    cm_pack = _build_configmap_pack(service="order")
    log_item = {
        "id": "E-L-001",
        "type": "log_cluster",
        "service": "order",
        "summary": "config timeout calling payment",
        "data": {"is_new": True, "first_seen": _ts(7)},
    }
    cm_pack.pack["evidence"].append(log_item)
    # E-C-001 is ONLY in considered_changes, NOT in supporting_evidence or related_change_ids
    ans = _cm_answer(
        service="order",
        action_id="revert_configmap",
        target="order",
        support=("E-L-001",),
        related=[],
        considered=[
            {
                "evidence_id": "E-C-001",
                "verdict": "likely_causal",
                "reason": "timeout edited",
            }
        ],
    )
    verified = _verify(cm_pack, ans, service="order")
    assert verified.hypotheses[0].action.status == "blocked"
    assert verified.result.proposed_action.action_id == "none"


def test_h_hallucinated_or_contradicted_configmap_evidence_blocks_revert_configmap():
    pack = _build_configmap_pack(service="order")
    # 1) Hallucinated ID only
    ans_hall = _cm_answer(
        service="order",
        action_id="revert_configmap",
        target="order",
        support=("E-C-999",),
        related=["E-C-999"],
        considered=[],
    )
    res_hall = _verify(pack, ans_hall, service="order")
    assert res_hall.hypotheses[0].status == "unsupported"
    assert res_hall.hypotheses[0].action is None
    assert res_hall.result.proposed_action.action_id == "none"

    # 2) Real E-C-001 placed in contradicting_evidence alongside a log item
    pack.pack["evidence"].append(
        {
            "id": "E-L-001",
            "type": "log_cluster",
            "service": "order",
            "summary": "timeout calling payment",
            "data": {"is_new": True, "first_seen": _ts(7)},
        }
    )
    ans_contra = _cm_answer(
        service="order",
        action_id="revert_configmap",
        target="order",
        support=("E-L-001",),
        against=("E-C-001",),
        related=[],
        considered=[{"evidence_id": "E-C-001", "verdict": "coincidental", "reason": "r"}],
    )
    res_contra = _verify(pack, ans_contra, service="order")
    assert res_contra.hypotheses[0].action.status == "blocked"
    assert res_contra.result.proposed_action.action_id == "none"


def test_i_multiple_distinct_or_later_configmap_changes_block_while_duplicate_citations_pass():
    later_cm = Change(
        id=str(uuid.uuid4()),
        service="order",
        kind="configmap",
        at=T0 + timedelta(minutes=8),
        object_kind="ConfigMap",
        object_name="order-config",
        old={"data": {"PAYMENT_TIMEOUT_MS": "40"}},
        new={"data": {"PAYMENT_TIMEOUT_MS": "30"}, "changed_keys": ["PAYMENT_TIMEOUT_MS"]},
    )
    pack_two = _build_configmap_pack(service="order", extra_changes=[later_cm])

    # 1) Citing two distinct ConfigMap changes -> blocked
    ans_two = _cm_answer(
        service="order",
        action_id="revert_configmap",
        target="order",
        support=("E-C-001", "E-C-002"),
        related=["E-C-001", "E-C-002"],
        considered=[
            {"evidence_id": "E-C-001", "verdict": "likely_causal", "reason": "first"},
            {"evidence_id": "E-C-002", "verdict": "likely_causal", "reason": "second"},
        ],
    )
    res_two = _verify(pack_two, ans_two, service="order")
    assert res_two.hypotheses[0].action.status == "blocked"

    # 2) Citing only earlier E-C-001 when a later E-C-002 exists on order-config -> blocked
    ans_earlier = _cm_answer(
        service="order",
        action_id="revert_configmap",
        target="order",
        support=("E-C-001",),
        related=["E-C-001"],
        considered=[
            {"evidence_id": "E-C-001", "verdict": "likely_causal", "reason": "first"},
            {"evidence_id": "E-C-002", "verdict": "coincidental", "reason": "second"},
        ],
    )
    res_earlier = _verify(pack_two, ans_earlier, service="order")
    assert res_earlier.hypotheses[0].action.status == "blocked"

    # 3) Single ConfigMap change cited redundantly in BOTH supporting_evidence and related_change_ids -> allowed
    single_pack = _build_configmap_pack(service="order")
    ans_dup = _cm_answer(
        service="order",
        action_id="revert_configmap",
        target="order",
        support=("E-C-001",),
        related=["E-C-001"],
    )
    res_dup = _verify(single_pack, ans_dup, service="order")
    assert res_dup.hypotheses[0].action.status == "proposed"


# ------------------------------------------------------------------ J, K, L, M, N, P: Policy, target, params, category, missing/redacted history


@pytest.mark.parametrize("bad_target", ["postgres", "gateway", "auth"])
def test_j_unsupported_service_targets_refused(bad_target):
    policy = verifier_policy_adapter()
    req = vf.ActionRequest(
        "revert_configmap",
        bad_target,
        bad_target,
        {},
        fault_category="config_error",
        hypothesis_status="evidence_verified",
    )
    assert policy(req) is not None
    assert vf.check_action(req) is not None
    assert vf.check_action(req, policy=policy) is not None


@pytest.mark.parametrize(
    "bad_params",
    [
        {"PAYMENT_TIMEOUT_MS": "1500"},
        {"configmap": "order-config"},
        {"namespace": "kube-system"},
    ],
)
def test_k_non_empty_or_invented_params_rejected(bad_params):
    policy = verifier_policy_adapter()
    req = vf.ActionRequest(
        "revert_configmap",
        "order",
        "order",
        bad_params,
        fault_category="config_error",
        hypothesis_status="evidence_verified",
    )
    assert policy(req) is not None
    assert vf.check_action(req) is not None


def test_l_m_missing_or_incompatible_category_rejected_while_rollback_preserved():
    policy = verifier_policy_adapter()

    # Missing fault_category
    assert (
        policy(
            vf.ActionRequest(
                "revert_configmap",
                "order",
                "order",
                {},
                hypothesis_status="evidence_verified",
            )
        )
        is not None
    )
    assert (
        vf.check_action(
            vf.ActionRequest(
                "revert_configmap",
                "order",
                "order",
                {},
                hypothesis_status="evidence_verified",
            )
        )
        is not None
    )

    # Incompatible categories
    for bad_cat in ("deployment_regression", "pod_failure", "network_latency"):
        req = vf.ActionRequest(
            "revert_configmap",
            "order",
            "order",
            {},
            fault_category=bad_cat,
            hypothesis_status="evidence_verified",
        )
        assert policy(req) is not None
        assert vf.check_action(req) is not None

        pack = _build_configmap_pack(service="order")
        res = _verify(
            pack,
            _cm_answer(
                service="order",
                action_id="revert_configmap",
                target="order",
                category=bad_cat,
            ),
            service="order",
        )
        assert res.hypotheses[0].action is None or res.hypotheses[0].action.status == "blocked"

    # Rollback remains allowed without config_error restriction
    assert policy(vf.ActionRequest("rollback_deployment", "order", "order")) is None


def test_n_wrong_target_or_resource_identity_blocks_revert_configmap():
    pack = _build_configmap_pack(service="order")
    # 1) proposed_action.target != suspected_service
    res_svc = _verify(
        pack,
        _cm_answer(service="order", action_id="revert_configmap", target="payment"),
        service="order",
    )
    assert res_svc.hypotheses[0].action.status == "blocked"

    # 2) Cited ConfigMap change belongs to catalog, while suspected_service is order
    pack_other = _build_configmap_pack(service="catalog", cm_name="catalog-config", key="DB_POOL_SIZE", old_val="5", new_val="1")
    pack_other.pack["evidence"].append(
        {
            "id": "E-L-001",
            "type": "log_cluster",
            "service": "order",
            "summary": "timeout calling catalog",
            "data": {"is_new": True, "first_seen": _ts(7)},
        }
    )
    res_other = _verify(
        pack_other,
        _cm_answer(
            service="order",
            action_id="revert_configmap",
            target="order",
            support=("E-C-001", "E-L-001"),
            related=["E-C-001"],
        ),
        service="order",
    )
    assert res_other.hypotheses[0].action.status == "blocked"


@pytest.mark.parametrize(
    ("key", "old_val", "new_val"),
    [
        ("PAYMENT_TIMEOUT_MS", None, "40"),  # missing previous value
        ("CUSTOM_SECRET_KEY", "abc", "xyz"),  # unallowlisted -> redacted in pack
        ("DB_PASSWORD", "oldpass123", "newpass123"),  # sensitive key
    ],
)
def test_p_missing_redacted_or_sensitive_config_history_blocks_revert_configmap(
    key, old_val, new_val
):
    pack = _build_configmap_pack(
        service="order", key=key, old_val=old_val, new_val=new_val
    )
    res = _verify(
        pack,
        _cm_answer(service="order", action_id="revert_configmap", target="order"),
        service="order",
    )
    assert res.hypotheses[0].action.status == "blocked"
    assert res.result.proposed_action.action_id == "none"


@pytest.mark.parametrize("bad_cat", ["unknown", "no_clear_fault"])
def test_p_unknown_and_no_clear_fault_carry_no_action_for_revert_configmap(bad_cat):
    pack = _build_configmap_pack(service="order")
    res = _verify(
        pack,
        _cm_answer(
            service="order",
            action_id="revert_configmap",
            target="order",
            category=bad_cat,
        ),
        service="order",
    )
    assert res.hypotheses[0].action is None
    assert _rule(res.hypotheses[0], "V6") is False
    assert res.result.proposed_action.action_id == "none"


# ------------------------------------------------------------------ Q & R: End-to-end persistence & downstream boundary enforcement


class _SyntheticLiveSource:
    """Minimal live TelemetrySource backed by real ChangeStore + Postgres ChangeEvents."""

    mode = "live"

    def __init__(self, sessions, *, anomaly_service: str = "order") -> None:
        self._sessions = sessions
        self._anomaly_service = anomaly_service
        self._store = ChangeStore(sessions=sessions)

    def now(self) -> datetime:
        return T0 + timedelta(minutes=15)

    def health(self):
        return {
            "prometheus": "available",
            "loki": "unreachable",
            "jaeger": "unreachable",
            "kubernetes": "unreachable",
        }

    def prom_query(self, promql: str, at: datetime):
        return []

    def prom_query_range(self, promql: str, start: datetime, end: datetime, step_s: float):
        if f'service_name="{self._anomaly_service}"' in promql:
            pts = []
            cur = start.replace(second=0, microsecond=0)
            idx = 0
            while cur <= end:
                if "5.." in promql:
                    base = 0.001 if idx % 2 == 0 else 0.002
                    val = 0.45 if cur >= T0 + timedelta(minutes=8) else base
                elif "histogram_quantile" in promql:
                    base = 0.05 if idx % 2 == 0 else 0.06
                    val = 0.80 if cur >= T0 + timedelta(minutes=8) else base
                else:
                    val = 10.0
                pts.append(Point(at=cur, value=val))
                cur += timedelta(minutes=1)
                idx += 1
            return [Series(labels={"service_name": self._anomaly_service}, points=pts)]
        return []

    def prom_alerts(self):
        return [
            Alert(
                name="HighErrorRate",
                labels={"service_name": "gateway", "severity": "critical"},
                state="firing",
                active_at=T0 + timedelta(minutes=9),
                value=0.45,
            )
        ]

    def loki_query_range(self, *args, **kwargs):
        return TelemetryMissing(source="loki", key="mock", reason="disabled")

    def loki_metric_range(self, *args, **kwargs):
        return TelemetryMissing(source="loki", key="mock", reason="disabled")

    def jaeger_services(self):
        return TelemetryMissing(source="jaeger", key="mock", reason="disabled")

    def jaeger_find_traces(self, *args, **kwargs):
        return TelemetryMissing(source="jaeger", key="mock", reason="disabled")

    def jaeger_get_trace(self, *args, **kwargs):
        return TelemetryMissing(source="jaeger", key="mock", reason="disabled")

    def jaeger_dependencies(self, *args, **kwargs):
        return TelemetryMissing(source="jaeger", key="mock", reason="disabled")

    def k8s_pods(self):
        return TelemetryMissing(source="kubernetes", key="mock", reason="disabled")

    def k8s_events(self, *args, **kwargs):
        return TelemetryMissing(source="kubernetes", key="mock", reason="disabled")

    def k8s_deployments(self):
        return TelemetryMissing(source="kubernetes", key="mock", reason="disabled")

    def k8s_replicasets(self):
        return TelemetryMissing(source="kubernetes", key="mock", reason="disabled")

    def k8s_configmaps(self):
        return TelemetryMissing(source="kubernetes", key="mock", reason="disabled")

    def k8s_pod_logs(self, *args, **kwargs):
        return TelemetryMissing(source="kubernetes", key="mock", reason="disabled")

    def changes(self, start: datetime, end: datetime):
        return self._store.changes(start, end, "shop")

    def topology(self, start: datetime, end: datetime):
        return topology_from([])


class _ScriptedTransport:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def send(self, request):
        return TransportResult(
            json.dumps(self._payload), "STOP", 1000, 300, 50
        )


def test_q_r_end_to_end_investigation_persists_revert_configmap_and_enforces_downstream_gates(
    sessions, make_settings, monkeypatch, tmp_path
):
    settings = make_settings(
        telemetry_source="live",
        approval_hmac_key=SecretStr("k" * 32),
    )
    cm_event_id = uuid.uuid4()
    with sessions.begin() as session:
        seed_services(session)
        approver = User(
            username="phaseg-approver",
            password_hash="not-used",
            role="approver",
            display_name="Phase G Approver",
        )
        session.add(approver)
        session.add(
            ChangeEvent(
                id=cm_event_id,
                service="order",
                kind="configmap",
                at=T0 + timedelta(minutes=7),
                namespace="shop",
                object_kind="ConfigMap",
                object_name="order-config",
                summary="order-config edited: PAYMENT_TIMEOUT_MS",
                old={"data": {"PAYMENT_TIMEOUT_MS": "1500", "LOG_LEVEL": "INFO"}},
                new={
                    "data": {"PAYMENT_TIMEOUT_MS": "40", "LOG_LEVEL": "INFO"},
                    "changed_keys": ["PAYMENT_TIMEOUT_MS"],
                    "uid": "cm-uid-order-1",
                    "resource_version": "42",
                },
            )
        )
        res = ingest_alert(
            session,
            AlertIn(
                name="HighErrorRate",
                service="gateway",
                severity="critical",
                source="prometheus",
                starts_at=T0 + timedelta(minutes=9),
            ),
            settings=settings,
            now=T0 + timedelta(minutes=9),
        )
        incident_id = res.incident.id
        inv, created = start_investigation(
            session,
            incident_id,
            settings=settings,
            now=T0 + timedelta(minutes=9),
        )
        assert created is True
        inv_id = inv.id
        approver_id = approver.id

    payload = {
        "summary": "order PAYMENT_TIMEOUT_MS misconfigured",
        "symptom_services": ["gateway"],
        "hypotheses": [
            {
                "rank": 1,
                "suspected_service": "order",
                "fault_category": "config_error",
                "mechanism": "PAYMENT_TIMEOUT_MS lowered to 40ms",
                "supporting_evidence": [
                    {"evidence_id": "E-C-001", "claim": "ConfigMap change reduced timeout"},
                    {"evidence_id": "E-M-001", "claim": "5xx ratio spiked on order"},
                ],
                "related_change_ids": ["E-C-001"],
                "causality_note": "edit at +7m preceded failures at +8m",
                "confidence": "high",
                "confirm_by": "inspect order-config PAYMENT_TIMEOUT_MS",
            }
        ],
        "considered_changes": [
            {
                "evidence_id": "E-C-001",
                "verdict": "likely_causal",
                "reason": "PAYMENT_TIMEOUT_MS dropped 1500 -> 40",
            }
        ],
        "uncertainty": "could be downstream payment slowness",
        "recommended_next_step": "dry-run and approve revert_configmap on order",
        "proposed_action": {
            "action_id": "revert_configmap",
            "target": "order",
            "rationale": "restore PAYMENT_TIMEOUT_MS to 1500",
            "expected_effect": "order calls to payment succeed",
            "risk": "medium",
        },
    }
    config = GeminiSettings(
        api_key="test",
        model_investigate="gemini-3.8-flash",
        model_light="gemini-3.5-flash-lite",
        call_log_path=tmp_path / "calls.jsonl",
        fallback_enabled=False,
    )
    monkeypatch.setattr(investigator, "_load_gemini_settings", lambda: config)
    monkeypatch.setattr(
        investigator,
        "_make_client",
        lambda s, **kw: GeminiClient(
            s,
            transport=_ScriptedTransport(payload),
            rate_limiter=RateLimiter(),
            sleep=lambda _s: None,
            **kw,
        ),
    )

    monkeypatch.setattr(
        "app.investigations.runner.get_telemetry_source",
        lambda _s: _SyntheticLiveSource(sessions),
    )
    kube = FakeKube()
    executor = Executor(
        kube,
        DbAuditSink(sessions),
        SecretStr("k" * 32),
        services=SERVICES,
    )
    registry = Registry()
    registry.add("investigate", investigate_handler(settings))
    registry.add("dry_run_action", dry_run_action_handler(settings, lambda: executor))

    inv_job = claim_job(sessions, "test-investigate")
    assert inv_job is not None and inv_job.kind == "investigate"
    run_job(sessions, inv_job, settings, registry)

    with sessions() as session:
        stored_inv = session.get(Investigation, inv_id)
        assert stored_inv.status == "done"
        assert stored_inv.result["prompt_version"] == PROMPT_VERSION
        hyp_row = session.scalars(
            select(Hypothesis).where(Hypothesis.investigation_id == inv_id)
        ).one()
        assert (hyp_row.service, hyp_row.category, hyp_row.status) == (
            "order",
            "config_error",
            "evidence_verified",
        )
        cc_row = session.scalars(
            select(ConsideredChange).where(ConsideredChange.investigation_id == inv_id)
        ).one()
        assert (cc_row.evidence_id, cc_row.change_event_id) == ("E-C-001", cm_event_id)
        he_rows = list(
            session.scalars(
                select(HypothesisEvidence).where(HypothesisEvidence.hypothesis_id == hyp_row.id)
            )
        )
        assert {(r.evidence_id, r.relation, r.verification) for r in he_rows} == {
            ("E-C-001", "supports", "verified"),
            ("E-M-001", "supports", "verified"),
        }
        action_row = session.scalars(
            select(Action).where(Action.investigation_id == inv_id)
        ).one()
        assert (action_row.action_id, action_row.target, action_row.params) == (
            "revert_configmap",
            "order",
            {},
        )
        assert action_row.status == "proposed"
        assert action_row.dry_run_diff is None
        assert action_row.action_hash is None
        assert action_row.approval_token is None
        action_id = action_row.id

    # Downstream dry-run + approval succeeds through Phase B-E pipeline
    with sessions.begin() as session:
        user = session.get(User, approver_id)
        queue_dry_run_action(session, action_id, user=user, settings=settings)

    job = claim_job(sessions, "test-dry-run")
    assert job is not None and job.kind == "dry_run_action"
    run_job(sessions, job, settings, registry)

    with sessions.begin() as session:
        user = session.get(User, approver_id)
        approved_action, _ = approve_action(
            session, action_id, typed_target="order", user=user, settings=settings
        )
        assert approved_action.status == "approved"
        assert approved_action.dry_run_diff["expected"]["configmap"] == "order-config"
        assert approved_action.dry_run_diff["expected"]["changes"] == [
            {"key": "PAYMENT_TIMEOUT_MS", "from_value": "40", "to_value": "1500"}
        ]
        # R: AI never ran K8s mutations directly
        assert kube.configmap_patches and all(dr for _n, _ops, dr in kube.configmap_patches)
        assert kube.real_patches == []

    # R: AI suggestion cannot bypass missing historical old.data downstream
    with sessions.begin() as session:
        ce = session.get(ChangeEvent, cm_event_id)
        ce.old = {}  # remove old.data after AI proposed the action
        new_action = Action(
            incident_id=incident_id,
            investigation_id=inv_id,
            hypothesis_id=hyp_row.id,
            action_id="revert_configmap",
            target="order",
            params={},
            risk="medium",
            status="proposed",
        )
        session.add(new_action)
        session.flush()
        bad_action_id = new_action.id

    with sessions.begin() as session:
        user = session.get(User, approver_id)
        with pytest.raises(ActionReasonGoneError):
            queue_dry_run_action(session, bad_action_id, user=user, settings=settings)


def test_o_s7_rollback_compatibility_with_verifier_policy_adapter():
    fixtures = Path(__file__).resolve().parents[1] / "app" / "ai" / "fixtures"
    raw = json.loads((fixtures / "s7_pack_input.json").read_text(encoding="utf-8"))
    pack = build_pack(PackInputs.model_validate(raw))
    rca = RcaResult(
        candidates=tuple(
            _scores(c["service"], score=c["score"], **c["components"])
            for c in raw["candidates"]
        ),
        onsets=(),
        origin=OriginShares(
            shares={}, n_error_traces=0, n_traces_seen=0, low_sample=True
        ),
        self_time=SelfTimeShares(
            shares={},
            added_ms={},
            added_median_ms={},
            total_added_ms=0.0,
            new_operations_count=0,
            baseline_traces_missing=False,
        ),
        edge_gaps=(),
        version_splits=(),
        considered_changes=(),
        platform_signatures=(),
        log_signatures=(),
    )
    start = datetime.fromisoformat(pack.pack["incident"]["window"]["start"])
    result = InvestigationResult.model_validate(
        {
            "summary": "payment 1.5.0 regression",
            "symptom_services": ["order", "gateway"],
            "hypotheses": [
                {
                    "rank": 1,
                    "suspected_service": "payment",
                    "fault_category": "deployment_regression",
                    "mechanism": "new version fails USD charges",
                    "supporting_evidence": [
                        {"evidence_id": eid, "claim": f"claim about {eid}"}
                        for eid in ("E-C-001", "E-M-001", "E-L-001", "E-T-001", "E-V-001")
                    ],
                    "related_change_ids": ["E-C-001"],
                    "causality_note": "timing and version split",
                    "confidence": "high",
                    "confirm_by": "compare versions",
                }
            ],
            "considered_changes": [
                {"evidence_id": "E-C-001", "verdict": "likely_causal", "reason": "r"},
                {"evidence_id": "E-C-002", "verdict": "coincidental", "reason": "r"},
            ],
            "uncertainty": "could be transient",
            "recommended_next_step": "Review rollback",
            "proposed_action": {
                "action_id": "rollback_deployment",
                "target": "payment",
                "rationale": "restore healthy 1.4.0",
                "expected_effect": "errors stop",
                "risk": "low",
            },
        }
    )
    verified = vf.verify(
        result,
        pack,
        rca,
        scoring_start=start,
        policy=verifier_policy_adapter(),
    )
    assert verified.hypotheses[0].status == "evidence_verified"
    assert verified.hypotheses[0].action.status == "proposed"
    assert verified.result.proposed_action.action_id == "rollback_deployment"


def test_verifier_catalog_and_prompt_contract_consistency():
    from app.actions.catalog import CONFIGMAP_NAME_BY_TARGET

    assert vf.DEFAULT_CATALOG.keys() == ACTION_CATALOG.keys()
    for name in ACTION_CATALOG:
        assert vf.DEFAULT_CATALOG[name].supported == ACTION_CATALOG[name].supported
    assert dict(vf._CONFIGMAP_BY_SERVICE) == dict(CONFIGMAP_NAME_BY_TARGET)
    assert PROMPT_VERSION == "investigate_v4"
    text = load_prompt()
    assert "revert_configmap" in text
    assert "rollback_deployment" in text
    assert payload_problems(text, CONTENTS_PREFIX + "{}") == []


def test_k_unvalidated_proposal_params_blocked_in_with_action():
    pack = _build_configmap_pack(service="order")
    ans = _cm_answer(service="order", action_id="revert_configmap", target="order")
    verified_hyp = _verify(pack, ans, service="order").hypotheses[0]
    raw_proposal = {
        "action_id": "revert_configmap",
        "target": "order",
        "params": {"PAYMENT_TIMEOUT_MS": "1500"},
        "rationale": "invented param",
        "expected_effect": "errors stop",
        "risk": "medium",
    }
    checked = vf._with_action(
        vf.VerifiedHypothesis(
            rank=verified_hyp.rank,
            suspected_service=verified_hyp.suspected_service,
            fault_category=verified_hyp.fault_category,
            status=verified_hyp.status,
            status_reason=verified_hyp.status_reason,
            citations=verified_hyp.citations,
            dropped_ids=verified_hyp.dropped_ids,
            related_change_ids=verified_hyp.related_change_ids,
            contradictions=verified_hyp.contradictions,
            rules=verified_hyp.rules[:-1],
            missing_evidence=verified_hyp.missing_evidence,
            llm_confidence=verified_hyp.llm_confidence,
            confidence=verified_hyp.confidence,
            action=None,
        ),
        raw_proposal,
        None,
        verifier_policy_adapter(),
        items={item["id"]: item for item in pack.pack["evidence"]},
        pack=pack.pack,
    )
    assert checked.action.status == "blocked"
    assert "parameters" in (checked.action.reason or "").lower()


def test_q_s8_deployment_env_end_to_end_persists_rollback_and_blocks_revert_configmap(
    sessions, make_settings, monkeypatch, tmp_path
):
    settings = make_settings(
        telemetry_source="live",
        approval_hmac_key=SecretStr("k" * 32),
    )
    rollout_event_id = uuid.uuid4()
    side = {"replicas": 1, "restarted_at": None, "annotations": {}, "images": {"order": "shoplite:order-2.0.1"}}
    with sessions.begin() as session:
        seed_services(session)
        session.add(
            ChangeEvent(
                id=rollout_event_id,
                service="order",
                kind="rollout",
                at=T0 + timedelta(minutes=7),
                namespace="shop",
                object_kind="Deployment",
                object_name="order",
                revision=3,
                summary="order rollout: env PAYMENT_TIMEOUT_MS (not set) -> 40, revision 3",
                old={**side, "env": {"order": {"POD_NAME": None}}, "template_hash": "a"},
                new={
                    **side,
                    "env": {"order": {"POD_NAME": None, "PAYMENT_TIMEOUT_MS": "40"}},
                    "template_hash": "b",
                },
            )
        )
        res = ingest_alert(
            session,
            AlertIn(
                name="HighErrorRate",
                service="gateway",
                severity="critical",
                source="prometheus",
                starts_at=T0 + timedelta(minutes=9),
            ),
            settings=settings,
            now=T0 + timedelta(minutes=9),
        )
        incident_id = res.incident.id

    def run_with_action(
        action_id: str, *, started_at: datetime
    ) -> tuple[uuid.UUID, Investigation]:
        with sessions.begin() as session:
            inv, created = start_investigation(
                session, incident_id, settings=settings, now=started_at
            )
            assert created is True
            inv_id = inv.id
        payload = {
            "summary": "order env PAYMENT_TIMEOUT_MS override",
            "symptom_services": ["gateway"],
            "hypotheses": [
                {
                    "rank": 1,
                    "suspected_service": "order",
                    "fault_category": "config_error",
                    "mechanism": "Deployment env PAYMENT_TIMEOUT_MS set to 40",
                    "supporting_evidence": [
                        {"evidence_id": "E-C-001", "claim": "rollout changed env"},
                        {"evidence_id": "E-M-001", "claim": "order 5xx spiked"},
                    ],
                    "related_change_ids": ["E-C-001"],
                    "causality_note": "env rollout preceded failure",
                    "confidence": "high",
                    "confirm_by": "check Deployment order env",
                }
            ],
            "considered_changes": [
                {
                    "evidence_id": "E-C-001",
                    "verdict": "likely_causal",
                    "reason": "Deployment env edited",
                }
            ],
            "uncertainty": "could be downstream",
            "recommended_next_step": "review action",
            "proposed_action": {
                "action_id": action_id,
                "target": "order",
                "rationale": "revert bad change",
                "expected_effect": "errors stop",
                "risk": "low",
            },
        }
        config = GeminiSettings(
            api_key="test",
            model_investigate="gemini-3.8-flash",
            model_light="gemini-3.5-flash-lite",
            call_log_path=tmp_path / f"calls-{action_id}.jsonl",
            fallback_enabled=False,
        )
        monkeypatch.setattr(investigator, "_load_gemini_settings", lambda: config)
        monkeypatch.setattr(
            investigator,
            "_make_client",
            lambda s, **kw: GeminiClient(
                s,
                transport=_ScriptedTransport(payload),
                rate_limiter=RateLimiter(),
                sleep=lambda _s: None,
                **kw,
            ),
        )
        monkeypatch.setattr(
            "app.investigations.runner.get_telemetry_source",
            lambda _s: _SyntheticLiveSource(sessions),
        )
        registry = Registry()
        registry.add("investigate", investigate_handler(settings))
        inv_job = claim_job(sessions, f"test-investigate-{action_id}")
        assert inv_job is not None and inv_job.kind == "investigate"
        run_job(sessions, inv_job, settings, registry)
        with sessions() as session:
            inv_row = session.get(Investigation, inv_id)
            assert inv_row.status == "done"
            return inv_id, inv_row

    # 1) rollback_deployment on S8 Deployment env change -> proposed
    inv_rb_id, inv_rb = run_with_action(
        "rollback_deployment", started_at=T0 + timedelta(minutes=9)
    )
    with sessions() as session:
        rb_action = session.scalars(
            select(Action).where(Action.investigation_id == inv_rb_id)
        ).one()
        assert (rb_action.action_id, rb_action.target, rb_action.status) == (
            "rollback_deployment",
            "order",
            "proposed",
        )
    assert inv_rb.result["proposed_action"]["action_id"] == "rollback_deployment"

    # 2) revert_configmap on S8 Deployment env change -> blocked and dropped to "none"
    inv_cm_id, inv_cm = run_with_action(
        "revert_configmap", started_at=T0 + timedelta(minutes=10)
    )
    assert inv_cm_id != inv_rb_id
    with sessions() as session:
        cm_action = session.scalars(
            select(Action).where(Action.investigation_id == inv_cm_id)
        ).one()
        assert (cm_action.action_id, cm_action.target, cm_action.status) == (
            "revert_configmap",
            "order",
            "blocked",
        )
    assert inv_cm.result["proposed_action"]["action_id"] == "none"


def test_evidence_deduplication_and_downstream_change_event_id_invariant(
    sessions, make_settings
):
    """ConsideredChange PK (investigation_id, change_event_id) enforces 1:1 event rows
    per investigation, while Phase B deduplicates overlapping HypothesisEvidence and
    related_change_ids references pointing to that single ChangeEvent."""
    from tests.test_configmap_policy_and_approval import _seed_configmap_world

    ctx = _seed_configmap_world(sessions, make_settings, with_dry_run_done=False)
    # 1) Populate Investigation.result with overlapping related_change_ids = ["E-C-001"] alongside HypothesisEvidence("E-C-001")
    with sessions.begin() as session:
        inv = session.get(Investigation, ctx["investigation_id"])
        inv.result = {
            "hypotheses": [
                {
                    "rank": 1,
                    "suspected_service": "order",
                    "fault_category": "config_error",
                    "related_change_ids": ["E-C-001", "E-C-001"],
                }
            ]
        }

    # Downstream Phase B deduplicates overlapping citations via change_event_id and permits dry-run queueing
    with sessions.begin() as session:
        user = session.get(User, ctx["approver"].id)
        action, job = queue_dry_run_action(
            session, ctx["action_id"], user=user, settings=ctx["settings"]
        )
        assert action.status == "proposed"
        assert job.kind == "dry_run_action"


@pytest.mark.parametrize(
    ("object_mode", "should_allow"),
    [
        ("missing", False),
        ("none", False),
        ("empty", False),
        ("wrong", False),
        ("correct", True),
    ],
)
def test_review_1_missing_none_empty_or_wrong_configmap_object_blocked(
    object_mode, should_allow
):
    pack = _build_configmap_pack(service="order")
    data = pack.pack["evidence"][0]["data"]
    if object_mode == "missing":
        data.pop("object", None)
    elif object_mode == "none":
        data["object"] = None
    elif object_mode == "empty":
        data["object"] = ""
    elif object_mode == "wrong":
        data["object"] = "ConfigMap/catalog-config"
    else:
        assert data["object"] == "ConfigMap/order-config"

    verified = _verify(
        pack,
        _cm_answer(service="order", action_id="revert_configmap", target="order"),
        service="order",
    )
    if should_allow:
        assert verified.hypotheses[0].action.status == "proposed"
        assert verified.result.proposed_action.action_id == "revert_configmap"
    else:
        assert verified.hypotheses[0].action.status == "blocked"
        assert verified.result.proposed_action.action_id == "none"


def test_review_2_contradicted_or_unverified_citation_cannot_reenter_via_related_change_ids():
    # 1) Cross-service contradicting_evidence (verification="unverified") re-appearing in related_change_ids
    cm_pack = _build_configmap_pack(service="order")
    cm_pack.pack["evidence"].append(
        {
            "id": "E-L-001",
            "type": "log_cluster",
            "service": "order",
            "summary": "timeout calling payment",
            "data": {"is_new": True, "first_seen": _ts(7)},
        }
    )
    cm_pack.pack["evidence"].append(
        {
            "id": "E-C-002",
            "type": "change",
            "service": "inventory",  # outside symptom chain -> contradicting citation is verification="unverified"
            "at": _ts(7),
            "summary": "inventory-config edited",
            "data": {
                "kind": "configmap",
                "object": "ConfigMap/inventory-config",
                "keys": {"INVENTORY_POOL_SIZE": {"from": "3", "to": "1"}},
            },
        }
    )
    ans_unverified_contra = _cm_answer(
        service="order",
        action_id="revert_configmap",
        target="order",
        support=("E-L-001",),
        against=("E-C-001",),
        related=["E-C-001"],
        considered=[{"evidence_id": "E-C-001", "verdict": "coincidental", "reason": "r"}],
    )
    res_contra = _verify(cm_pack, ans_unverified_contra, service="order")
    assert res_contra.hypotheses[0].action.status == "blocked"

    # Simulate E-C-002 (cross-service, relation="contradicts", verification="unverified") also listed in related_change_ids
    res_cross_contra = _verify(
        cm_pack,
        _cm_answer(
            service="order",
            action_id="revert_configmap",
            target="order",
            support=("E-L-001",),
            against=("E-C-002",),
            related=["E-C-002"],
            considered=[
                {"evidence_id": "E-C-001", "verdict": "coincidental", "reason": "r"},
                {"evidence_id": "E-C-002", "verdict": "coincidental", "reason": "r"},
            ],
        ),
        service="order",
    )
    assert res_cross_contra.hypotheses[0].action.status == "blocked"

    # 2) Verified V3 contradiction on E-C-001 re-appearing in related_change_ids -> unsupported + no action
    late_pack = _build_configmap_pack(service="order", at_minutes=12.0)  # 12m > 9m + 60s
    res_v3 = _verify(
        late_pack,
        _cm_answer(
            service="order",
            action_id="revert_configmap",
            target="order",
            support=("E-C-001",),
            related=["E-C-001"],
        ),
        service="order",
    )
    assert res_v3.hypotheses[0].status == "unsupported"
    assert res_v3.hypotheses[0].action is None

    # 3) Direct _configmap_evidence_problem blocks any cited ID whose relation == "contradicts" even with verification="unverified"
    hyp_stub = vf.VerifiedHypothesis(
        rank=1,
        suspected_service="order",
        fault_category="config_error",
        status="evidence_verified",
        status_reason=None,
        citations=(
            vf.CheckedCitation("E-C-001", "contradicts", "unverified", "not causal", "model"),
        ),
        dropped_ids=(),
        related_change_ids=("E-C-001",),
        contradictions=(),
        rules=(),
        missing_evidence=(),
        llm_confidence="high",
        confidence=vf.conf.compute(
            verified_share=1.0,
            scorer_agreement=1.0,
            coverage=1.0,
            model_label="high",
            contradicted=False,
        ),
        action=None,
    )
    problem = vf._configmap_evidence_problem(
        hyp_stub,
        {i["id"]: i for i in cm_pack.pack["evidence"]},
        cm_pack.pack,
    )
    assert problem is not None


def test_review_3_mixed_configmap_and_deployment_env_override_blocks_revert_configmap():
    side = {"replicas": 1, "restarted_at": None, "annotations": {}, "images": {"order": "shoplite:order-2.0.1"}}
    cm_change = Change(
        id=str(uuid.uuid4()),
        service="order",
        kind="configmap",
        at=T0 + timedelta(minutes=6),
        object_kind="ConfigMap",
        object_name="order-config",
        old={"data": {"PAYMENT_TIMEOUT_MS": "1500"}},
        new={"data": {"PAYMENT_TIMEOUT_MS": "40"}, "changed_keys": ["PAYMENT_TIMEOUT_MS"]},
    )
    env_override_rollout = Change(
        id=str(uuid.uuid4()),
        service="order",
        kind="rollout",
        at=T0 + timedelta(minutes=7),
        object_kind="Deployment",
        object_name="order",
        old={**side, "env": {"order": {"POD_NAME": None}}, "template_hash": "a"},
        new={**side, "env": {"order": {"POD_NAME": None, "PAYMENT_TIMEOUT_MS": "40"}}, "template_hash": "b"},
    )
    mixed_pack = build_pack(
        PackInputs(
            incident={
                "incident_id": "INC-0001",
                "window_start": T0,
                "window_end": T0 + timedelta(minutes=15),
                "alerts": [
                    {
                        "name": "HighErrorRate",
                        "service": "gateway",
                        "severity": "critical",
                        "first_fired_at": T0 + timedelta(minutes=9),
                    }
                ],
            },
            changes=[to_pack_change(cm_change), to_pack_change(env_override_rollout)],
        )
    )
    cm_eid = next(
        e["id"] for e in mixed_pack.pack["evidence"] if e["data"]["kind"] == "configmap"
    )
    env_eid = next(
        e["id"] for e in mixed_pack.pack["evidence"] if e["data"]["kind"] == "rollout"
    )

    # 1) Both cited in hypothesis -> blocked (reverting ConfigMap alone leaves env override active)
    res_both = _verify(
        mixed_pack,
        _cm_answer(
            service="order",
            action_id="revert_configmap",
            target="order",
            support=(cm_eid, env_eid),
            related=[cm_eid, env_eid],
            considered=[
                {"evidence_id": cm_eid, "verdict": "likely_causal", "reason": "cm"},
                {"evidence_id": env_eid, "verdict": "likely_causal", "reason": "env"},
            ],
        ),
        service="order",
    )
    assert res_both.hypotheses[0].action.status == "blocked"
    assert res_both.result.proposed_action.action_id == "none"

    # 2) Only ConfigMap cited while active Deployment env override sits in pack -> still blocked
    res_uncited_env = _verify(
        mixed_pack,
        _cm_answer(
            service="order",
            action_id="revert_configmap",
            target="order",
            support=(cm_eid,),
            related=[cm_eid],
            considered=[
                {"evidence_id": cm_eid, "verdict": "likely_causal", "reason": "cm"},
                {"evidence_id": env_eid, "verdict": "coincidental", "reason": "env"},
            ],
        ),
        service="order",
    )
    assert res_uncited_env.hypotheses[0].action.status == "blocked"

    # 3) If a later rollout cleared that Deployment env override, ConfigMap revert is allowed again
    env_cleared_rollout = Change(
        id=str(uuid.uuid4()),
        service="order",
        kind="rollout",
        at=T0 + timedelta(minutes=8),
        object_kind="Deployment",
        object_name="order",
        old={**side, "env": {"order": {"POD_NAME": None, "PAYMENT_TIMEOUT_MS": "40"}}, "template_hash": "b"},
        new={**side, "env": {"order": {"POD_NAME": None}}, "template_hash": "c"},
    )
    cleared_pack = build_pack(
        PackInputs(
            incident={
                "incident_id": "INC-0001",
                "window_start": T0,
                "window_end": T0 + timedelta(minutes=15),
                "alerts": [
                    {
                        "name": "HighErrorRate",
                        "service": "gateway",
                        "severity": "critical",
                        "first_fired_at": T0 + timedelta(minutes=9),
                    }
                ],
            },
            changes=[
                to_pack_change(cm_change),
                to_pack_change(env_override_rollout),
                to_pack_change(env_cleared_rollout),
            ],
        )
    )
    cm_eid_cleared = next(
        e["id"] for e in cleared_pack.pack["evidence"] if e["data"]["kind"] == "configmap"
    )
    other_eids = [
        e["id"] for e in cleared_pack.pack["evidence"] if e["id"] != cm_eid_cleared
    ]
    res_cleared = _verify(
        cleared_pack,
        _cm_answer(
            service="order",
            action_id="revert_configmap",
            target="order",
            support=(cm_eid_cleared,),
            related=[cm_eid_cleared],
            considered=[
                {"evidence_id": cm_eid_cleared, "verdict": "likely_causal", "reason": "cm"},
                *(
                    {"evidence_id": oid, "verdict": "coincidental", "reason": "cleared"}
                    for oid in other_eids
                ),
            ],
        ),
        service="order",
    )
    assert res_cleared.hypotheses[0].action.status == "proposed"


def test_review_4_default_omitted_hypothesis_status_cannot_authorize_revert_configmap():
    policy = verifier_policy_adapter()
    # Omitting hypothesis_status must NEVER silently default to "evidence_verified" for revert_configmap
    omitted_req = vf.ActionRequest(
        "revert_configmap", "order", "order", {}, fault_category="config_error"
    )
    assert vf.check_action(omitted_req) is not None
    assert vf.check_action(omitted_req, policy=policy) is not None
    assert policy(omitted_req) is not None

    for non_verified in ("proposed", "unsupported", "human_rejected"):
        req = vf.ActionRequest(
            "revert_configmap",
            "order",
            "order",
            {},
            fault_category="config_error",
            hypothesis_status=non_verified,
        )
        assert vf.check_action(req) is not None
        assert policy(req) is not None

    # rollback_deployment backwards compatibility preserved
    assert (
        vf.check_action(
            vf.ActionRequest("rollback_deployment", "payment", "payment"),
            policy=policy,
        )
        is None
    )


def test_review_5_with_action_missing_pack_context_fails_closed_for_revert_configmap():
    pack = _build_configmap_pack(service="order")
    ans = _cm_answer(service="order", action_id="revert_configmap", target="order")
    verified_hyp = _verify(pack, ans, service="order").hypotheses[0]
    raw_proposal = {
        "action_id": "revert_configmap",
        "target": "order",
        "rationale": "restore config",
        "expected_effect": "errors stop",
        "risk": "medium",
    }
    no_context = vf._with_action(
        vf.VerifiedHypothesis(
            rank=verified_hyp.rank,
            suspected_service=verified_hyp.suspected_service,
            fault_category=verified_hyp.fault_category,
            status=verified_hyp.status,
            status_reason=verified_hyp.status_reason,
            citations=verified_hyp.citations,
            dropped_ids=verified_hyp.dropped_ids,
            related_change_ids=verified_hyp.related_change_ids,
            contradictions=verified_hyp.contradictions,
            rules=verified_hyp.rules[:-1],
            missing_evidence=verified_hyp.missing_evidence,
            llm_confidence=verified_hyp.llm_confidence,
            confidence=verified_hyp.confidence,
            action=None,
        ),
        raw_proposal,
        None,
        verifier_policy_adapter(),
        items=None,
        pack=None,
    )
    assert no_context.action is not None
    assert no_context.action.status == "blocked"
    assert "evidence pack context" in (no_context.action.reason or "")
