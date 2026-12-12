"""scripts/check.py against a fake machine: every row, exit codes, the demo requirements."""

from types import SimpleNamespace

import check
import pytest

NOW = 1_796_745_600.0  # 2026-12-08T16:00:00Z; the Gemini quota day began at 08:00Z


def call(model, at, status="ok", **extra):
    return {"model": model, "status": status, "created_at": at, "purpose": "investigate",
            "input_tokens": 10, "output_tokens": 5, "est_cost_usd": None, **extra}


TODAY = "2026-12-08T09:00:00+00:00"
YESTERDAY = "2026-12-08T07:59:00+00:00"  # before Pacific midnight


class FakeMachine(check.Source):
    """A healthy demo machine under the standard profile; tests change attributes."""

    def __init__(self, stack):
        self.stack = stack
        self.stopped: set[str] = set()
        self.dead: set[str] = set()
        self.images = dict(check.baseline_images())
        self.not_ready: set[str] = set()
        self.chaos: list[str] = []
        self.markers_on: set[str] = set()
        self.rps = 14.5
        self.api_up = True
        self.health = {"db": "ok", "prometheus": "ok", "loki": "unchecked", "jaeger": "unchecked",
                       "k8s": "unchecked", "gemini_circuit": "closed", "telemetry_source": "live"}
        self.token_age = 3600.0
        self.db_calls = [call("gemini-3.6-flash", YESTERDAY)]
        self.log_calls: list[dict] | None = []
        self.model: str | None = None

    def context(self):
        return "kind-roottrace"

    def container_running(self, name):
        return name not in self.stopped

    def _pod(self, namespace, app):
        return {"metadata": {"name": f"{app}-1", "namespace": namespace, "labels": {"app": app}},
                "spec": {"containers": [{"name": app, "image": self.images.get(app, "x")}]},
                "status": {"phase": "Running", "containerStatuses": [
                    {"name": app, "ready": app not in self.not_ready}]}}

    def pods(self, namespace):
        return [self._pod("shop", app) for app in self.images]

    def all_pods(self):
        return [*self.pods("shop"), self._pod("observability", "prometheus"),
                self._pod("loadgen", "loadgen")]

    def deployments(self):
        return [{"metadata": {"name": n}, "spec": {"template": {"spec": {
            "containers": [{"name": n, "image": i}]}}}} for n, i in self.images.items()]

    def chaos_objects(self):
        return list(self.chaos)

    def markers(self, pod, container):
        return {"receipt-copies.json": "receipt-copies.json" in self.markers_on}

    def admin_state(self, pod, container):
        return {"receipt_kb": 0}

    def http_ready(self, url):
        return True, "HTTP 200"

    def kubectl(self, *args, stdin=None):
        assert args[0] == "get", "check.py only reads"
        return self.stack.kubectl(*args)

    def get_json(self, url, params=None):
        if "/api/health" in url or "/api/llm-calls" in url or "/api/incidents" in url:
            if not self.api_up:
                raise ConnectionRefusedError("refused")
            if url.endswith("/api/health"):
                return 200, self.health
            if url.endswith("/api/incidents"):
                return 200, [{"status": "open"}, {"status": "resolved"}]
            return 200, {"llm_calls": self.db_calls}
        if url.endswith("/api/v1/targets"):
            return 200, {"data": {"activeTargets": [{"labels": {"job": "otel"}, "health": "up"}]}}
        if url.endswith("/api/v1/query"):
            if params["query"] == "time()":
                return 200, {"data": {"result": [NOW, str(NOW)]}}
            return 200, {"data": {"result": [{"value": [NOW, str(self.rps)]}]}}
        return self.stack.get_json(url, params or {})

    def process_alive(self, pattern):
        return pattern not in self.dead

    def file_mtime(self, path):
        return None if self.token_age is None else NOW - self.token_age

    def call_log(self):
        return self.log_calls

    def model_investigate(self):
        return self.model

    def windows_offset(self):
        return 0.25


@pytest.fixture
def machine(stack, monkeypatch):
    # The fake token mtimes count back from NOW, so check.main must read the same clock.
    monkeypatch.setattr(check, "time", SimpleNamespace(time=lambda: NOW))
    return FakeMachine(stack)


def failing(machine, demo=False):
    return [r.name for r in check.collect(machine, demo, NOW) if r.status == check.FAIL]


def row(machine, name, demo=False):
    [found] = [r for r in check.collect(machine, demo, NOW) if r.name == name]
    return found


def test_a_healthy_machine_passes(machine, capsys):
    assert failing(machine) == []
    assert check.main([], source=machine) == 0
    assert "required rows OK" in capsys.readouterr().out
    assert row(machine, "open incidents").detail == "1 (1 open)"


