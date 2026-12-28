"""Challenge rules: pure, on hand-made evidence items. No database."""

from __future__ import annotations

import itertools
import json
import re
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from app.challenge import evidence as evidence_module
from app.challenge import mock_export, rules
from app.challenge.schemas import ChallengeOut, SuspectOut
from app.challenge.service import compare, judge
from app.core import domain

FULL = {
    s: dict.fromkeys(("metrics", "logs", "traces", "events"), "available")
    for s in domain.SERVICES
}
MISSING = {
    s: dict.fromkeys(("metrics", "logs", "traces", "events"), "missing")
    for s in domain.SERVICES
}
SUSPECTS = list(itertools.product(domain.SERVICES, domain.FAULT_CATEGORIES))
CAUSES = [c for c in domain.FAULT_CATEGORIES if c != "unknown"]

_n = itertools.count(1)


def item(kind, service, text, data=None, at=None):
    letter = {"metric": "M", "log_cluster": "L", "trace": "T", "change": "C"}
    letter |= {"k8s_event": "K", "version_split": "V"}
    summary = {"text": text, "data": data or {}}
    if at:
        summary["at"] = f"2026-12-01T10:{at}Z"
    eid = f"E-{letter[kind]}-{next(_n):03d}"
    end = "2026-12-01T10:30:00Z"
    return {
        "id": eid,
        "type": kind,
        "service": service,
        "summary": summary,
        "ts_end": end,
    }


def metric(service, signal, z=0.0, onset=None, **window):
    names = {"errors": "5xx ratio (1m rate)", "latency": "p95 latency (ms)"}
    data = {"z": z, "baseline": {"mean": 10.0}, "window": {"mean": 10.0}, **window}
    if onset:
        data["onset"] = f"2026-12-01T10:{onset}Z"
    name = names.get(signal, "request rate (req/s)")
    return item("metric", service, f"{service} {name}", data)


def calls(service, lost=(2.0, 2.0), own=(10.0, 10.0), samples=20):
    text = (
        f"x calls {service}: median time lost between caller and service per call "
        f"{lost[0]:.1f} ms before, {lost[1]:.1f} ms during the incident; {service}'s "
        f"own work {own[0]:.1f} ms before, {own[1]:.1f} ms during"
    )
    data = {
        "baseline": {"median": lost[0], "samples": samples},
        "window": {"median": lost[1], "samples": samples},
    }
    return item("metric", service, text, data)


def log(service, template, count=50, new=True, first="20:10"):
    data = {"count_window": count, "is_new": new, "count_prior_window": 0}
    data["first_seen"] = f"2026-12-01T10:{first}Z"
    return item("log_cluster", service, f"New template '{template}'", data)


def request(kind, *spans):
    """spans: (service, operation, status, self_ms, lost_ms)"""
    rows = [
        [s, op, status, {"self_ms": own, "lost_from_caller_ms": lost}]
        for s, op, status, own, lost in spans
    ]
    return item("trace", spans[0][0], "x", {"kind": kind, "spans": rows})


def rollout(service, at="19:30", old="app:1", new="app:2"):
    data = {"kind": "rollout", "from": old, "to": new}
    return item("change", service, "x", data, at=at)


def setting(service, at="19:30", key="X_TIMEOUT_MS"):
    return item("change", service, "x", {"kind": "configmap", "keys": {key: {}}}, at=at)


def env_rollout(service, at="19:30", key="env.X_TIMEOUT_MS", new="app:1"):
    data = {"kind": "rollout", "from": "app:1", "to": new, "keys": {key: {}}}
    return item("change", service, "x", data, at=at)


def versions(service, old=(100, 0.0), new=(100, 0.0)):
    data = {
        "1": {"requests": old[0], "ratio_5xx": old[1]},
        "2": {"requests": new[0], "ratio_5xx": new[1]},
    }
    return item("version_split", service, "x", data)


def event(service, reason, at="21:00", last=None, message="", **data):
    data |= {"last_message": message}
    if last:
        data["last_at"] = f"2026-12-01T10:{last}Z"
    return item("k8s_event", service, f"{reason} on Pod/x, once", data, at=at)


def pod_status(service, reason, stopped, code):
    message = (
        f"Container x is waiting: {reason}; last stopped: {stopped}, exit code {code}"
    )
    data = {"source": "pod_status", "exit_code": code, "restart_count": 3}
    data |= {"last_message": message}
    return item("k8s_event", service, f"{reason} on Pod/x (pod status)", data)


def signs(service, category, items, coverage=FULL, gaps=()):
    return {s.key: s for s in judge(service, category, items, coverage, gaps).signs}


def state(key, service, category, items, coverage=FULL, gaps=()):
    return signs(service, category, items, coverage, gaps)[key].state


# ------------------------------------------------------------------ invariants


