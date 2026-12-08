"""Verification with a fake Prometheus, a fake cluster and a patched clock."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.core import domain
from app.telemetry.errors import TelemetryUnavailable
from app.telemetry.models import Alert, Point, Series
from executor.__main__ import main
from executor.settings import VerifySettings
from executor.tests.fakes import ACT_1, NOW, Clock, FakeAudit
from executor.verify import (
    INCOMPLETE_REASON,
    NEXT_STEP,
    REPLAY_REASON,
    Verification,
    Verifier,
    VerifyRequest,
    alert_rules,
    max_p95_s,
    queries_for,
    services_to_check,
    statuses_for,
)

IMAGE = "shoplite:payment-1.4.0"
SERVICES = ["payment", "order", "gateway"]


class FakeProm:
    """`error` and `p95` take (service, seconds since start) and return a value, or
    None for "no series"."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.error: Callable[[str, float], float | None] = lambda s, t: 0.0
        self.p95: Callable[[str, float], float | None] = lambda s, t: 0.05
        self.firing: Callable[[float], list[tuple[str, str, str]]] = lambda t: []
        self.down: Callable[[float], bool] = lambda t: False
        self.calls = 0

    def _call(self) -> None:
        self.calls += 1
        if self.down(self.clock.t):
            raise TelemetryUnavailable(
                "prometheus", "ConnectError on GET /api/v1/query"
            )

    def _series(self, promql: str, at) -> list[Series]:
        service = re.search(r'service_name="(\w+)"', promql).group(1)
        value = (self.p95 if "histogram_quantile" in promql else self.error)(
            service, self.clock.t
        )
        if value is None:
            return []
        return [Series(labels={}, points=[Point(at=at, value=value)])]

    def query(self, promql, at):
        self._call()
        return self._series(promql, at)

    def query_range(self, promql, start, end, step_s):
        self._call()
        return self._series(promql, end)

    def alerts(self):
        self._call()
        return [
            Alert(
                name=name,
                labels={"alertname": name, "service_name": service},
                state=state,
                active_at=NOW,
                value=1.0,
            )
            for name, service, state in self.firing(self.clock.t)
        ]


def pod(name: str, image: str = IMAGE, ready: bool = True, **meta) -> dict:
    return {
        "metadata": {"name": name, "labels": {"app": "payment"}} | meta,
        "spec": {"containers": [{"name": "payment", "image": image}]},
        "status": {"conditions": [{"type": "Ready", "status": str(ready)}]},
    }


class FakeReader:
    def __init__(self) -> None:
        self.image = IMAGE
        self.replicas = 2
        self.pods = [pod("payment-a"), pod("payment-b")]
        self.down = False
        self.calls = 0

    def list_raw(self, resource, namespace=None):
        assert namespace == "shop"
        self.calls += 1
        if self.down:
            raise TelemetryUnavailable("kubernetes", "HTTP 401")
        if resource == "pods":
            return self.pods, "1"
        container = {"name": "payment", "image": self.image}
        deployment = {
            "metadata": {"name": "payment", "generation": 1},
            "spec": {
                "replicas": self.replicas,
                "template": {"spec": {"containers": [container]}},
            },
            "status": {
                "observedGeneration": 1,
                "replicas": self.replicas,
                "updatedReplicas": self.replicas,
                "availableReplicas": self.replicas,
            },
        }
        return [deployment], "1"


class World:
    def __init__(self, **kw) -> None:
        self.clock = Clock()
        self.prom = FakeProm(self.clock)
        self.reader = FakeReader()
        self.audit = FakeAudit()
        self.settings = VerifySettings(
            _env_file=None,
            verify_interval_s=30,
            verify_stable_s=60,
            verify_timeout_s=300,
        )
        self.verifier = Verifier(
            self.prom,
            self.reader,
            self.audit,
            self.settings,
            now=self.clock.now,
            sleep=self.clock.sleep,
            **kw,
        )

    def run(self, **overrides) -> Verification:
        return self.verifier.run(request(**overrides))

    def events(self) -> list[str]:
        return [r.event for r in self.audit.records]