def test_baseline_comes_from_deploy_shop():
    images = check.baseline_images()
    assert images["payment"] == "shoplite:payment-1.4.0"
    assert images["catalog"] == "shoplite:catalog-2.3.0"
    assert set(images) == set(check.batch.DEPLOYMENTS)


@pytest.mark.parametrize("change, name", [
    (lambda m: m.stopped.add("shoplite-pg"), "container shoplite-pg"),
    (lambda m: m.not_ready.add("auth"), "pods shop"),
    (lambda m: m.images.update(payment="shoplite:payment-1.5.0"), "image shop/payment"),
    (lambda m: m.chaos.append("NetworkChaos chaos-testing/x"), "chaos objects (all namespaces)"),
    (lambda m: m.markers_on.add("receipt-copies.json"), "fault switches (admin port)"),
    (lambda m: setattr(m, "rps", 5.0), "load (gateway, last 2 min)"),
    (lambda m: setattr(m, "api_up", False), "roottrace api"),
    (lambda m: m.health.update(telemetry_source="bundle:r-1"), "roottrace api"),
    (lambda m: m.health.update(prometheus="unchecked"), "roottrace api"),
    (lambda m: m.dead.add(check.WORKER_PATTERN), "worker process"),
    (lambda m: m.dead.add(check.WATCHER_PATTERN), "change watcher process"),
    (lambda m: setattr(m, "token_age", 21 * 3600), "rbac token age"),
    (lambda m: setattr(m, "token_age", None), "rbac token age"),
    (lambda m: setattr(m.stack, "alerts", [{"labels": {"alertname": "X"}, "state": "firing"}]),
     "alerts firing now"),
])
def test_each_problem_fails_its_row(machine, change, name):
    change(machine)
    assert name in failing(machine)
    assert check.main([], source=machine) == 1


def test_a_pending_alert_is_shown_but_does_not_fail(machine):
    machine.stack.alerts = [{"labels": {"alertname": "X"}, "state": "pending"}]
    assert row(machine, "alerts firing now").status == check.OK
    assert "pending: X" in row(machine, "alerts firing now").detail


def test_a_read_that_raises_is_a_failed_row(machine, monkeypatch):
    monkeypatch.setattr(machine, "chaos_objects", lambda: 1 / 0)
    found = row(machine, "chaos objects (all namespaces)")
    assert found.status == check.FAIL and "not checked: ZeroDivisionError" in found.detail


def test_demo_needs_the_demo_profile(machine, stack):
    assert row(machine, "alert profile", demo=True).status == check.FAIL
    assert row(machine, "alert profile").status == check.OK
    stack.configmaps["prometheus-rules-demo"] = {
        "metadata": {"annotations": {"roottrace.io/alert-profile": "demo"}}}
    stack.mounted, stack.loaded = "prometheus-rules-demo", "demo"
    assert row(machine, "alert profile", demo=True).status == check.OK
    assert failing(machine, demo=True) == []


def test_calls_are_counted_per_quota_day_from_the_larger_ledger(machine):
    machine.db_calls = [call("gemini-3.6-flash", TODAY), call("gemini-3.6-flash", YESTERDAY),
                        call("gemini-3.6-flash", TODAY, status="blocked_quota"),
                        call("gemini-3.6-flash", TODAY, input_tokens=0, output_tokens=0,
                             est_cost_usd=0)]  # forced failure
    machine.log_calls = [call("gemini-3.6-flash", TODAY)] * 3
    assert row(machine, "gemini gemini-3.6-flash").detail.startswith(
        "3/20 used today; the app will send 12 more")


@pytest.mark.parametrize("used, status", [(10, check.OK), (11, check.FAIL)])
def test_demo_needs_five_calls_the_app_can_still_send(machine, used, status):
    machine.log_calls = [call("gemini-3.6-flash", TODAY)] * used
    assert row(machine, "flash calls left for demo", demo=True).status == status
    assert row(machine, "gemini gemini-3.6-flash").status == check.INFO  # plain check: info


def test_demo_model_comes_from_the_environment_first(machine):
    machine.model = "gemini-3.8-flash"
    assert "gemini-3.8-flash (RT_MODEL_INVESTIGATE)" in \
        row(machine, "flash calls left for demo", demo=True).detail


def test_demo_without_any_ledger_fails(machine):
    machine.api_up, machine.log_calls = False, None
    assert row(machine, "flash calls left for demo", demo=True).status == check.FAIL
    assert row(machine, "gemini calls today").status == check.INFO


def test_tokens_are_never_opened(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("opened a file under secrets/")

    monkeypatch.setattr("builtins.open", refuse)
    monkeypatch.setattr(check.Path, "open", refuse)
    monkeypatch.setattr(check.Path, "read_text", refuse)
    monkeypatch.setattr(check.Path, "read_bytes", refuse)
    check.tokens(check.Source(), NOW)