@pytest.mark.parametrize("coverage", [None, {}, FULL, MISSING, {"order": None}])
@pytest.mark.parametrize(("service", "category"), SUSPECTS)
def test_no_evidence_is_never_a_finding(service, category, coverage):
    judged = judge(service, category, [], coverage, [])
    assert {s.state for s in judged.signs} <= {"not_seen", "no_data"}
    if coverage in (None, {}):
        assert {s.state for s in judged.signs} <= {"no_data"}


def everything():
    return [
        rollout("payment"),
        versions("payment", new=(100, 0.5)),
        setting("order", key="DB_POOL_SIZE"),
        metric("payment", "errors", 20, "20:00"),
        metric("order", "latency", 20, "20:00"),
        metric("order", "traffic", -5, "20:00", points=[["10:20", 0], ["10:21", 0]]),
        *(calls(s, lost=(2, 90)) for s in ("payment", "order", "auth")),
        log("order", "connection refused calling payment"),
        log("order", "database connection refused"),
        log("order", "slow query"),
        request(
            "error", ("order", "POST /x", 500, 5, None), ("payment", "y", 500, 5, 1)
        ),
        request(
            "slow",
            ("order", "POST /x", 200, 5, None),
            ("order", "SELECT x", "ok", 9, None),
        ),
        event("payment", "Unhealthy", at="30:00", message="Readiness probe failed"),
        pod_status("order", "CrashLoopBackOff", "Error", 1),
        pod_status("inventory", "OOMKilled", "OOMKilled", 137),
    ]


@pytest.mark.parametrize(("service", "category"), SUSPECTS)
def test_ids_follow_the_state_and_exist(service, category):
    items = everything()
    known = {i["id"] for i in items}
    judged = judge(service, category, items, FULL, [])
    for sign in judged.signs:
        assert set(sign.evidence_ids) <= known
        if sign.state in ("found", "speaks_against"):
            assert sign.evidence_ids
        if sign.state == "no_data":
            assert not sign.evidence_ids
    states = [s.state for s in judged.signs]
    assert judged.found == states.count("found")
    assert judged.speaks_against == states.count("speaks_against")
    assert judged.not_seen == states.count("not_seen")
    assert judged.no_data == states.count("no_data")


@pytest.mark.parametrize("junk", [None, 7, "x", [], {}, [["order"]], {"a": None}])
def test_unreadable_items_never_crash_or_count(junk):
    kinds = ("metric", "log_cluster", "trace", "k8s_event", "change", "version_split")
    items = [
        {"id": f"E-X-{i:03d}", "type": k, "service": "order", "summary": summary}
        for i, (k, summary) in enumerate(
            (k, s)
            for k in kinds
            for s in (junk, {"text": junk, "data": junk}, {"data": {"spans": junk}})
        )
    ]
    for service, category in SUSPECTS:
        for sign in judge(service, category, [*items, junk], None, junk).signs:
            assert sign.state not in ("found", "speaks_against")


def test_every_cause_has_four_signs_and_unknown_none():
    assert set(rules.SIGNS) == set(domain.FAULT_CATEGORIES)
    assert {c: len(rules.SIGNS[c]) for c in CAUSES} == dict.fromkeys(CAUSES, 4)
    assert rules.SIGNS["unknown"] == ()
    for found in rules.SIGNS.values():
        assert len({s.key for s in found}) == len(found)


def test_no_rule_names_a_service_and_no_text_overclaims():
    for module in (rules, evidence_module):
        source = Path(module.__file__).read_text(encoding="utf-8")
        for service in domain.SERVICES:
            assert not re.search(rf"[\"']{service}[\"']", source)
    texts = [
        text
        for service, category in SUSPECTS
        for items in ([], everything())
        for s in judge(service, category, items, FULL, []).signs
        for text in (s.text, s.why, s.detail)
    ]
    banned = re.compile(
        r"prove|proof|%|percent|chaos|scenario|inject|canary", re.IGNORECASE
    )
    assert not [t for t in texts if banned.search(t)]


# ------------------------------------------------------------------ missing data


def test_never_collected_usage_is_no_data():
    assert state("cpu_rose", "order", "cpu_saturation", []) == "no_data"
    assert state("memory_grew", "order", "memory_exhaustion", []) == "no_data"


def test_absent_change_is_no_data_unless_the_watcher_recorded_something():
    key = "new_version_before", "order", "deployment_regression"
    assert state(*key, []) == "no_data"
    assert state(*key, [rollout("auth")]) == "not_seen"
    assert state(*key, [rollout("auth")], gaps=["changes: changes unavailable"]) == (
        "no_data"
    )


def test_missing_logs_are_no_data_and_available_logs_not_seen():
    key = "logs_mention_setting", "order", "config_error"
    assert state(*key, []) == "not_seen"
    assert state(*key, [], MISSING) == "no_data"
    assert state(*key, [], {}) == "no_data"


