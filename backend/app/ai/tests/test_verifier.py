"""Offline tests for verifier.py. Packs are hand-made dicts; the S7 end-to-end test
uses build_pack() on fixtures/s7_pack_input.json."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ai import verifier as vf
from app.ai.evidence_pack import build_pack
from app.ai.pack_inputs import PackInputs
from app.ai.schemas import InvestigationResult, ProposedAction
from app.core import domain
from app.rca.types import (
    CandidateScore,
    EdgeGap,
    OnsetResult,
    OriginShares,
    RcaResult,
    SelfTimeShares,
    ServiceOnset,
    VersionSplit,
)
from app.telemetry.changes import Change, to_pack_change

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
T0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)


def ts(minutes: float = 0, seconds: float = 0) -> str:
    when = T0 + timedelta(minutes=minutes, seconds=seconds)
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ pack items


def item(eid, type_, service, summary="", at=None, **data):
    out = {"id": eid, "type": type_, "service": service, "summary": summary}
    if at is not None:
        out["at"] = at
    if data:
        out["data"] = data
    return out


def rollout(eid="E-C-001", service="payment", at=None, new="1.5.0", old="1.4.0"):
    return item(
        eid,
        "change",
        service,
        at=at or ts(7),
        kind="rollout",
        **{"from": f"shop:{service}-{old}", "to": f"shop:{service}-{new}"},
    )


def change(eid="E-C-001", service="payment", kind="configmap", **data):
    return item(eid, "change", service, at=ts(7), kind=kind, **data)


def metric(eid="E-M-001", service="payment", signal="5xx ratio", onset=None, z=None):
    return item(eid, "metric", service, f"{service} {signal}", onset=onset, z=z)


def log(eid="E-L-001", service="payment", template="boom", first_seen=None, new=True):
    return item(
        eid,
        "log_cluster",
        service,
        f"New template '{template}'",
        first_seen=first_seen or ts(8),
        is_new=new,
    )


def event(eid="E-K-001", service="payment", reason="BackOff", message="", at=None):
    return item(
        eid,
        "k8s_event",
        service,
        f"{reason} on Pod/{service}-1, once",
        at=at or ts(7),
        first_message=message,
    )


def trace(eid="E-T-001", spans=(("gateway", "GET /", 500, {"self_ms": 5}),)):
    return item(eid, "trace", spans[0][0], at=ts(11), spans=[list(s) for s in spans])


def split(eid="E-V-001", service="payment", old=(100, 0.0), new=(100, 0.2)):
    sides = {"1.4.0": old, "1.5.0": new}
    return item(
        eid,
        "version_split",
        service,
        **{v: {"requests": n, "ratio_5xx": r} for v, (n, r) in sides.items() if n},
    )


ALL_AVAILABLE = dict.fromkeys(("metrics", "logs", "traces", "events"), "available")
TOPOLOGY = [["gateway", "order"], ["order", "payment"], ["order", "postgres"]]


def make_pack(*evidence, alert_at=None):
    return SimpleNamespace(
        pack={
            "incident": {"alerts": [{"first_fired_at": alert_at or ts(9)}]},
            "topology": TOPOLOGY,
            "coverage": {s: ALL_AVAILABLE for s in domain.SERVICES},
            "evidence": list(evidence),
        }
    )


# ------------------------------------------------------------------ rca output


def scores(service, **components) -> CandidateScore:
    values = dict.fromkeys(("A", "O", "T", "E", "K", "C", "D", "score"), 0.0)
    return CandidateScore(
        service=service,
        onset_ts=None,
        onset_source=None,
        flags=(),
        **{**values, **components},
    )


def onsets(**by_service) -> tuple[ServiceOnset, ...]:
    """rca.onsets rows: service=timestamp string, or None for no onset."""
    return tuple(
        ServiceOnset(
            service=service,
            onset_ts=None if at is None else datetime.fromisoformat(at),
            onset_source=None if at is None else "log",
            metric_onset_ts=None,
            strength_a=0.0,
            missing_data=False,
            signals=(),
        )
        for service, at in by_service.items()
    )


def make_rca(
    *candidates, added_ms=None, added_median_ms=None, gaps=(), at=()
) -> RcaResult:
    """added_median_ms: as added_ms unless given."""
    return RcaResult(
        candidates=candidates or (scores("payment", A=0.9, O=1.0),),
        onsets=at,
        origin=OriginShares(
            shares={}, n_error_traces=0, n_traces_seen=0, low_sample=True
        ),
        self_time=SelfTimeShares(
            shares={},
            added_ms=added_ms or {},
            added_median_ms=(
                (added_ms or {}) if added_median_ms is None else added_median_ms
            ),
            total_added_ms=0.0,
            new_operations_count=0,
            baseline_traces_missing=False,
        ),
        edge_gaps=tuple(gaps),
        version_splits=(),
        considered_changes=(),
        platform_signatures=(),
        log_signatures=(),
    )


def gap(
    callee="payment",
    added=200.0,
    baseline=2.0,
    *,
    median_added=None,
    before=10,
    during=10,
) -> EdgeGap:
    """The median rises as the mean does unless `median_added` is given."""
    median_added = added if median_added is None else median_added
    return EdgeGap(
        callee=callee,
        baseline_mean_ms=baseline,
        incident_mean_ms=None if added is None else baseline + added,
        network_gap_ms_added=added,
        baseline_median_ms=baseline,
        incident_median_ms=None if median_added is None else baseline + median_added,
        n_baseline=before,
        n_incident=during,
    )


# ------------------------------------------------------------------ answers


def cites(*ids):
    return [{"evidence_id": i, "claim": f"claim about {i}"} for i in ids]


def hyp(support=("E-C-001",), against=(), rank=1, **overrides):
    return {
        "rank": rank,
        "suspected_service": "payment",
        "fault_category": "deployment_regression",
        "mechanism": "m",
        "supporting_evidence": cites(*support),
        "contradicting_evidence": cites(*against),
        "causality_note": "n",
        "confidence": "high",
        "confirm_by": "c",
        **overrides,
    }


def answer(*hypotheses, **overrides) -> InvestigationResult:
    return InvestigationResult.model_validate(
        {
            "summary": "s",
            "symptom_services": ["order", "gateway"],
            "hypotheses": list(hypotheses) or [hyp()],
            "uncertainty": "u",
            "recommended_next_step": "r",
            "proposed_action": action(),
            **overrides,
        }
    )


def action(action_id="rollback_deployment", target="payment"):
    return {
        "action_id": action_id,
        "target": target,
        "rationale": "why",
        "expected_effect": "effect",
        "risk": "low",
    }


def run(pack, result=None, rca=None, **kwargs) -> vf.VerifiedResult:
    kwargs.setdefault("scoring_start", T0)
    return vf.verify(result or answer(), pack, rca or make_rca(), **kwargs)


def rule(verified: vf.VerifiedHypothesis, name: str) -> bool | None:
    return next(r.passed for r in verified.rules if r.rule == name)


# ------------------------------------------------------------------ names


def test_names_match_domain():
    assert set(vf.V2_RULES) == set(domain.FAULT_CATEGORIES)
    assert set(vf.DEFAULT_CATALOG) == set(domain.ACTION_IDS)
    verified = run(make_pack(rollout()), answer(hyp(against=("E-C-001",))))
    first = verified.hypotheses[0]
    assert first.status in domain.HYPOTHESIS_STATUSES
    assert {c.relation for c in first.citations} <= set(domain.EVIDENCE_RELATIONS)
    assert {c.verification for c in first.citations} <= set(domain.VERIFICATIONS)
    assert first.action.status in domain.ACTION_STATUSES
    assert vf.NOT_ASSESSED_VERDICT in domain.CHANGE_VERDICTS


# ------------------------------------------------------------------ V1


def test_v1_invented_id_is_dropped_counted_and_absent():
    result = answer(
        hyp(
            support=("E-C-001", "E-M-999"),
            against=("E-L-998",),
            related_change_ids=["E-C-997", "E-C-001"],
            mechanism="see E-T-996 and E-C-001",
        ),
        summary="e-m-999 shows it",
    )
    verified = run(make_pack(rollout()), result)
    first = verified.hypotheses[0]
    assert [c.evidence_id for c in first.citations] == ["E-C-001"]
    assert first.dropped_ids == ("E-C-997", "E-L-998", "E-M-999")
    assert first.related_change_ids == ("E-C-001",)
    assert rule(first, "V1") is False
    assert verified.hallucinated_dropped == 5  # incl. both ids found only in prose
    assert first.confidence.breakdown.verified_share == 0.5
    cleaned = verified.result.model_dump_json()
    for invented in verified.hallucinated_ids:
        assert invented not in cleaned
    assert "see [removed ID] and E-C-001" in cleaned


def test_v1_duplicates_count_once():
    result = answer(
        hyp(support=("E-C-001", "E-C-001", "E-M-999", "E-M-999")),
        hyp(support=("E-M-999",), rank=2),
    )
    verified = run(make_pack(rollout()), result)
    assert len(verified.hypotheses[0].citations) == 1
    assert verified.hallucinated_dropped == 1
    assert verified.hypotheses[0].confidence.breakdown.verified_share == 0.5


def test_v1_exact_match_only():
    verified = run(make_pack(rollout()), answer(hyp(support=("E-C-001 ", "e-c-001"))))
    assert verified.hypotheses[0].citations == ()
    assert verified.hallucinated_dropped == 2


def test_v1_ids_in_considered_changes_and_missing_verdicts():
    def verdict(eid):
        return {"evidence_id": eid, "verdict": "coincidental", "reason": "r"}

    pack = make_pack(rollout(), rollout("E-C-002", "catalog"), metric())
    result = answer(
        considered_changes=[verdict("E-C-001"), verdict("E-C-555"), verdict("E-M-001")]
    )
    verified = run(pack, result)
    assert verified.hallucinated_dropped == 1
    assert verified.misplaced_ids == ("E-M-001",)
    assert [
        (c.evidence_id, c.verdict, c.assessed) for c in verified.considered_changes
    ] == [
        ("E-C-001", "coincidental", True),
        ("E-C-002", "insufficient_evidence", False),
    ]
    assert verified.not_assessed == ("E-C-002",)
    assert [c.evidence_id for c in verified.result.considered_changes] == ["E-C-001"]


# ------------------------------------------------------------------ V2

CALLER_REFUSED = log(service="order", template="payment connection refused")
SLOW_DB_TRACE = trace(
    spans=(
        ("order", "POST /orders", 200, {"self_ms": 5}),
        ("payment", "SELECT charges", 200, {"self_ms": 900}),
    )
)

# category -> (items that pass, items that fail, rca for both)
V2_CASES = {
    "deployment_regression": ([rollout()], [change()], None),
    "config_error": (
        [log(template="PAYMENT_TIMEOUT_MS exceeded")],
        [log(template="inventory lookup failed")],
        None,
    ),
    "memory_exhaustion": (
        [event(reason="OOMKilled")],
        [metric(signal="memory working set", z=0.4)],
        None,
    ),
    "cpu_saturation": (
        [metric(signal="cpu cores", z=8.0)],
        [metric(signal="cpu cores", z=1.0)],
        None,
    ),
    "dependency_unavailable": (
        [CALLER_REFUSED],
        [log(service="order", template="connection refused")],  # names no service
        None,
    ),
    "database_connectivity": (
        [log(service="order", template="database connection pool exhausted")],
        [log(service="order", template="charge declined")],
        None,
    ),
    "database_slow_query": (
        [SLOW_DB_TRACE],
        [trace(spans=(("payment", "charge", 200, {"self_ms": 900}),))],
        None,
    ),
    "pod_failure": (
        [event(reason="BackOff", message="Back-off restarting failed container")],
        [event(reason="Pulled")],
        None,
    ),
}


# payment has no database, so its connectivity cases are about order.
V2_SERVICE = {"database_connectivity": "order"}


def v2(category, items, rca=None, **overrides):
    overrides.setdefault("suspected_service", V2_SERVICE.get(category, "payment"))
    ids = tuple(i["id"] for i in items)
    result = answer(hyp(support=ids, fault_category=category, **overrides))
    return run(make_pack(*items), result, rca).hypotheses[0]


@pytest.mark.parametrize("category", sorted(V2_CASES))
def test_v2_pass_and_fail(category):
    good, bad, rca = V2_CASES[category]
    assert rule(v2(category, good, rca), "V2") is True
    failed = v2(category, bad, rca)
    assert rule(failed, "V2") is False
    assert failed.status == "unsupported"
    assert failed.confidence.breakdown.verified_share == 0.0
    assert {c.verification for c in failed.citations if c.relation == "supports"} == {
        "unverified"
    }


def test_v2_other_passing_signals():
    configmap = change()
    assert rule(v2("config_error", [configmap]), "V2") is True
    memory = metric(signal="memory working set", z=12.0)
    assert rule(v2("memory_exhaustion", [memory]), "V2") is True
    rolled = event(reason="ScalingReplicaSet")
    assert rule(v2("deployment_regression", [rolled]), "V2") is True
    zero = change(kind="scale", keys={"replicas": {"from": "2", "to": "0"}})
    assert rule(v2("dependency_unavailable", [zero]), "V2") is True
    refused = log(service="order", template="database connection refused")
    postgres = v2("database_connectivity", [refused], suspected_service="postgres")
    assert rule(postgres, "V2") is True


@pytest.mark.parametrize("service", ["gateway", "auth", "payment"])
def test_v2_database_connectivity_needs_a_service_with_a_database(service):
    refused = log(service=service, template="database connection pool exhausted")
    checked = v2("database_connectivity", [refused], suspected_service=service)
    assert rule(checked, "V2") is False
    assert checked.status == "unsupported"


@pytest.mark.parametrize("service", ["catalog", "order", "inventory"])
def test_v2_database_connectivity_passes_for_a_database_user(service):
    refused = log(service=service, template="database connection pool exhausted")
    checked = v2("database_connectivity", [refused], suspected_service=service)
    assert rule(checked, "V2") is True


@pytest.mark.parametrize(
    ("added_ms", "gaps", "passed"),
    [
        ({}, [gap()], True),
        ({"payment": 300.0}, [gap()], False),  # the service itself got slower
        ({}, [gap(added=1.0)], False),  # under the noise floor
        ({}, [gap(added=None)], False),
        ({}, [gap(callee="order")], False),  # another service's gap
    ],
)
def test_v2_network_latency(added_ms, gaps, passed):
    rca = make_rca(scores("payment", A=0.9), added_ms=added_ms, gaps=gaps)
    assert rule(v2("network_latency", [trace()], rca), "V2") is passed


@pytest.mark.parametrize(
    ("medians", "gaps", "passed"),
    [
        # A few stuck calls lift payment's mean self-time; its median is flat.
        ({}, [gap()], True),
        ({"payment": 40.0}, [gap()], False),  # most calls are slower inside payment
        # One stuck call lifts the mean gap only.
        ({}, [gap(added=200.0, median_added=0.0)], False),
        # The median rose although a stuck call before the incident hides it in the mean.
        ({}, [gap(added=-50.0, median_added=900.0)], True),
        # Today's floors: 5 ms, or 20% of the baseline median.
        ({}, [gap(median_added=4.9)], False),
        ({}, [gap(median_added=5.0)], True),
        ({}, [gap(baseline=100.0, median_added=19.0)], False),
        ({}, [gap(baseline=100.0, median_added=20.0)], True),
        # A median of fewer than 5 calls says nothing.
        ({}, [gap(before=5, during=5)], True),
        ({}, [gap(before=4)], False),
        ({}, [gap(during=4)], False),
    ],
)
def test_v2_network_latency_compares_medians(medians, gaps, passed):
    rca = make_rca(
        scores("payment", A=0.9),
        added_ms={"payment": 53.0},
        added_median_ms=medians,
        gaps=gaps,
    )
    assert rule(v2("network_latency", [trace()], rca), "V2") is passed


@pytest.mark.parametrize("category", ["no_clear_fault", "unknown"])
def test_v2_not_applicable(category):
    first = v2(category, [metric()])
    assert rule(first, "V2") is None
    # "unknown" names no cause, so there is nothing that evidence could verify.
    expected = "unsupported" if category == "unknown" else "evidence_verified"
    assert first.status == expected


def test_no_clear_fault_skips_v2_to_v5():
    first = v2("no_clear_fault", [metric()], make_rca(scores("payment")))
    assert [rule(first, r) for r in ("V2", "V3", "V4", "V5")] == [None] * 4


@pytest.mark.parametrize(
    ("category", "other"),
    [
        ("deployment_regression", rollout(service="catalog")),
        ("config_error", change(service="catalog")),
        ("memory_exhaustion", event(service="catalog", reason="OOMKilled")),
        ("cpu_saturation", metric(service="catalog", signal="cpu", z=9.0)),
        ("pod_failure", event(service="catalog")),
        (
            "database_connectivity",
            log(service="catalog", template="database unavailable"),
        ),
    ],
)
def test_v2_a_citation_for_another_service_does_not_count(category, other):
    assert rule(v2(category, [other]), "V2") is False


# ------------------------------------------------------------------ V3


def v3(cause_seconds):
    pack = make_pack(rollout(at=ts(10, cause_seconds)))
    rca = make_rca(at=onsets(order=ts(10), gateway=ts(11)))
    return run(pack, rca=rca).hypotheses[0]


def test_v3_exactly_60_s_later_passes():
    first = v3(60)
    assert rule(first, "V3") is True
    assert first.contradictions == ()


def test_v3_61_s_later_is_a_verified_contradiction():
    first = v3(61)
    assert rule(first, "V3") is False
    assert first.status == "unsupported"
    assert first.contradictions[0].rule == "V3"
    # An rca onset has no evidence item: the cause is cited, both times are said.
    assert first.contradictions[0].evidence_ids == ("E-C-001",)
    reason = first.contradictions[0].reason
    assert "cause onset 10:11:01Z, symptom onset 10:10:00Z" in reason
    added = {c.evidence_id for c in first.citations if c.source == "verifier"}
    assert added == {"E-C-001"}
    assert first.confidence.breakdown.contradiction_penalty == 0.3


def test_v3_falls_back_to_the_first_alert():
    first = run(make_pack(rollout(at=ts(10, 1)), alert_at=ts(9))).hypotheses[0]
    assert rule(first, "V3") is False


def test_v3_unknown_onset_is_not_applicable():
    # An old log template has no onset, so the cause onset is unknown.
    old = log(template="request timeout", first_seen=ts(30), new=False)
    assert rule(v2("config_error", [old]), "V3") is None
    no_alerts = make_pack(rollout())
    no_alerts.pack["incident"]["alerts"] = []
    assert rule(run(no_alerts).hypotheses[0], "V3") is None


@pytest.mark.parametrize("new", [True, False])
def test_v3_old_log_template_is_not_a_symptom_onset(new):
    # No pack item sets the symptom onset, an old log template or a new one.
    pack = make_pack(
        rollout(at=ts(7)),
        log(service="gateway", first_seen=ts(1), new=new),
        metric("E-M-002", "order", onset=ts(1)),
    )
    first = run(pack, rca=make_rca(at=onsets(order=ts(8)))).hypotheses[0]
    assert rule(first, "V3") is True


@pytest.mark.parametrize(
    "early",
    [
        event(reason="Unhealthy", at=ts(4)),
        metric(onset=ts(4)),
        log(first_seen=ts(4)),
    ],
    ids=["event", "metric", "log"],
)
def test_v3_an_event_first_seen_before_the_window_has_no_onset(early):
    # "Window" is the scoring window: the cause's own baseline items are ignored.
    start = T0 + timedelta(minutes=30)
    rca = make_rca(at=onsets(order=ts(40)))
    result = answer(hyp(support=(early["id"],), fault_category="unknown"))
    first = run(make_pack(early), result, rca, scoring_start=start).hypotheses[0]
    assert rule(first, "V3") is None
    # The same item counts when its minute is the scoring start's own.
    first = run(
        make_pack(early), result, rca, scoring_start=T0 + timedelta(minutes=4)
    ).hypotheses[0]
    assert rule(first, "V3") is True


@pytest.mark.parametrize(
    ("reason", "message"),
    [
        ("BackOff", "Back-off restarting failed container app"),
        ("CrashLoopBackOff", ""),
        ("OOMKilling", "Memory cgroup out of memory"),
        ("OOMKilled", ""),
        ("Killing", "Container app failed liveness probe, will be restarted"),
    ],
)
def test_v3_a_time_reported_after_the_failure_is_not_the_cause_s_start(reason, message):
    late = event(reason=reason, message=message, at=ts(20))  # symptoms from 10:10
    category = "memory_exhaustion" if "OOM" in reason else "pod_failure"
    first = v2(category, [late])
    assert rule(first, "V3") is None
    assert first.contradictions == ()
    # Another item of the service still gives the cause a start.
    both = v2(category, [late, log(first_seen=ts(20))])
    assert rule(both, "V3") is False


def test_v3_a_failed_probe_keeps_its_time():
    first = v2("pod_failure", [event(reason="Unhealthy", at=ts(20))])
    assert rule(first, "V3") is False


def test_v3_the_scoring_start_is_floored_to_the_minute():
    # rca's metric onsets are grid minutes, so 10:05:00 belongs to a 10:05:07 start.
    pack = make_pack(metric(onset=ts(5)))
    result = answer(hyp(support=("E-M-001",), fault_category="unknown"))
    first = run(
        pack,
        result,
        make_rca(at=onsets(order=ts(2))),
        scoring_start=T0 + timedelta(minutes=5, seconds=7),
    ).hypotheses[0]
    assert rule(first, "V3") is False  # counted: 3 min after the symptoms


def test_v3_a_change_before_the_scoring_start_still_counts():
    pack = make_pack(rollout(at=ts(4)))
    first = run(pack, scoring_start=T0 + timedelta(minutes=30)).hypotheses[0]
    assert rule(first, "V3") is True


def test_v3_a_baseline_event_is_not_the_symptom_onset():
    # The Dec 7 bug: one stray event 40 min before the symptoms made the cause "late".
    pack = make_pack(
        rollout(at=ts(43)),
        event(service="order", reason="Unhealthy", at=ts(4)),
        alert_at=ts(45),
    )
    pack.pack["incident"]["window"] = {"start": ts(0)}
    rca = make_rca(at=onsets(order=ts(44), gateway=ts(44)))
    first = run(pack, rca=rca, scoring_start=T0 + timedelta(minutes=30)).hypotheses[0]
    assert rule(first, "V3") is True
    assert first.contradictions == ()
    assert first.status == "evidence_verified"
    assert first.confidence.breakdown.contradiction_penalty == 0.0
    assert first.action.status == "proposed"


def test_v3_a_cause_2_min_after_the_symptoms_is_a_contradiction():
    pack = make_pack(rollout(at=ts(46)), alert_at=ts(48))
    first = run(pack, rca=make_rca(at=onsets(order=ts(44)))).hypotheses[0]
    assert rule(first, "V3") is False
    assert [c.rule for c in first.contradictions] == ["V3"]
    assert first.action is None


@pytest.mark.parametrize(("alert_minute", "passed"), [(10, True), (7, False)])
def test_v3_no_rca_onset_for_a_symptom_service_uses_the_first_alert(
    alert_minute, passed
):
    # payment is the suspected service, so its onset is not a symptom onset.
    rca = make_rca(at=onsets(payment=ts(1), order=None, catalog=ts(1)))
    pack = make_pack(rollout(at=ts(9)), alert_at=ts(alert_minute))
    assert rule(run(pack, rca=rca).hypotheses[0], "V3") is passed


def test_v3_an_rca_onset_before_the_scoring_start_is_used_as_it_is():
    # rca may refine a metric onset to an error burst up to 120 s earlier.
    pack = make_pack(rollout(at=ts(30)), alert_at=ts(45))
    first = run(
        pack,
        rca=make_rca(at=onsets(order=ts(28, 30))),
        scoring_start=T0 + timedelta(minutes=30),
    ).hypotheses[0]
    assert rule(first, "V3") is False


# ------------------------------------------------------------------ V4


@pytest.mark.parametrize(
    ("components", "added_ms", "passed"),
    [
        ({"A": 0.31}, {}, True),
        ({"A": 0.3}, {}, False),  # z must be above 3
        ({"O": 0.1}, {}, True),
        ({"K": 1.0}, {}, True),
        ({}, {"payment": 40.0}, True),
        ({}, {}, False),
    ],
)
def test_v4(components, added_ms, passed):
    rca = make_rca(scores("payment", **components), added_ms=added_ms)
    first = run(make_pack(rollout(), metric()), rca=rca).hypotheses[0]
    assert rule(first, "V4") is passed
    assert [c.rule for c in first.contradictions] == ([] if passed else ["V4"])
    assert first.status == ("evidence_verified" if passed else "unsupported")


def test_v4_network_latency_counts_the_client_server_gap():
    rca = make_rca(scores("payment"), gaps=[gap()])
    assert rule(v2("network_latency", [trace()], rca), "V4") is True
    # The gap is not an anomaly of the service for any other category.
    assert rule(v2("deployment_regression", [rollout()], rca), "V4") is False


@pytest.mark.parametrize(
    ("row", "passed"),
    [
        (gap(added=-50.0, median_added=900.0), True),
        (gap(added=200.0, median_added=0.0), False),
        (gap(during=4), False),
    ],
)
def test_v4_reads_the_gap_as_v2_does(row, passed):
    rca = make_rca(scores("payment"), gaps=[row])
    first = v2("network_latency", [trace()], rca)
    assert rule(first, "V4") is rule(first, "V2") is passed


def test_v4_self_time_sign_stays_on_the_mean():
    lifted = {"added_ms": {"payment": 40.0}, "added_median_ms": {}}
    only_median = {"added_ms": {}, "added_median_ms": {"payment": 40.0}}
    for rca_args, passed in ((lifted, True), (only_median, False)):
        rca = make_rca(scores("payment"), **rca_args)
        first = run(make_pack(rollout(), metric()), rca=rca).hypotheses[0]
        assert rule(first, "V4") is passed


def test_v4_unscored_service_is_not_applicable():
    rca = make_rca(scores("order", A=1.0))
    assert rule(run(make_pack(rollout()), rca=rca).hypotheses[0], "V4") is None


# ------------------------------------------------------------------ V5


def v5(**sides):
    return run(make_pack(rollout(), split(**sides))).hypotheses[0]


def test_v5_errors_only_on_new_pods_adds_support():
    first = v5()
    assert rule(first, "V5") is True
    added = [c for c in first.citations if c.source == "verifier"]
    assert [(c.evidence_id, c.relation, c.verification) for c in added] == [
        ("E-V-001", "supports", "verified")
    ]
    assert first.confidence.breakdown.verified_share == 1.0


def test_v5_equal_error_share_adds_contradiction():
    first = v5(old=(100, 0.2), new=(100, 0.2))
    assert rule(first, "V5") is False
    assert first.status == "unsupported"
    assert [(c.rule, c.evidence_ids) for c in first.contradictions] == [
        ("V5", ("E-V-001",))
    ]


@pytest.mark.parametrize(("new", "passed"), [(0.2, True), (0.19, False)])
def test_v5_needs_twice_the_old_share(new, passed):
    assert rule(v5(old=(100, 0.1), new=(100, new)), "V5") is passed


@pytest.mark.parametrize("sides", [{"old": (0, 0.0)}, {"old": (4, 0.0)}])
def test_v5_one_version_or_too_few_requests_is_not_applicable(sides):
    assert rule(v5(**sides), "V5") is None


def test_v5_a_later_rollback_is_not_the_new_version():
    pack = make_pack(
        rollout(at=ts(7)),
        rollout("E-C-002", at=ts(13), new="1.4.0", old="1.5.0"),
        split(),
    )
    assert rule(run(pack).hypotheses[0], "V5") is True


def test_v5_a_baseline_event_does_not_hide_the_new_version():
    # rca has no version split here, so only the rollout can say which one is new.
    pack = make_pack(
        rollout(at=ts(43)),
        event(service="order", reason="Unhealthy", at=ts(4)),
        split(),
        alert_at=ts(45),
    )
    pack.pack["incident"]["window"] = {"start": ts(0)}
    first = run(
        pack,
        rca=make_rca(at=onsets(order=ts(44))),
        scoring_start=T0 + timedelta(minutes=30),
    ).hypotheses[0]
    assert rule(first, "V5") is True
    assert ("E-V-001", "supports") in {
        (c.evidence_id, c.relation) for c in first.citations
    }


# ------------------------------------------------------------------ V6


def request(action_id="rollback_deployment", target="payment", **params):
    return vf.ActionRequest(action_id, target, "payment", params)


def test_v6_rollback_on_the_suspected_service_passes():
    assert vf.check_action(request()) is None
    first = run(make_pack(rollout())).hypotheses[0]
    assert rule(first, "V6") is True
    assert (first.action.status, first.action.reason) == ("proposed", None)


@pytest.mark.parametrize(
    ("req", "reason"),
    [
        (request(target="catalog"), "not the suspected service"),
        (request("delete_deployment"), "delete"),
        (request("delete_namespace"), "delete"),
        (request("scale_deployment", replicas=0), "scaling to 0"),
        (request("exec_shell"), "not in the action catalog"),
        (request("restart_deployment"), "not supported in MVP"),
    ],
)
def test_v6_blocked(req, reason):
    assert reason in vf.check_action(req)


def test_v6_a_catalog_cannot_allow_delete_or_scale_to_0():
    catalog = {
        name: vf.CatalogEntry(name, True)
        for name in ("delete_deployment", "scale_deployment")
    }
    assert vf.check_action(request("delete_deployment"), catalog=catalog)
    assert vf.check_action(request("scale_deployment", replicas=0), catalog=catalog)
    assert not vf.check_action(request("scale_deployment", replicas=3), catalog=catalog)


def test_v6_wrong_target_is_recorded_as_blocked():
    result = answer(proposed_action=action(target="catalog"))
    verified = run(make_pack(rollout()), result)
    first = verified.hypotheses[0]
    assert first.status == "evidence_verified"  # V6 never changes the status
    assert (first.action.status, first.action.target) == ("blocked", "catalog")
    assert first.action.action_id == "rollback_deployment"  # kept for the record
    assert verified.result.proposed_action.action_id == "none"  # dropped


def test_v6_delete_from_an_unvalidated_proposal_is_blocked():
    bad = ProposedAction.model_construct(**action("delete_deployment"))
    assert "delete" in vf.check_action(request(bad.action_id, bad.target))


@pytest.mark.parametrize("category", ["unknown", "deployment_regression"])
def test_an_unknown_or_unsupported_answer_is_low_and_carries_no_action(category):
    # Everything else speaks for a high score: top candidate, coverage, model label.
    item = rollout() if category == "unknown" else change()
    result = answer(hyp(support=(item["id"],), fault_category=category))
    verified = run(make_pack(item), result)
    first = verified.hypotheses[0]
    assert first.status == "unsupported" and first.status_reason
    assert first.confidence.level == "low" and first.confidence.score < 0.45
    assert first.action is None
    assert rule(first, "V6") is False  # the rule still says that one was proposed
    assert verified.result.proposed_action.action_id == "none"


def test_no_clear_fault_carries_no_action():
    result = answer(hyp(support=("E-M-001",), fault_category="no_clear_fault"))
    verified = run(make_pack(metric()), result)
    first = verified.hypotheses[0]
    assert first.status == "evidence_verified"  # only the action goes
    assert first.action is None
    assert rule(first, "V6") is False  # the rule still says that one was proposed
    assert verified.result.proposed_action.action_id == "none"


def test_a_contradicted_answer_is_at_most_low():
    # V3 fails, V2 passes: the weights alone would give 0.685, "medium".
    first = v3(61)
    assert first.status == "unsupported"
    assert first.confidence.level == "low" and first.confidence.score < 0.45


def test_the_cap_never_raises_a_score():
    low = run(make_pack(change()), rca=make_rca(scores("order"))).hypotheses[0]
    assert low.confidence.score < 0.3


def test_v6_policy_hook_can_block():
    seen = []

    def policy(req):
        seen.append(req)
        return "change freeze"

    first = run(make_pack(rollout()), policy=policy).hypotheses[0]
    assert (first.action.status, first.action.reason) == ("blocked", "change freeze")
    assert seen[0].suspected_service == "payment"


def test_v6_none_and_lower_ranks():
    result = answer(hyp(), hyp(rank=2), proposed_action=action("none"))
    for checked in run(make_pack(rollout()), result).hypotheses:
        assert rule(checked, "V6") is None
        assert checked.action is None


# ------------------------------------------------------------------ status, order


def test_zero_support_is_unsupported():
    for support in ((), ("E-M-999",)):
        result = answer(hyp(support=support, fault_category="unknown"))
        first = run(make_pack(metric()), result).hypotheses[0]
        assert first.status == "unsupported"
        assert "no valid supporting evidence" in first.status_reason


def test_all_rules_pass_is_evidence_verified():
    pack = make_pack(rollout(), split(), metric("E-M-002", "order", onset=ts(8)))
    first = run(pack).hypotheses[0]
    assert (first.status, first.status_reason) == ("evidence_verified", None)
    assert [rule(first, f"V{n}") for n in range(1, 7)] == [True] * 6


def test_model_contradictions_count_only_within_the_symptom_chain():
    pack = make_pack(
        rollout(),
        metric("E-M-001", "payment"),
        metric("E-M-002", "order"),
        metric("E-M-003", "catalog"),
    )

    def one(eid):
        return run(pack, answer(hyp(against=(eid,)))).hypotheses[0]

    for eid in ("E-M-001", "E-M-002"):
        first = one(eid)
        assert [c.rule for c in first.contradictions] == ["model"]
        assert first.citations[-1].verification == "contradicted"
        assert first.status == "evidence_verified"  # lowers the score only
        assert first.confidence.breakdown.contradiction_penalty == 0.3
    unrelated = one("E-M-003")
    assert unrelated.contradictions == ()
    assert unrelated.citations[-1].verification == "unverified"
    assert unrelated.confidence.breakdown.contradiction_penalty == 0.0


def test_hypotheses_keep_the_model_order_and_ranks_are_renumbered():
    result = answer(
        hyp(rank=5, suspected_service="catalog", support=()),
        hyp(rank=2),
    )
    verified = run(make_pack(rollout()), result)
    assert [(h.rank, h.suspected_service) for h in verified.hypotheses] == [
        (1, "payment"),
        (2, "catalog"),
    ]
    assert [h.rank for h in verified.result.hypotheses] == [1, 2]


# ------------------------------------------------------------------ S7 end to end


def s7_pack():
    raw = json.loads((FIXTURES / "s7_pack_input.json").read_text(encoding="utf-8"))
    return build_pack(PackInputs.model_validate(raw))


def s7_rca() -> RcaResult:
    """The candidate rows of fixtures/s7_pack_input.json as an RcaResult."""
    raw = json.loads((FIXTURES / "s7_pack_input.json").read_text(encoding="utf-8"))
    return make_rca(
        *(
            scores(c["service"], score=c["score"], **c["components"])
            for c in raw["candidates"]
        )
    )


def s7_answer(extra_support=()) -> InvestigationResult:
    """Hand-written good answer. E-C-001 is payment's rollout, E-C-002 catalog's."""
    return answer(
        hyp(
            support=("E-C-001", "E-M-001", "E-L-001", "E-T-001", "E-V-001")
            + tuple(extra_support),
            related_change_ids=["E-C-001"],
            mechanism="payment 1.5.0 fails USD charges; order and gateway follow.",
        ),
        hyp(
            support=("E-C-002",),
            against=("E-M-005",),
            rank=2,
            suspected_service="catalog",
            confidence="low",
            related_change_ids=["E-C-002"],
        ),
        considered_changes=[
            {"evidence_id": "E-C-001", "verdict": "likely_causal", "reason": "r"},
            {"evidence_id": "E-C-002", "verdict": "coincidental", "reason": "r"},
        ],
    )


def s7_verify(result, pack, rca) -> vf.VerifiedResult:
    start = datetime.fromisoformat(pack.pack["incident"]["window"]["start"])
    return vf.verify(result, pack, rca, scoring_start=start)


def test_s7_good_answer_verifies_with_high_confidence():
    verified = s7_verify(s7_answer(), s7_pack(), s7_rca())
    payment, catalog = verified.hypotheses
    assert (payment.suspected_service, payment.status) == (
        "payment",
        "evidence_verified",
    )
    assert payment.contradictions == ()
    assert [rule(payment, f"V{n}") for n in range(1, 7)] == [True] * 6
    assert (payment.confidence.score, payment.confidence.level) == (0.985, "high")
    assert payment.action.status == "proposed"
    assert catalog.status == "unsupported"  # catalog shows no anomaly
    assert rule(catalog, "V4") is False
    assert catalog.confidence.level == "low"
    assert verified.hallucinated_dropped == 0
    assert verified.not_assessed == ()


def test_s7_one_invented_id():
    verified = s7_verify(s7_answer(("E-L-042",)), s7_pack(), s7_rca())
    payment = verified.hypotheses[0]
    assert verified.hallucinated_dropped == 1
    assert payment.dropped_ids == ("E-L-042",)
    assert "E-L-042" not in {c.evidence_id for c in payment.citations}
    assert "E-L-042" not in verified.result.model_dump_json()
    assert payment.status == "evidence_verified"
    assert payment.confidence.breakdown.verified_share == 0.833


def test_s7_deterministic():
    pack, rca = s7_pack(), s7_rca()
    first = s7_verify(s7_answer(("E-L-042",)), pack, rca)
    second = s7_verify(s7_answer(("E-L-042",)), s7_pack(), s7_rca())
    assert first == second
    assert repr(first) == repr(second)
    assert pack.pack == s7_pack().pack  # inputs are not modified


# ------------------------------------------------------------------ S8 end to end


def order_rollout_pack(*, env_new: str | None, new_image: str):
    """A rollout of order as the watcher records it, built into a real pack."""
    old_image = "shoplite:order-2.0.1"
    before = {"POD_NAME": None}
    after = before if env_new is None else {**before, "PAYMENT_TIMEOUT_MS": env_new}
    side = {"replicas": 1, "restarted_at": None, "annotations": {}}
    change = Change(
        id="x",
        service="order",
        kind="rollout",
        at=T0 + timedelta(minutes=7),
        object_kind="Deployment",
        object_name="order",
        old={
            **side,
            "images": {"order": old_image},
            "env": {"order": before},
            "template_hash": "a",
        },
        new={
            **side,
            "images": {"order": new_image},
            "env": {"order": after},
            "template_hash": "b",
        },
    )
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
            changes=[to_pack_change(change)],
        )
    )


def order_config_error(pack) -> vf.VerifiedHypothesis:
    result = answer(
        hyp(
            suspected_service="order",
            fault_category="config_error",
            related_change_ids=["E-C-001"],
        ),
        symptom_services=["gateway"],
        proposed_action=action(target="order"),
    )
    rca = make_rca(scores("order", A=0.9, O=1.0))
    return run(pack, result, rca).hypotheses[0]


def test_s8_env_rollout_backs_config_error_and_allows_rollback() -> None:
    pack = order_rollout_pack(env_new="40", new_image="shoplite:order-2.0.1")
    (change,) = pack.pack["evidence"]
    assert "env PAYMENT_TIMEOUT_MS (not set) -> 40" in change["summary"]

    checked = order_config_error(pack)
    assert (checked.status, checked.status_reason) == ("evidence_verified", None)
    assert {r.rule: r.passed for r in checked.rules} == {
        "V1": True,
        "V2": True,
        "V3": True,
        "V4": True,
        "V5": None,  # deployment regressions only
        "V6": True,
    }
    assert checked.contradictions == ()
    assert (checked.action.action_id, checked.action.target) == (
        "rollback_deployment",
        "order",
    )
    assert checked.action.status == "proposed"


def test_image_only_rollout_does_not_back_config_error() -> None:
    pack = order_rollout_pack(env_new=None, new_image="shoplite:order-2.1.0")
    checked = order_config_error(pack)
    assert rule(checked, "V2") is False
    assert checked.status == "unsupported"
    assert checked.action is None  # an unsupported hypothesis carries no action


# ------------------------------------------------------------------ V3 by alert kind
# The rollout is at 10:07 and the symptom services are order and gateway.


def kind_onsets(first, errors=None, latency=None, service="order"):
    """One rca.onsets row. `first` is the earliest onset of any signal."""
    signals = []
    if latency is not None:
        signals.append(
            OnsetResult(
                service=service,
                signal="latency_p95",
                status="ok",
                onset_ts=datetime.fromisoformat(latency),
            )
        )
    return (
        ServiceOnset(
            service=service,
            onset_ts=datetime.fromisoformat(first),
            onset_source="metric",
            metric_onset_ts=datetime.fromisoformat(first),
            error_onset_ts=None if errors is None else datetime.fromisoformat(errors),
            strength_a=1.0,
            missing_data=False,
            signals=tuple(signals),
        ),
    )


def alerted(alerts, at, new=(100, 0.2), **result):
    """The verified rollout hypothesis of an incident with these alert names."""
    pack = make_pack(rollout(at=ts(7)), split(new=new))
    pack.pack["incident"]["alerts"] = [
        {"name": name, "first_fired_at": ts(9)} for name in alerts
    ]
    cause = hyp(support=("E-C-001",), **result)
    # As in a live run, rca names 1.5.0 as new: it is absent from the baseline. V5
    # needs that when the earliest onset is before the rollout.
    absent_from_baseline = VersionSplit(
        service="payment",
        versions=(),
        new_version="1.5.0",
        new_version_source="baseline",
        old_pooled=None,
        verdict="worse",
        reason="test",
    )
    rca = make_rca(at=at).model_copy(update={"version_splits": (absent_from_baseline,)})
    return run(pack, answer(cause), rca).hypotheses[0]


ERRORS = ("HighErrorRate",)
LATENCY = ("LatencyP95High",)
LATENCY_STEP = kind_onsets(first=ts(1), latency=ts(1), errors=ts(8))


def test_v3_latency_before_the_release_does_not_date_error_symptoms():
    first = alerted(ERRORS, LATENCY_STEP)
    assert rule(first, "V5") is True
    assert rule(first, "V3") is True
    assert first.status == "evidence_verified"
    assert first.action.status == "proposed"


def test_v3_errors_that_start_before_the_release_still_contradict():
    at = kind_onsets(first=ts(1), latency=ts(1), errors=ts(2))
    first = alerted(ERRORS, at)
    assert rule(first, "V5") is True
    assert rule(first, "V3") is False
    assert "symptom onset 10:02:00Z (error onsets)" in first.status_reason


def test_v3_latency_alerts_still_count_latency_before_the_release():
    first = alerted(LATENCY, LATENCY_STEP)
    assert rule(first, "V3") is False
    assert "symptom onset 10:01:00Z (latency onsets)" in first.status_reason


def test_v3_a_release_that_slows_first_and_errors_later_passes():
    at = kind_onsets(first=ts(8), latency=ts(8), errors=ts(12))
    for alerts in (ERRORS, LATENCY, ERRORS + LATENCY):
        assert rule(alerted(alerts, at), "V3") is True


def test_v3_both_alert_kinds_use_the_earlier_onset():
    assert rule(alerted(ERRORS + LATENCY, LATENCY_STEP), "V3") is False


@pytest.mark.parametrize("platform", ["ProbeFailing", "OOMKilled", "CrashLoopBackOff"])
def test_v3_platform_alerts_do_not_change_the_kind(platform):
    assert rule(alerted((platform, *ERRORS), LATENCY_STEP), "V3") is True
    assert rule(alerted((platform,), LATENCY_STEP), "V3") is False


@pytest.mark.parametrize(
    ("alerts", "at"),
    [
        ((*ERRORS, "checkout is slow"), LATENCY_STEP),  # unknown alert
        (ERRORS, kind_onsets(first=ts(1), latency=ts(1))),  # no error onset
        (LATENCY, kind_onsets(first=ts(1), errors=ts(8))),  # no latency onset
        (ERRORS + LATENCY, kind_onsets(first=ts(1), errors=ts(8))),
    ],
)
def test_v3_keeps_the_earliest_onset_when_the_kind_cannot_be_used(alerts, at):
    assert rule(alerted(alerts, at), "V3") is False


@pytest.mark.parametrize(
    ("new", "category", "v5"),
    [
        ((100, 0.0), "deployment_regression", False),  # V5 fails
        ((0, 0.0), "deployment_regression", None),  # V5 not judged
        ((100, 0.2), "config_error", None),
        ((100, 0.2), "pod_failure", None),
    ],
)
def test_v3_only_a_release_that_passes_v5_gets_the_alert_kind_s_onset(
    new, category, v5
):
    first = alerted(ERRORS, LATENCY_STEP, new=new, fault_category=category)
    assert rule(first, "V5") is v5
    assert rule(first, "V3") is False
    assert "symptom onset 10:01:00Z" in first.status_reason