def request(**overrides) -> VerifyRequest:
    return VerifyRequest(
        **{
            "action_id": ACT_1,
            "incident_id": "INC-0001",
            "deployment": "payment",
            "executed_at": NOW,
            "execute_outcome": "succeeded",
            "to_images": {"payment": IMAGE},
            "services": SERVICES,
            "first_alert_at": NOW - timedelta(minutes=5),
        }
        | overrides
    )


def elapsed(state: Verification) -> float:
    return (state.finished_at - state.started_at).total_seconds()


def audited(world: World, outcome: str) -> None:
    """Exactly a start and a result record, whatever the path."""
    result = (
        "action.verified" if outcome == "verified" else "action.verification_failed"
    )
    assert world.events() == ["action.verification_started", result]
    assert world.audit.records[-1].outcome == outcome
    assert world.audit.records[-1].target == "shop/Deployment/payment"


def never_green(state: Verification) -> None:
    assert state.hypothesis_status == "remediation_inconclusive"
    assert state.action_status == "verification_failed"
    assert state.next_step == NEXT_STEP


def test_recovers_verified_only_after_the_stable_window():
    world = World()
    world.prom.error = lambda s, t: 0.4 if t < 60 and s == "payment" else 0.0
    state = world.run()
    assert state.outcome == "verified"
    assert [c.healthy for c in state.checks] == [False, False, True, True, True]
    assert elapsed(state) == 120  # healthy from 60, for 60 s
    assert state.hypothesis_status == "confirmed_by_remediation"
    assert (state.action_status, state.next_step) == ("verified", None)
    assert len(state.samples) == 5 * 3
    first = state.samples[0]
    assert (first.service, first.err_ratio, first.p95_s) == ("payment", 0.4, 0.05)
    assert state.baseline["gateway"]["p95_s"].median == 0.05
    assert state.promql["order"] == queries_for("order")
    Verification.model_validate(json.loads(state.model_dump_json()))
    audited(world, "verified")


def test_a_flap_resets_the_window():
    world = World()
    world.prom.p95 = lambda s, t: 1.5 if t == 30 and s == "gateway" else 0.05
    state = world.run()
    assert state.outcome == "verified"
    assert [c.healthy for c in state.checks] == [True, False, True, True, True]
    assert elapsed(state) == 120  # not 60: the first healthy check does not count


def test_never_recovers_names_service_metric_and_last_value():
    world = World()
    world.prom.error = lambda s, t: 0.34 if s == "order" else 0.0
    state = world.run()
    assert state.outcome == "not_verified"
    assert "order 5xx ratio 34.0% (needs < 1%)" in state.reason
    assert "payment" not in state.reason
    assert (state.blockers[0].service, state.blockers[0].value) == ("order", 0.34)
    assert elapsed(state) == 300
    assert len(state.checks) == 11
    never_green(state)
    audited(world, "not_verified")


@pytest.mark.parametrize(
    ("metric", "value"), [("error", 0.01), ("p95", 0.8)], ids=["error", "p95"]
)
def test_the_thresholds_are_strict(metric, value):
    world = World()
    setattr(world.prom, metric, lambda s, t: value)
    assert world.run().outcome == "not_verified"


def test_between_1_and_5_percent_is_not_recovered_though_no_alert_fires():
    world = World()
    world.prom.error = lambda s, t: 0.03
    assert world.run().outcome == "not_verified"


def test_a_firing_alert_blocks_and_pending_or_foreign_ones_do_not():
    world = World()
    world.prom.firing = lambda t: [
        ("HighErrorRate", "gateway", "pending"),
        ("HighErrorRate", "catalog", "firing"),  # not a checked service
        ("SomethingElse", "payment", "firing"),  # not one of the rules
    ]
    assert world.run().outcome == "verified"
    world = World()
    world.prom.firing = lambda t: [("LatencyP95High", "gateway", "firing")]
    state = world.run()
    assert state.outcome == "not_verified"
    assert "gateway alert firing: LatencyP95High" in state.reason
    assert state.samples[-1].alerts == ["LatencyP95High"]