def test_pod_status_is_unknown_in_older_investigations():
    key = "out_of_memory", "order", "memory_exhaustion"
    assert state(*key, []) == "no_data"
    assert state(*key, [calls("payment")]) == "not_seen"


def test_too_few_calls_are_no_data():
    items = [calls("payment", lost=(2, 900), samples=3)]
    assert state("time_lost_on_calls", "payment", "network_latency", items) == "no_data"


# ------------------------------------------------------------------ signs


def test_release_signs():
    items = [
        rollout("payment"),
        versions("payment", new=(100, 0.5)),
        metric("payment", "errors", 20, "20:00"),
        metric("payment", "latency"),
        *(
            request(
                "error",
                ("order", "POST /a", 500, 5, None),
                ("payment", "POST /b", 500, 5, 1),
            )
            for _ in range(5)
        ),
    ]
    assert judge("payment", "deployment_regression", items, FULL).found == 4
    caller = signs("order", "deployment_regression", items)
    assert caller["trouble_starts_here"].state == "speaks_against"
    assert caller["new_version_before"].state == "not_seen"


def test_release_of_a_healthy_service_speaks_against_it():
    items = [
        rollout("catalog"),
        versions("catalog"),
        metric("catalog", "errors"),
        metric("catalog", "latency"),
        metric("order", "latency", 20, "20:00"),
    ]
    got = signs("catalog", "deployment_regression", items)
    assert got["errors_on_new_version"].state == "speaks_against"
    assert got["worse_after_release"].state == "speaks_against"


def test_too_few_requests_per_version_are_no_data():
    items = [rollout("payment"), versions("payment", new=(3, 1.0))]
    key = "errors_on_new_version", "payment", "deployment_regression"
    assert state(*key, items) == "no_data"


def test_change_after_the_trouble_speaks_against():
    items = [setting("order", at="25:00"), metric("order", "errors", 20, "20:00")]
    assert state("setting_changed_before", "order", "config_error", items) == (
        "speaks_against"
    )


def test_old_change_is_not_the_trigger():
    items = [setting("order", at="01:00"), metric("order", "errors", 20, "20:00")]
    assert state("setting_changed_before", "order", "config_error", items) == "not_seen"


def test_connection_signs():
    slow = [calls("payment", lost=(2, 900)), metric("order", "latency", 20, "20:00")]
    got = signs("payment", "network_latency", slow)
    assert got["time_lost_on_calls"].state == "found"
    assert got["fast_while_calls_slow"].state == "found"
    assert got["callers_slower"].state == "found"
    flat = signs("payment", "network_latency", [calls("payment")])
    assert flat["time_lost_on_calls"].state == "speaks_against"
    assert flat["fast_while_calls_slow"].state == "not_seen"
    busy = signs("payment", "network_latency", [calls("payment", own=(10, 500))])
    assert busy["fast_while_calls_slow"].state == "speaks_against"


def test_own_work_signs():
    busy = [calls("payment", own=(10, 500))]
    assert state("own_work_slower", "payment", "cpu_saturation", busy) == "found"
    assert state(
        "own_work_slower", "payment", "cpu_saturation", [calls("payment")]
    ) == ("speaks_against")


def test_memory_and_crash_exclude_each_other():
    killed = [pod_status("order", "CrashLoopBackOff", "OOMKilled", 137)]
    crashed = [pod_status("order", "CrashLoopBackOff", "Error", 1)]
    reason = "no_other_reason_for_stop", "order", "pod_failure"
    memory = "out_of_memory", "order", "memory_exhaustion"
    assert state(*memory, killed) == "found"
    assert state(*reason, killed) == "speaks_against"
    assert state(*memory, crashed) == "speaks_against"
    assert state(*reason, crashed) == "found"
    # Exit code 137 alone may be a memory kill or a probe kill.
    unclear = [pod_status("order", "CrashLoopBackOff", "Error", 137)]
    assert state(*memory, unclear) == "not_seen"
    assert state(*reason, unclear) == "not_seen"


def test_unreachable_service():
    ended = request(
        "error", ("order", "POST /a", 500, 5, None), ("order", "POST", "error", 9, None)
    )
    stopped = metric(
        "payment",
        "traffic",
        -20,
        "20:00",
        points=[["10:20", 0.0], ["10:21", 0.0]],
        window={"mean": 0.0},
    )
    gone = item(
        "change",
        "payment",
        "x",
        {"kind": "scale", "keys": {"spec.replicas": {"from": "1", "to": "0"}}},
        at="19:50",
    )
    items = [log("order", "connection refused calling payment"), stopped, gone, ended]
    assert judge("payment", "dependency_unavailable", items, FULL).found == 4
    busy = [metric("payment", "traffic")]
    assert state("traffic_stopped", "payment", "dependency_unavailable", busy) == (
        "speaks_against"
    )


