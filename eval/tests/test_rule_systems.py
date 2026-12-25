"""A0 and B2: the rules, on hand-made scorer output, and how the harness runs them."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
import run_eval as harness
from answer import answer_path, current_answers, load_answer
from app.ai.gemini_client import RealTransport
from app.rca.types import (
    ConsideredChange,
    EdgeGap,
    PlatformSignature,
    SelfTimeShares,
    SignalInput,
)
from app.telemetry.models import Point, Series
from helpers import T0, Clock, Transport, copies_of_the_dev_bundle, settings
from systems.a0_rules import A0, category_of
from systems.b1_rawlog import B1
from systems.b2_loudest import B2, loudest
from systems.rt import RT

RUNS = ("r-20990101-001", "r-20990101-002")

# ------------------------------------------------------------------ A0's rules


def signature(kind, hint, service="order"):
    return PlatformSignature(
        service=service, kind=kind, at=T0, object="Pod/x", origin="event", hint=hint
    )


OOM = signature("oom_killed", "memory_exhaustion")
LOOP = signature("crash_loop_back_off", "pod_failure")
PROBE = signature("probe_failed", "pod_failure")
PULL = signature("image_pull", "deployment_regression")


def gap(callee="order", during=900.0, samples=5, median=None):
    return EdgeGap(
        callee=callee,
        baseline_mean_ms=2.0,
        incident_mean_ms=during,
        network_gap_ms_added=during - 2.0,
        baseline_median_ms=2.0,
        incident_median_ms=during if median is None else median,
        n_baseline=samples,
        n_incident=samples,
    )


def change(kind="rollout", minutes=3.0, service="order", precedes=True):
    return ConsideredChange(
        service=service,
        kind=kind,
        at=T0 - timedelta(minutes=minutes),
        delta_t_min=minutes,
        proximity=0.5,
        service_has_onset=True,
        precedes_onset=precedes,
        after_onset=not precedes,
        initial_deploy=False,
        initial_deploy_unknown=False,
        counted=precedes,
    )


def rca(signatures=(), gaps=(), changes=(), added=0.0, added_median=None):
    return SimpleNamespace(
        platform_signatures=signatures,
        edge_gaps=gaps,
        considered_changes=changes,
        self_time=SelfTimeShares(
            shares={},
            added_ms={"order": added},
            added_median_ms={"order": added if added_median is None else added_median},
            total_added_ms=added,
            new_operations_count=0,
            baseline_traces_missing=False,
        ),
    )


@pytest.mark.parametrize(
    ("found", "category", "rule"),
    [
        (rca([LOOP, OOM], [gap()], [change()]), "memory_exhaustion", "1"),
        (rca([PULL, LOOP]), "deployment_regression", "1"),
        (rca([LOOP], [gap()], [change()]), "pod_failure", "1"),
        (rca([PROBE], [gap()], [change()]), "network_latency", "2"),
        (rca(gaps=[gap()], changes=[change()], added=50), "deployment_regression", "3"),
        (rca(gaps=[gap(samples=4)]), "unknown", "5"),
        # Medians, as in the verifier: stuck calls move the means only.
        (rca(gaps=[gap()], added=50, added_median=0), "network_latency", "2"),
        (rca(gaps=[gap(median=2.0)]), "unknown", "5"),
        (rca(gaps=[gap("payment")]), "unknown", "5"),
        (rca([PROBE], changes=[change("configmap")]), "config_error", "3"),
        # The later one of two.
        (
            rca(changes=[change("configmap", 2), change(minutes=9)]),
            "config_error",
            "3",
        ),
        (rca(changes=[change("scale")]), "unknown", "5"),
        (rca(changes=[change(minutes=15.1)]), "unknown", "5"),
        (rca(changes=[change(precedes=False)]), "unknown", "5"),
        (rca(changes=[change(service="catalog")]), "unknown", "5"),
        (rca([PROBE]), "pod_failure", "4"),
        (rca([signature("oom_killed", "memory_exhaustion", "auth")]), "unknown", "5"),
        (rca(), "unknown", "5"),
    ],
)
def test_the_first_rule_that_applies_names_the_category(found, category, rule):
    assert category_of("order", found)[0] == category
    assert category_of("order", found)[1].startswith(f"{rule}:")


# ------------------------------------------------------------------ B2's rule


def signal(service, name, jump_to, *, from_minute=2, normal=0.0):
    """30 quiet minutes, then `jump_to` from `from_minute` on."""
    points = [
        Point(
            at=T0 + timedelta(minutes=m),
            value=jump_to if m >= from_minute else normal,
        )
        for m in range(-30, 8)
    ]
    return SignalInput(
        service=service, signal=name, series=Series(labels={}, points=points)
    )


def test_the_largest_increase_wins():
    signals = [
        signal("gateway", "error_ratio_5xx", 0.2),
        signal("payment", "error_ratio_5xx", 0.5),
        signal("order", "latency_p95", 0.4, normal=0.1),
    ]
    assert loudest(signals, T0) == "payment"


def test_a_tie_goes_to_the_earliest_onset_then_the_name():
    early = signal("payment", "error_ratio_5xx", 0.5, from_minute=1)
    late = signal("gateway", "error_ratio_5xx", 0.5, from_minute=3)
    assert loudest([late, early], T0) == "payment"
    same = signal("order", "error_ratio_5xx", 0.5, from_minute=1)
    assert loudest([early, same], T0) == "order"


def test_a_drop_and_the_request_rate_are_not_loud():
    signals = [
        signal("order", "latency_p95", 0.1, normal=2.0),
        signal("gateway", "request_rate", 500.0),
    ]
    assert loudest(signals, T0) is None


# ------------------------------------------------------------------ the harness


@pytest.fixture
def evaluate(tmp_path):
    bundles = copies_of_the_dev_bundle(tmp_path / "bundles", *RUNS)

    def go(systems, transport=None, runs=RUNS, **kwargs):
        clock, logged = Clock(), []
        manifest = harness.run_eval(
            systems=systems,
            run_ids=list(runs),
            settings=settings(tmp_path),
            out=tmp_path / "out",
            bundle_dir=bundles,
            transport=transport,
            clock=clock,
            sleep=clock.sleep,
            git=("abc1234", False),
            log=logged.append,
            **kwargs,
        )
        return manifest, current_answers(tmp_path / "out"), clock

    return go


def counts(answers):
    out = {}
    for a in answers:
        out[a.system] = out.get(a.system, 0) + 1
    return out


def test_k_repeats_only_the_systems_that_use_gemini(evaluate):
    transport = Transport()
    manifest, answers, _ = evaluate(
        [RT(), B1(), A0(), B2()], transport, runs=RUNS[:1], k=2
    )
    assert counts(answers) == {"RT": 2, "B1": 2, "A0": 1, "B2": 1}
    assert len(transport.requests) == 4
    assert manifest["repetitions"] == {"RT": 2, "B1": 2, "A0": 1, "B2": 1}
    assert set(manifest["prompts"]) == {"RT", "B1"}
    assert manifest["rules"] == {"A0": "a0_rules_v3", "B2": "b2_loudest_v1"}


def test_rules_need_no_key_no_waiting_and_no_model(evaluate, monkeypatch):
    def never(*_a, **_k):
        raise AssertionError("no transport, no key")

    monkeypatch.setattr(harness, "RealTransport", never)
    assert RealTransport is not never
    _, answers, clock = evaluate([A0(), B2()], k=3)
    assert counts(answers) == {"A0": 2, "B2": 2}
    assert clock.slept == []
    for a in answers:
        assert (a.status, a.model, a.calls, a.tokens.input) == ("answered", None, [], 0)
        assert a.rule and len(a.hypotheses) == 1
        assert a.hypotheses[0].status == "not_verified"
    assert {a.hypotheses[0].category for a in answers if a.system == "B2"} == {
        "unknown"
    }


def test_a_quota_stop_does_not_stop_the_rules(evaluate, tmp_path):
    systems = [RT(), A0(), B2()]
    manifest, answers, _ = evaluate(systems, Transport(429, 429, 429))
    assert manifest["stopped"]
    status = {(a.run_id, a.system): a.status for a in answers}
    assert [status[(r, "RT")] for r in RUNS] == ["not_run_quota"] * 2
    assert {status[(r, s)] for r in RUNS for s in ("A0", "B2")} == {"answered"}

    # Resume asks RT again and nothing else.
    before = {s: answer_path(tmp_path / "out", RUNS[0], s, 1) for s in ("A0", "B2")}
    stamps = {s: p.stat().st_mtime_ns for s, p in before.items()}
    transport = Transport()
    evaluate(systems, transport, resume=True)
    assert len(transport.requests) == 2
    assert {s: p.stat().st_mtime_ns for s, p in before.items()} == stamps


def test_resume_adds_a_system_and_more_repetitions(evaluate, tmp_path):
    evaluate([RT()], Transport(), runs=RUNS[:1])
    manifest, answers, _ = evaluate(
        [RT(), A0()], Transport(), runs=RUNS[:1], k=2, resume=True
    )
    assert counts(answers) == {"RT": 2, "A0": 1}
    assert manifest["k"] == 2
    assert manifest["repetitions"] == {"RT": 2, "A0": 1}
    path = answer_path(tmp_path / "out", RUNS[0], "A0", 1)
    assert load_answer(path).rule


def test_resume_is_refused_when_the_rules_changed(evaluate, monkeypatch):
    evaluate([A0()], runs=RUNS[:1])
    monkeypatch.setattr(A0, "rules_version", "a0_rules_other")
    with pytest.raises(harness.EvalError, match="A0 rules"):
        evaluate([A0()], runs=RUNS[:1], resume=True)


def test_the_dry_run_counts_calls_per_system(tmp_path):
    bundles = copies_of_the_dev_bundle(tmp_path / "bundles", *RUNS)
    logged = []
    plan = harness.dry_run(
        systems=[RT(), B1(), A0(), B2()],
        run_ids=list(RUNS),
        k=2,
        bundle_dir=bundles,
        log=logged.append,
    )
    assert (plan["calls"], plan["worst_calls"]) == (8, 24)
    text = "\n".join(logged)
    assert "answers per run: RT 2, B1 2, A0 1, B2 1" in text
    assert "Gemini calls: RT 4, B1 4, A0 0, B2 0" in text
    # Four B1 calls, at least 65 s apart.
    assert plan["seconds"] >= 3 * harness.B1_GAP_S


def test_v2_is_ten_sealed_runs_and_nothing_opens_them():
    runs = harness.load_runs()
    v2 = harness.select_runs("v2", runs)
    assert len(v2) == len(set(v2)) == 10
    assert not set(v2) & {*runs["core"], *runs["dev_tuning"]}
    assert (v2[0], v2[-1]) == ("r-20261223-002", "r-20261225-001")