def test_platform_alerts_block_and_an_unreadable_source_is_unknown():
    world = World(other_alerts=lambda services: [("payment", "CrashLoopBackOff")])
    state = world.run()
    assert state.outcome == "not_verified" and "CrashLoopBackOff" in state.reason

    def broken(services):
        raise ConnectionError("database down")

    state = World(other_alerts=broken).run()
    assert state.outcome == "unknown" and "RootTrace alerts" in state.reason
    never_green(state)


def test_prometheus_down_is_unknown():
    world = World()
    world.prom.down = lambda t: True
    state = world.run()
    assert state.outcome == "unknown"
    assert "Prometheus unreachable" in state.reason
    assert all(s.err_ratio is None and s.alerts is None for s in state.samples)
    # One failed request per check, plus one for the baseline.
    assert world.prom.calls == len(state.checks) + 1
    never_green(state)
    audited(world, "unknown")


def test_missing_series_is_unknown():
    world = World()
    world.prom.p95 = lambda s, t: None if s == "order" else 0.05
    state = world.run()
    assert state.outcome == "unknown"
    assert "order p95_s: no series" in state.reason
    never_green(state)
    audited(world, "unknown")


def test_a_known_breach_outranks_missing_data():
    world = World()
    world.prom.p95 = lambda s, t: None if s == "order" else 0.05
    world.prom.error = lambda s, t: 0.5 if s == "payment" else 0.0
    assert world.run().outcome == "not_verified"


def test_data_that_comes_back_can_still_verify():
    world = World()
    world.prom.down = lambda t: t < 90
    assert world.run().outcome == "verified"


def test_data_lost_near_the_deadline_is_unknown():
    world = World()
    world.prom.error = lambda s, t: 0.4 if t < 240 else 0.0
    world.prom.down = lambda t: t == 270
    state = world.run()
    assert state.outcome == "unknown"


@pytest.mark.parametrize(
    "outcome", ["failed", "timeout", "superseded", "in_progress", "refused", None]
)
def test_execute_did_not_succeed(outcome):
    world = World()
    state = world.run(execute_outcome=outcome)
    assert (state.outcome, state.reason) == ("not_verified", INCOMPLETE_REASON)
    assert world.prom.calls == world.reader.calls == 0
    never_green(state)
    audited(world, "not_verified")


def test_replay_is_unknown_without_polling():
    world = World(telemetry_source="bundle:r3-s7-01")
    state = world.run()
    assert (state.outcome, state.reason) == ("unknown", REPLAY_REASON)
    assert world.prom.calls == world.reader.calls == 0
    assert state.checks == [] and state.samples == [] and world.clock.t == 0
    never_green(state)
    audited(world, "unknown")


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (lambda r: r.pods.pop(), "pods 1/2 Ready"),
        (lambda r: r.pods.append(pod("payment-c", ready=False)), "is not Ready"),
        (lambda r: r.pods.append(pod("payment-c", "shoplite:payment-1.5.0")), "runs"),
        (lambda r: setattr(r, "image", "shoplite:payment-1.5.0"), "template"),
        (lambda r: (setattr(r, "replicas", 0), r.pods.clear()), "pods 0/0"),
    ],
    ids=["too-few", "not-ready", "old-image", "superseded", "scaled-to-zero"],
)
def test_pods_must_be_ready_on_the_new_image(change, says):
    world = World()
    change(world.reader)
    state = world.run()
    assert state.outcome == "not_verified" and says in state.reason


def test_a_terminating_pod_does_not_count():
    world = World()
    old = pod(
        "payment-old", "shoplite:payment-1.5.0", False, deletionTimestamp="2026-12-07"
    )
    world.reader.pods.append(old)
    assert world.run().outcome == "verified"