def test_database_signs_are_read_from_its_callers():
    items = [
        log("inventory", "database unavailable: connection refused"),
        metric("inventory", "errors", 20, "20:00"),
        event("postgres", "FailedScheduling"),
        request(
            "error",
            ("inventory", "POST /a", 503, 5, None),
            ("inventory", "SELECT x", "error", 9, None),
        ),
    ]
    assert judge("postgres", "database_connectivity", items, FULL).found == 4
    assert judge("inventory", "database_connectivity", items, FULL).found == 4


def test_slow_query():
    items = [
        log("catalog", "slow query took <*> ms"),
        metric("catalog", "latency", 20, "20:00"),
        request(
            "slow",
            ("catalog", "GET /a", 200, 5, None),
            ("catalog", "SELECT x", "ok", 900, None),
        ),
    ]
    assert judge("catalog", "database_slow_query", items, FULL).found == 4


def test_nothing_wrong_needs_every_service():
    services = [s for s in domain.SERVICES if s not in evidence_module.DATASTORES]
    quiet = [metric(s, "errors") for s in services]
    key = "errors_normal", "order", "no_clear_fault"
    assert state(*key, quiet) == "found"
    assert state(*key, quiet[1:]) == "no_data"
    assert state(*key, [*quiet[1:], metric(services[0], "errors", 9, "20:00")]) == (
        "speaks_against"
    )


# ------------------------------------------------------------------ rules corrected
# after the first practice run (docs/challenge.md, "Changes after the first run")


def test_a_few_lines_are_not_lost_contact():
    key = "callers_lose_contact", "payment", "pod_failure"
    text = "connection refused calling payment"
    assert state(*key, [log("order", text, count=2)]) == "not_seen"
    assert state(*key, [log("order", text, count=4)]) == "found"


def test_a_message_speaks_about_the_last_service_it_names():
    passed_on = (
        "create_order failed: order: HTTP <*> connection refused calling payment"
    )
    items = [log("gateway", passed_on)]
    assert state("callers_lose_contact", "order", "pod_failure", items) == "not_seen"
    own = [log("gateway", "create_order failed: order: connection refused")]
    assert state("callers_lose_contact", "order", "pod_failure", own) == "found"


def test_probe_failures_of_a_rollout_do_not_count():
    key = "probes_failed", "payment", "pod_failure"
    old_pod = event("payment", "Unhealthy", at="01:00", last="20:00")
    assert state(*key, [old_pod, rollout("payment", at="19:30")]) == "not_seen"
    assert state(*key, [old_pod]) == "found"
    lasting = event("payment", "Unhealthy", at="19:40", last="29:00")
    assert state(*key, [lasting, rollout("payment", at="19:30")]) == "found"


def test_three_slow_requests_cannot_rule_a_cause_out():
    fine = [
        request(
            "slow",
            ("order", "POST /a", 200, 900, None),
            ("payment", "POST /b", 200, 5, 1),
        )
        for _ in range(3)
    ]
    assert state("requests_lose_time", "payment", "network_latency", fine) == "not_seen"
    assert (
        state("largest_part_of_slow_requests", "payment", "cpu_saturation", fine)
        == "not_seen"
    )
    assert state("time_in_database", "order", "database_slow_query", fine) == "not_seen"


def test_a_few_failed_requests_cannot_rule_a_cause_out():
    deeper = request(
        "error", ("order", "POST /a", 500, 5, None), ("payment", "POST /b", 500, 5, 1)
    )
    for category, key, service in (
        ("deployment_regression", "trouble_starts_here", "order"),
        ("database_connectivity", "requests_fail_at_database", "order"),
        ("dependency_unavailable", "requests_end_before", "payment"),
    ):
        assert state(key, service, category, [deeper] * 2) == "not_seen"
        assert state(key, service, category, [deeper] * 5) == "speaks_against"


# ------------------------------------------------------------------ comparison


def suspect(found=0, against=0, not_seen=0, no_data=0, category="config_error"):
    states = ["found"] * found + ["speaks_against"] * against
    states += ["not_seen"] * not_seen + ["no_data"] * no_data
    row = {"text": "t", "why": "w", "detail": "d"}
    return SuspectOut(
        service="order",
        category=category,
        signs=[{"key": str(i), "state": s, **row} for i, s in enumerate(states)],
        found=found,
        speaks_against=against,
        not_seen=not_seen,
        no_data=no_data,
    )


def test_compare_outcomes():
    strong, weak = suspect(found=3, not_seen=1), suspect(found=2, against=1, not_seen=1)
    assert compare(strong, weak).outcome == "answer_better"
    assert compare(weak, strong).outcome == "challenger_better"
    assert compare(weak, suspect(found=1, not_seen=3)).outcome == "equal"
    assert "3 of 4 expected signs found, none speaks against it" in (
        compare(strong, weak).text
    )
    assert (
        "Neither suspect fits" in compare(suspect(not_seen=4), suspect(not_seen=4)).text
    )


def test_compare_says_when_missing_data_matters():
    some = suspect(found=2, not_seen=1, no_data=1)
    text = compare(some, suspect(found=1, not_seen=3)).text
    assert "1 sign could not be checked, which could change this" in text
    sure = compare(suspect(found=4), suspect(against=1, not_seen=2, no_data=1)).text
    assert "could not be checked" not in sure


def test_cannot_compare():
    good = suspect(found=4)
    assert compare(None, good).outcome == "cannot_compare"
    assert compare(good, suspect(no_data=4)).outcome == "cannot_compare"
    assert compare(good, judge("order", "unknown", [])).outcome == "cannot_compare"


def test_no_clear_fault_is_the_same_for_every_service():
    one, other = (judge(s, "no_clear_fault", [], FULL) for s in ("order", "auth"))
    assert compare(one, other).outcome == "equal"


# ------------------------------------------------------------------ mock export


def test_mock_export(tmp_path):
    answer = {
        "hypothesis_id": "h1",
        "service": "payment",
        "category": "deployment_regression",
        "status": "evidence_verified",
    }
    given = {
        "investigation_id": "i1",
        "answer": answer,
        "coverage": FULL,
        "data_gaps": [],
        "items": everything(),
    }
    source, target = tmp_path / "items.json", tmp_path / "out.json"
    source.write_text(json.dumps(given), encoding="utf-8")
    assert mock_export.main([str(source), str(target)]) == 0
    out = json.loads(target.read_text(encoding="utf-8"))
    assert len(out) == len(SUSPECTS) - 1
    assert "payment/deployment_regression" not in out
    TypeAdapter(dict[str, ChallengeOut]).validate_python(out)
    assert (
        mock_export.export({**given, "answer": None})["order/unknown"]["answer"] is None
    )


# ------------------------------------------------------------------ slow release, old records


def test_a_slow_release_without_errors_is_not_ruled_out_by_equal_error_shares():
    """The version comparison knows errors only: when nothing fails, it says nothing."""
    slow = [
        rollout("payment"),
        versions("payment"),
        metric("payment", "errors"),
        metric("payment", "latency", 20, "20:00"),
    ]
    key = "errors_on_new_version"
    assert state(key, "payment", "deployment_regression", slow) == "not_seen"
    failing = [*slow[:2], metric("payment", "errors", 20, "20:00")]
    assert state(key, "payment", "deployment_regression", failing) == "speaks_against"


@pytest.mark.parametrize(
    ("last", "expected"), [("01:00", "not_seen"), ("20:30", "found")]
)
def test_a_container_record_from_long_before_the_trouble_does_not_count(last, expected):
    trouble = metric("order", "errors", 20, "20:00")
    killed = event("order", "OOMKilled", at="00:30", last=last)
    backoff = event(
        "order", "BackOff", at="00:30", last=last, message="Back-off restarting"
    )
    items = [trouble, killed, backoff, calls("order")]
    judged = signs("order", "memory_exhaustion", items)
    assert judged["out_of_memory"].state == expected
    assert judged["container_restarted"].state == expected
    if expected == "not_seen":
        assert "near the trouble" in judged["container_restarted"].detail


def test_a_lifetime_restart_count_alone_is_no_restart_now():
    waiting = pod_status("order", "ImagePullBackOff", "unknown", None)
    waiting["summary"]["data"] |= {"last_message": "Container x is waiting"}
    assert state("container_restarted", "order", "pod_failure", [waiting]) == "not_seen"


# ------------------------------------------------------------------ found by trying to break it

UNANSWERED = (
    ("gateway", "POST /orders", 502, 1, None),
    ("order", "POST /orders", 500, 2, 1),
    ("order", "POST", "error", 1, None),
)
AT_DATABASE = (*UNANSWERED[:2], ("order", "INSERT orders", "error", 1, None))


@pytest.mark.parametrize("path", [UNANSWERED, AT_DATABASE])
def test_an_unanswered_call_does_not_start_the_trouble_at_the_caller(path):
    items = [
        rollout("order"),
        versions("order", old=(400, 0.0), new=(300, 0.6)),
        metric("order", "errors", 50, "20:00"),
        *[request("error", *path) for _ in range(5)],
    ]
    got = signs("order", "deployment_regression", items)
    assert got["trouble_starts_here"].state == "not_seen"
    # The old version may have served only before the trouble: no sign of its own.
    assert got["errors_on_new_version"].state == "not_seen"