def test_unreadable_cluster_or_unknown_image_is_unknown():
    world = World()
    world.reader.down = True
    assert world.run().outcome == "unknown"
    assert World().run(to_images={}).outcome == "unknown"


def test_a_gap_in_the_checks_restarts_the_window():
    world = World()
    state = world.verifier.start(request())
    world.verifier.check(state)
    world.clock.t = 200  # the worker was away
    world.verifier.check(state)
    assert state.outcome is None and state.healthy_since == state.checks[-1].at
    world.clock.t = 301
    world.verifier.check(state)
    assert state.outcome == "unknown" and "interrupted" in state.reason


def test_a_broken_audit_sink_does_not_lose_the_result():
    world = World()
    world.audit.broken = True
    state = world.run()
    assert state.outcome == "verified" and not state.audited


def test_only_verified_is_ever_green():
    for outcome in ("not_verified", "unknown", "", "ok", None):
        action, hypothesis, step = statuses_for(outcome)
        assert hypothesis == "remediation_inconclusive" and step == NEXT_STEP
        assert action == "verification_failed"
    for outcome in ("verified", "unknown"):
        action, hypothesis, _ = statuses_for(outcome)
        assert action in domain.ACTION_STATUSES
        assert hypothesis in domain.HYPOTHESIS_STATUSES


def test_the_queries_are_the_alert_rules():
    """The rule's selectors, narrowed to one service. The error ratio also yields 0
    when a service has no 5xx series, which the rule leaves out."""

    def squash(text: str) -> str:
        return re.sub(r"\s", "", text)

    def rule(name: str) -> str:
        return re.sub(r">[0-9.]+$", "", squash(alert_rules()[name]))

    def unfiltered(text: str) -> str:
        text = squash(text).replace('{service_name="payment"}', "")
        return text.replace('service_name="payment",', "")

    queries = queries_for("payment")
    assert unfiltered(queries["p95_s"]) == rule("LatencyP95High")
    numerator, denominator = rule("HighErrorRate").split("/")
    assert unfiltered(queries["error_ratio"]) == (
        f"({numerator}or{denominator}*0)/{denominator}"
    )
    assert max_p95_s() == 0.8


def test_services_are_the_target_and_everything_upstream():
    assert services_to_check("payment") == SERVICES
    assert services_to_check("catalog") == ["catalog", "gateway"]
    assert services_to_check("gateway") == ["gateway"]


def test_settings(monkeypatch):
    for name in ("INTERVAL", "STABLE", "TIMEOUT"):
        monkeypatch.delenv(f"RT_VERIFY_{name}_S", raising=False)
    s = VerifySettings(_env_file=None)
    assert (s.verify_interval_s, s.verify_stable_s, s.verify_timeout_s) == (30, 60, 300)
    monkeypatch.setenv("RT_VERIFY_INTERVAL_S", "10")
    assert VerifySettings(_env_file=None).verify_interval_s == 10
    with pytest.raises(ValidationError):
        VerifySettings(_env_file=None, verify_stable_s=400)


def test_cli(capsys, tmp_path):
    world = World()
    out = tmp_path / "verification.json"
    argv = ["verify", "--deployment", "payment", "--since", "2026-12-07T11:55:00Z"]
    argv += ["--interval", "10", "--stable", "30", "--timeout", "120"]
    # The CLI's own interval and window only reach a verifier it builds itself.
    assert main([*argv, "--out", str(out)], verifier=world.verifier) == 0
    printed = capsys.readouterr().out
    assert "outcome: verified" in printed and "histogram_quantile" in printed
    assert json.loads(out.read_text())["request"]["services"] == SERVICES
    world.prom.down = lambda t: True
    assert main(argv, verifier=world.verifier) == 5
    world.prom.down = lambda t: False
    world.prom.error = lambda s, t: 0.5
    assert main(argv, verifier=world.verifier) == 4
    assert main([*argv, "--services", "nope"], verifier=world.verifier) == 2