def test_without_a_time_of_trouble_no_change_fits():
    change, pool = rollout("order"), setting("postgres", key="DB_POOL_SIZE")
    key = "new_version_before"
    assert state(key, "order", "deployment_regression", [change], {}) == "no_data"
    calm = [metric(s, m) for s in domain.SERVICES for m in ("errors", "latency")]
    items = [change, pool, *calm]
    assert state(key, "order", "deployment_regression", items) == "not_seen"
    got = signs("postgres", "database_connectivity", items)
    assert got["reason_no_connection"].state != "found"


def test_a_series_that_ends_early_is_missing_data():
    stopped = metric("payment", "traffic", points=[["10:19", 10], ["10:20", 10]])
    stopped["ts_end"] = "2026-12-01T10:20:00Z"
    items = [stopped, metric("order", "traffic")]
    key = "traffic_stopped"
    assert state(key, "payment", "dependency_unavailable", items) == "no_data"
    calm = [metric("payment", m) for m in ("errors", "latency")]
    for m in calm:
        m["ts_end"] = stopped["ts_end"]
    got = signs("payment", "deployment_regression", [*items, *calm, rollout("payment")])
    assert got["worse_after_release"].state == "no_data"


def test_the_first_direction_of_a_metric_does_not_rule_out_the_other():
    fell_then_rose = metric("order", "latency", -95, "18:00")
    got = signs("order", "cpu_saturation", [fell_then_rose])
    assert got["responses_slower"].state == "not_seen"
    points = [["10:18", 20], ["10:19", 21], ["10:20", 0], ["10:21", 0], ["10:22", 0]]
    rose_then_stopped = metric("payment", "traffic", 40, "18:00", points=points)
    items = [rose_then_stopped, metric("order", "errors", 20, "19:00")]
    key = "traffic_stopped"
    assert state(key, "payment", "dependency_unavailable", items) == "found"


def test_a_rollback_during_the_trouble_did_not_make_it_worse():
    items = [
        rollout("order", at="25:00"),
        metric("order", "errors", 50, "20:00"),
        metric("order", "latency", 9, "27:00"),
    ]
    got = signs("order", "deployment_regression", items)
    assert got["worse_after_release"].state == "not_seen"


def test_stray_log_lines_do_not_date_the_trouble():
    items = [
        log("order", "could not mark order as failed", 4, first="10:00"),
        rollout("order", at="19:00"),
        metric("order", "errors", 50, "20:00"),
    ]
    key = "new_version_before"
    assert state(key, "order", "deployment_regression", items) == "found"


@pytest.mark.parametrize("cause", ["database_connectivity", "database_slow_query"])
def test_a_service_without_a_database_has_no_database_signs(cause):
    items = [metric("payment", m, 50, "20:00") for m in ("errors", "latency")]
    got = signs("payment", cause, [*items, log("payment", "slow query")])
    assert {s.state for s in got.values()} == {"no_data"}


def test_a_database_error_passed_on_is_about_the_other_service():
    passed_on = log("order", "x failed: inventory: 503 database pool exhausted", 200)
    key = "no_database_connection"
    assert state(key, "order", "database_connectivity", [passed_on]) == "not_seen"
    own = log("order", "database connection pool exhausted", 200)
    assert state(key, "order", "database_connectivity", [own]) == "found"


def scaled(service, at, to):
    keys = {"replicas": {"from": "2", "to": to}}
    return item("change", service, "x", {"kind": "scale", "keys": keys}, at=at)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ([("18:00", "0")], "found"),
        ([("28:00", "0")], "not_seen"),
        ([("08:00", "0"), ("09:00", "2")], "not_seen"),
    ],
)
def test_scaled_to_zero_needs_the_right_time(changes, expected):
    items = [scaled("payment", *c) for c in changes]
    items.append(metric("order", "errors", 50, "20:00"))
    got = signs("payment", "dependency_unavailable", items)
    assert got["reason_it_is_gone"].state == expected


def test_quiet_means_no_failed_probes_and_complete_logs():
    old = log("catalog", "old message", new=False)
    key = "nothing_new_reported"
    assert state(key, "order", "no_clear_fault", [old]) == "found"
    probe = event("order", "Unhealthy", message="Readiness probe failed")
    assert state(key, "order", "no_clear_fault", [old, probe]) == "speaks_against"
    gap = ["error log lines capped at 500 for order: counts are lower bounds"]
    assert state(key, "order", "no_clear_fault", [old], gaps=gap) == "no_data"


@pytest.mark.parametrize("code", [0, 143])
def test_a_clean_exit_is_no_error(code):
    stopped = [pod_status("order", "CrashLoopBackOff", "Completed", code)]
    for cause, key in (
        ("pod_failure", "no_other_reason_for_stop"),
        ("memory_exhaustion", "out_of_memory"),
    ):
        assert key in signs("order", cause, stopped)
        assert state(key, "order", cause, stopped) in ("not_seen", "no_data")


def test_odd_values_never_crash():
    odd = [
        request("error", ("order", "x", "²", 1, 1)),
        metric("order", "latency", 10**400),
    ]
    judge("order", "cpu_saturation", odd, FULL)


@pytest.mark.parametrize(("slower", "expected"), [(True, "not_seen"), (False, "found")])
def test_waiting_for_a_service_that_became_slow_is_not_the_start(slower, expected):
    """A caller that times out is the start only if the service it calls is as fast as
    before (then its own time limit is wrong)."""
    path = (("gateway", "POST /orders", 502, 1, None), ("order", "POST", 500, 2, 1))
    items = [
        setting("order"),
        log("order", "timeout calling payment", 200),
        *[request("error", *path) for _ in range(5)],
        metric("order", "errors", 50, "20:00"),
        calls("payment", own=(10.0, 700.0 if slower else 10.0)),
    ]
    assert state("trouble_starts_here", "order", "config_error", items) == expected


def test_a_lone_series_that_ends_early_is_missing_data_too():
    stopped = metric("payment", "traffic", points=[["10:20", 10]])
    stopped["ts_end"] = "2026-12-01T10:20:00Z"
    items = [stopped, log("order", "connection refused calling payment")]
    key = "traffic_stopped"
    assert state(key, "payment", "dependency_unavailable", items) == "no_data"


# ------------------------------------------------------------------ found on real data


def test_one_abnormal_minute_is_neither_a_rise_nor_normal():
    """An investigation started right after the alert has one bad minute: too few for an
    onset (two are needed), but the metric did not stay normal."""
    started = metric("payment", "errors", 68.7)
    release = signs(
        "payment",
        "deployment_regression",
        [rollout("payment"), started, metric("payment", "latency", 0.1)],
    )
    assert release["worse_after_release"].state == "not_seen"
    slow = signs("payment", "cpu_saturation", [metric("payment", "latency", 9)])
    assert slow["responses_slower"].state == "not_seen"
    everywhere = [metric(s, "errors") for s in domain.SERVICES if s != "payment"]
    quiet = signs("payment", "no_clear_fault", [started, *everywhere])
    assert quiet["errors_normal"].state == "not_seen"


@pytest.mark.parametrize(
    ("first_error", "expected"), [("29:07", "no_data"), ("20:07", "speaks_against")]
)
def test_a_flat_metric_needs_two_minutes_of_trouble_to_speak_against(
    first_error, expected
):
    """A rise takes two abnormal minutes to be seen. With less stored since the trouble
    began, "did not rise" is missing data (the series here end at 10:30:00)."""
    items = [
        log("payment", "x failed", first=first_error),
        metric("order", "latency", -0.9),
    ]
    got = signs("payment", "network_latency", items)
    assert got["callers_slower"].state == expected


# ------------------------------------------------------------------ second attack


def calm(*services):
    return [metric(s, m) for s in services for m in ("errors", "latency")]


def test_a_database_step_is_the_services_own_when_other_users_stay_calm():
    path = (
        ("gateway", "GET /products", 502, 1, None),
        ("catalog", "GET /products", 500, 2, 1),
        ("catalog", "SELECT products", "error", 1, None),
    )
    items = [
        rollout("catalog"),
        versions("catalog", old=(400, 0.0), new=(300, 0.6)),
        metric("catalog", "errors", 50, "20:00"),
        *[request("error", *path) for _ in range(5)],
    ]
    alone = signs(
        "catalog", "deployment_regression", items + calm("order", "inventory")
    )
    assert alone["trouble_starts_here"].state == "found"
    assert alone["errors_on_new_version"].state == "found"
    shared = [*items, metric("order", "errors", 50, "20:00"), *calm("inventory")]
    # Others suffer too, or we do not know: it may be the database.
    for evidence in (shared, items):
        got = signs("catalog", "deployment_regression", evidence)
        assert got["trouble_starts_here"].state == "not_seen"


def test_a_blip_before_the_release_does_not_speak_against_it():
    items = [
        metric("payment", "latency", 3.5, "16:00"),
        rollout("payment", at="19:30"),
        metric("payment", "errors", 50, "20:00"),
        versions("payment", new=(100, 0.5)),
    ]
    got = signs("payment", "deployment_regression", items)
    assert got["new_version_before"].state == "not_seen"
    assert got["errors_on_new_version"].state == "found"


def test_a_timeout_for_a_sick_service_says_nothing_about_a_setting():
    waits = log("order", "timeout calling payment", 200)
    slow = calls("payment", own=(10.0, 700.0))
    fast = calls("payment")
    key = "logs_mention_setting"
    assert state(key, "order", "config_error", [waits, slow]) == "not_seen"
    assert state(key, "order", "config_error", [waits, fast]) == "found"
    gone = log("order", "connection refused calling payment", 50)
    assert state(key, "order", "config_error", [waits, gone, fast]) == "not_seen"
    own = log("order", "invalid configuration value", 50)
    assert state(key, "order", "config_error", [waits, slow, own]) == "found"


def test_waiting_must_be_the_main_complaint_and_the_slowdown_real():
    path = (("gateway", "POST /orders", 502, 1, None), ("order", "POST", 500, 2, 1))
    base = [
        metric("order", "errors", 50, "20:00"),
        *[request("error", *path) for _ in range(5)],
    ]
    few = [
        *base,
        log("order", "KeyError", 500),
        log("order", "timeout calling payment", 4),
        metric("payment", "latency", 9, "20:00"),
    ]
    assert state("trouble_starts_here", "order", "config_error", few) == "found"
    # Per call nothing got slower: that is the better measure than a p95 with z 4.
    flat = [
        *base,
        log("order", "timeout calling payment", 200),
        metric("payment", "latency", 4, "20:00"),
        calls("payment"),
    ]
    assert state("trouble_starts_here", "order", "config_error", flat) == "found"


def test_an_inner_step_is_no_unanswered_call():
    path = (
        ("payment", "POST /charge", 500, 1, 1),
        ("payment", "compute_charge", "error", 1, None),
    )
    items = [request("error", *path) for _ in range(5)]
    assert state("trouble_starts_here", "payment", "config_error", items) == "found"


@pytest.mark.parametrize(
    ("text", "service", "expected"),
    [
        ("could not save order: database connection refused", "inventory", "found"),
        ("stock for order 7: too many connections to database", "inventory", "found"),
        ("x failed: order: database connection refused", "inventory", "not_seen"),
    ],
)
def test_a_shop_word_is_not_a_service_name(text, service, expected):
    got = signs(service, "database_connectivity", [log(service, text)])
    assert got["no_database_connection"].state == expected


def test_a_message_is_about_the_service_that_failed_not_the_last_word():
    text = "create_order failed: order: connection refused, payment not attempted"
    items = [log("gateway", text)]
    key = "callers_lose_contact"
    assert state(key, "order", "dependency_unavailable", items) == "found"


def test_a_few_deeper_failures_do_not_cancel_the_version_comparison():
    items = [
        rollout("order"),
        versions("order", new=(100, 0.5)),
        metric("order", "errors", 50, "20:00"),
        request("error", *UNANSWERED),
    ]
    key = "errors_on_new_version"
    assert state(key, "order", "deployment_regression", items) == "found"


def test_stopped_traffic_needs_two_minutes_in_a_row():
    points = [["10:10", 0], ["10:29", 0]]
    apart = metric("payment", "traffic", -20, "10:00", points=points)
    key = "traffic_stopped"
    assert state(key, "payment", "dependency_unavailable", [apart]) != "found"


def test_the_end_of_the_investigation_shows_that_all_series_stopped_early():
    items = [metric(s, m) for s in domain.SERVICES for m in ("errors", "traffic")]
    late = "2026-12-01T10:40:00Z"
    judged = judge("payment", "no_clear_fault", items, FULL, [], until=late)
    assert {s.key: s.state for s in judged.signs}["errors_normal"] == "no_data"


def test_a_verdict_that_missing_data_could_turn_says_so_first():
    text = compare(suspect(2, no_data=0), suspect(1, no_data=2)).text
    assert text.startswith("On the signs we could check, the AI's answer fits")
    assert compare(suspect(3), suspect(1)).text.startswith("The AI's answer fits")


# ------------------------------------------------------------------ an env change in a
# Deployment is a settings change


def test_an_env_change_is_a_settings_change():
    items = [env_rollout("order"), metric("order", "errors", 20, "20:00")]
    for key in ("setting_changed_before", "worse_after_setting"):
        assert state(key, "order", "config_error", items) == "found"


@pytest.mark.parametrize(
    "change",
    [
        env_rollout("order", new="app:2"),  # a new version, not only a setting
        env_rollout("order", key="template"),
    ],
)
def test_other_rollouts_are_no_settings_change(change):
    items = [change, metric("order", "errors", 20, "20:00")]
    assert state("setting_changed_before", "order", "config_error", items) != "found"


def test_an_env_rollout_still_starts_pods():
    old_pod = event("payment", "Unhealthy", at="01:00", last="20:00")
    items = [old_pod, env_rollout("payment", at="19:30")]
    assert state("probes_failed", "payment", "pod_failure", items) == "not_seen"


@pytest.mark.parametrize("name", ["env.DB_HOST", "env.order.DB_HOST"])
def test_a_database_setting_in_env_explains_lost_connections(name):
    items = [env_rollout("order", key=name), metric("order", "errors", 20, "20:00")]
    got = state("reason_no_connection", "order", "database_connectivity", items)
    assert got == "found"
