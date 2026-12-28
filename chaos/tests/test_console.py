"""The ShopLite console (chaos/console/): FastAPI TestClient with a fake inject backend, a fake
Prometheus, a fake kubectl and a fake RootTrace API. No network, no cluster, no subprocess.

Runs with fastapi + httpx (make console-test); make chaos-test skips this file without them.
"""

import json
import re
import socket
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

CHAOS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CHAOS))
import inject
from console import catalog, monitor
from console.__main__ import main as console_main
from console.app import create_app
from console.backend import InjectorBackend
from console.sources import Sources

REV = "deployment.kubernetes.io/revision"
BASE = monitor.load_baseline()
RULES = monitor.load_rules()


def epoch(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()


NOW = epoch("2026-12-08T10:05:00Z")
INJECTED = "2026-12-08T10:00:00.000Z"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(self, *args, **kwargs):
        raise AssertionError(f"a test opened a network connection: {args}")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: refuse(None, *a))


# ----------------------------------------------------------------------------- fake kubectl
class FakeKube:
    def __init__(self):
        self.down = False
        self.deployments = {name: {"image": want["image"], "revision": 1,
                                   "replicas": want["replicas"]}
                            for name, want in BASE["deployments"].items()}
        self.pods = {name: [{"ready": True, "restarts": 0, "waiting": None}
                            for _ in range(want["replicas"])]
                     for name, want in BASE["deployments"].items()}
        self.replicasets: list[dict] = [
            self.rs(name, d["image"], 1, "2026-12-02T14:31:03Z")
            for name, d in self.deployments.items()]
        self.configmaps = {name: dict(data) for name, data in BASE["configmaps"].items()}
        self.networkchaos: list[str] = []
        self.loadgen_replicas = 1
        self.calls: list[tuple[str, ...]] = []

    @staticmethod
    def rs(owner: str, image: str, revision: int, created: str) -> dict:
        return {"kind": "ReplicaSet", "metadata": {
            "name": f"{owner}-{revision}", "annotations": {REV: str(revision)},
            "creationTimestamp": created,
            "ownerReferences": [{"kind": "Deployment", "name": owner}]},
            "spec": {"template": {"metadata": {"annotations": {
                "roottrace.io/commit": f"e207e70 {owner}: release"}},
                "spec": {"containers": [{"name": owner, "image": image}]}}}}

    def roll(self, name: str, image: str, created: str) -> None:
        """A rollout to `image` (a new ReplicaSet created at `created`)."""
        d = self.deployments[name]
        d["revision"] += 1
        d["image"] = image
        self.replicasets.append(self.rs(name, image, d["revision"], created))

    def _shop(self) -> dict:
        items = []
        for name, d in self.deployments.items():
            items.append({"kind": "Deployment", "metadata": {
                "name": name, "annotations": {REV: str(d["revision"])}},
                "spec": {"replicas": d["replicas"], "template": {
                    "metadata": {"annotations": {"roottrace.io/commit": f"e207e70 {name}"}},
                    "spec": {"containers": [{"name": name, "image": d["image"]}]}}},
                "status": {"conditions": [{"type": "Progressing",
                                           "lastUpdateTime": "2026-12-02T14:31:03Z"}]}})
            for i, p in enumerate(self.pods[name]):
                state = {"waiting": {"reason": p["waiting"]}} if p["waiting"] else {"running": {}}
                if p.get("started") and not p["waiting"]:
                    state = {"running": {"startedAt": p["started"]}}
                last = {"terminated": p["last"]} if p.get("last") else {}
                items.append({"kind": "Pod", "metadata": {
                    "name": f"{name}-{i}", "labels": {"app": name},
                    "creationTimestamp": p.get("created", "2026-12-02T14:31:03Z")},
                              "status": {"containerStatuses": [{
                                  "name": name, "ready": p["ready"], "restartCount": p["restarts"],
                                  "state": state, "lastState": last}]}})
        return {"items": items + self.replicasets}

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        assert args[0] == "get", f"the console wrote with kubectl: {args}"
        if self.down:
            raise monitor.SourceDown("kubectl: connection refused")
        if args[1] == "deployments,pods,replicasets":
            return json.dumps(self._shop())
        if args[1:3] == ("deployment", "loadgen"):
            return json.dumps({"spec": {"replicas": self.loadgen_replicas},
                               "status": {"readyReplicas": self.loadgen_replicas}})
        if args[1:3] == ("deployment", "prometheus"):
            return json.dumps({"spec": {"template": {"spec": {"volumes": [
                {"name": "rules", "configMap": {"name": "prometheus-rules-abc"}}]}}}})
        if args[1:3] == ("configmap", "prometheus-rules-abc"):
            return json.dumps({"metadata": {"annotations": {
                "roottrace.io/alert-profile": "standard"}}})
        if args[1] == "configmaps":
            return json.dumps({"items": [{"metadata": {"name": n}, "data": d}
                                         for n, d in self.configmaps.items()]})
        if args[1] == "networkchaos.chaos-mesh.org":
            return json.dumps({"items": [{"metadata": {"name": n}} for n in self.networkchaos]})
        if args[1] == "podnetworkchaos.chaos-mesh.org":
            return json.dumps({"items": []})
        raise AssertionError(f"unexpected kubectl {args}")


# ----------------------------------------------------------------------------- fake HTTP
class FakeHttp:
    """Prometheus (instant, range, alerts, rules) and RootTrace's GET /api/incidents."""

    PROM = "http://prom.test"
    API = "http://rt.test"

    def __init__(self):
        self.prom_down = False
        self.rt_down = False
        self.rps = {s: 5.0 for s in monitor.HTTP_SERVICES} | {"gateway": 12.0}
        self.errors: dict[str, float] = {}
        self.p95_s = {s: 0.09 for s in monitor.HTTP_SERVICES}
        self.alerts: list[dict] = []
        self.alert_ranges: list[dict] = []  # Prometheus matrix series of ALERTS
        self.incidents: list[dict] = []
        self.details: dict[str, dict] = {}
        self.details_down = False
        self.urls: list[str] = []

    @staticmethod
    def vector(values: dict[str, float]) -> dict:
        return {"status": "success", "data": {"resultType": "vector", "result": [
            {"metric": {"service_name": s}, "value": [NOW, str(v)]} for s, v in values.items()]}}

    def matrix(self, values: dict[str, float], params: dict) -> dict:
        stamps = range(int(params["start"]), int(params["end"]) + 1, int(params["step"]))
        return {"status": "success", "data": {"resultType": "matrix", "result": [
            {"metric": {"service_name": s}, "values": [[t, str(v)] for t in stamps]}
            for s, v in values.items()]}}

    def __call__(self, url: str, params: dict):
        self.urls.append(url)
        if url.startswith(self.PROM):
            if self.prom_down:
                raise OSError("connection refused")
            path = url.removeprefix(self.PROM)
            if path == "/api/v1/rules":
                return 200, {"status": "success", "data": {"groups": [
                    {"interval": every, "rules": [{"type": "alerting", "name": name,
                                                   "duration": wait}]}
                    for name, (wait, every) in monitor.alert_profile.expected("standard").items()]}}
            if path == "/api/v1/alerts":
                return 200, {"status": "success", "data": {"alerts": self.alerts}}
            query = params["query"]
            values = {monitor.RPS_EXPR: self.rps, RULES["HighErrorRate"]["expr"]: self.errors,
                      RULES["LatencyP95High"]["expr"]: self.p95_s}
            if path == "/api/v1/query":
                return 200, self.vector(values[query])
            if path == "/api/v1/query_range":
                if query.startswith("ALERTS"):
                    return 200, {"status": "success", "data": {"result": self.alert_ranges}}
                return 200, self.matrix(values[query], params)
        if url.startswith(self.API):
            if self.rt_down:
                raise OSError("connection refused")
            path = url.removeprefix(self.API)
            if path == "/api/incidents":
                return 200, self.incidents
            if path.startswith("/api/incidents/"):
                if self.details_down:
                    return 500, None
                return 200, self.details[path.rsplit("/", 1)[1]]
        raise AssertionError(f"unexpected GET {url}")


# ----------------------------------------------------------------------------- fake inject backend
CONSOLE_GT = "/console/runs"


class FakeBackend:
    """Stands in for console.backend.InjectorBackend (i.e. for inject.py)."""

    catalog_image = "shoplite:catalog-2.3.1"

    def __init__(self):
        self.open: dict | None = None
        self.calls: list[tuple] = []
        self.fail_inject: str | None = None
        self.reverted: str | None = None
        self.flags = {"receipt_kb": 0}
        self.kube: FakeKube | None = None

    def open_run(self):
        return self.open

    def owns(self, run):
        return run["gt_path"].startswith(CONSOLE_GT)

    def validate(self, scenario, target, params):
        known = {"hold_s", "payment_timeout_ms", "latency_ms", "jitter_ms", "kb_per_order"}
        if set(params or {}) - known:
            raise inject.InjectError(f"{scenario} has no parameter {sorted(set(params) - known)}")

    def inject(self, scenario, target, params):
        self.calls.append(("inject", scenario, target, params))
        self.open = {"run_id": "r-20261208-901", "scenario_id": scenario, "target": target,
                     "injected_at": INJECTED, "gt_path": f"{CONSOLE_GT}/r-20261208-901.json",
                     "befores": [{"image": "shoplite:payment-1.4.0"}]}
        if self.fail_inject:
            raise inject.InjectError(self.fail_inject)
        return {"run_id": "r-20261208-901", "injected_at": INJECTED, "baseline_quiet": True}

    def clear(self, run_id):
        self.calls.append(("clear", run_id))
        self.open = None

    def reverted_outside(self, run):
        self.calls.append(("reverted_outside", run["run_id"]))
        return self.reverted

    def close_reverted(self, run, how):
        self.calls.append(("close_reverted", run["run_id"], how))
        self.open = None

    def catalog_rollout(self):
        self.calls.append(("catalog_rollout",))
        if self.kube:
            self.kube.deployments["catalog"]["image"] = self.catalog_image
        return {"image": "shoplite:catalog-2.3.0", "commit_annotation": "e207e70 catalog"}

    def catalog_restore(self, before):
        self.calls.append(("catalog_restore", before["image"]))
        if self.kube:
            self.kube.deployments["catalog"]["image"] = before["image"]

    def read_flags(self):
        return self.flags

    def restore(self, fix):
        self.calls.append(("restore", fix["kind"], fix.get("deployment") or fix.get("run_id")
                           or fix.get("key") or fix.get("names")))
        if fix["kind"] == "run":
            self.open = None
        return f"restored {fix['kind']}"

    def names(self) -> list[str]:
        return [c[0] for c in self.calls if c[0] != "reverted_outside"]


class Env:
    def __init__(self, tmp_path: Path):
        self.kube = FakeKube()
        self.http = FakeHttp()
        self.backend = FakeBackend()
        self.backend.kube = self.kube
        self.now = NOW
        self.state_dir = tmp_path / "console"
        self.sources = Sources(kubectl=self.kube, http_get=self.http,
                               prometheus_url=FakeHttp.PROM, api_url=FakeHttp.API, ttl_s=0,
                               clock=lambda: self.now)

    def app(self, runner=None):
        return create_app(sources=self.sources, backend=self.backend, state_dir=self.state_dir,
                          runner=runner or (lambda job: job()), allowed_hosts=("testserver",),
                          clock=lambda: self.now)

    def client(self, runner=None) -> TestClient:
        return TestClient(self.app(runner))


HEADERS = {"X-Console": "1"}


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


@pytest.fixture
def client(env):
    with env.client() as c:
        yield c


def service(status: dict, name: str) -> dict:
    return next(s for s in status["services"] if s["name"] == name)


# ----------------------------------------------------------------------------- status
def test_status_shape(client, env):
    body = client.get("/api/status").json()
    assert {"at", "services", "loadgen", "alerts", "firing_alerts", "alert_profile",
            "thresholds", "sources", "fault", "catalog_rollout", "last_cleared"} <= set(body)
    assert [s["name"] for s in body["services"]] == monitor.SERVICES
    payment = service(body, "payment")
    assert payment["version"] == "1.4.0"
    assert payment["image"] == "shoplite:payment-1.4.0"
    assert payment["commit"] == "e207e70 payment"
    assert (payment["pods_ready"], payment["pods_total"], payment["pods_desired"]) == (2, 2, 2)
    assert payment["rps"] == 5.0 and payment["error_ratio"] == 0.0
    assert payment["p95_ms"] == pytest.approx(90.0)
    assert payment["restarts_15m"] == 0
    assert payment["health"] == "ok" and payment["reasons"] == []
    assert "rps" not in service(body, "postgres")
    assert body["loadgen"] == {"replicas": 1, "ready": 1, "rps": 12.0}
    assert body["thresholds"] == {"error_ratio": 0.05, "p95_ms": 800.0}
    assert body["alert_profile"] == {"annotation": "standard", "loaded": "standard"}
    assert body["sources"] == {"kubernetes": "ok", "prometheus": "ok"}
    assert body["fault"] is None


def test_status_colours_by_alert_thresholds(client, env):
    env.http.errors = {"payment": 0.2, "order": 0.03}
    env.http.p95_s["gateway"] = 0.95
    env.http.alerts = [{"labels": {"alertname": "HighErrorRate", "service_name": "payment"},
                        "state": "firing", "activeAt": "2026-12-08T10:01:00Z"}]
    env.kube.pods["inventory"][0].update(ready=False, waiting="CrashLoopBackOff", restarts=3)
    body = client.get("/api/status").json()
    health = {s["name"]: s["health"] for s in body["services"]}
    assert health == {"gateway": "bad", "auth": "ok", "catalog": "ok", "order": "warn",
                      "payment": "bad", "inventory": "bad", "postgres": "ok"}
    assert "HighErrorRate firing" in service(body, "payment")["reasons"]
    assert body["firing_alerts"] == 1


@pytest.mark.parametrize("change, expected", [
    ({}, "ok"),
    ({"error_ratio": 0.051}, "bad"),
    ({"error_ratio": 0.05}, "warn"),  # the rule is `> 0.05`
    ({"error_ratio": 0.03}, "warn"),
    ({"error_ratio": 0.02}, "ok"),
    ({"p95_ms": 801}, "bad"),
    ({"p95_ms": 500}, "warn"),
    ({"p95_ms": 300}, "ok"),
    ({"alerts": [{"name": "LatencyP95High", "state": "pending"}]}, "warn"),
    ({"alerts": [{"name": "LatencyP95High", "state": "firing"}]}, "bad"),
    ({"pods_ready": 1}, "warn"),
    ({"pods_ready": 0}, "bad"),
    ({"waiting": ["CrashLoopBackOff"]}, "bad"),
    ({"restarts_15m": 2}, "warn"),
    ({"rps": None, "error_ratio": None, "p95_ms": None}, "unknown"),
])
def test_health(change, expected):
    svc = {"pods_desired": 2, "pods_ready": 2, "pods_total": 2, "waiting": [], "alerts": [],
           "restarts_15m": 0, "rps": 5.0, "error_ratio": 0.0, "p95_ms": 90.0, **change}
    level, _ = monitor.health(svc, {"error_ratio": 0.05, "p95_ms": 800.0}, True, True)
    assert level == expected


def test_prometheus_down_status_still_answers(client, env):
    env.http.prom_down = True
    body = client.get("/api/status").json()
    assert body["sources"]["prometheus"].startswith("down")
    assert service(body, "payment")["health"] == "unknown"
    assert service(body, "postgres")["health"] == "ok"


def test_restarts_in_last_15_min(client, env):
    client.get("/api/status")
    env.kube.pods["order"][0]["restarts"] = 2
    env.now += 60
    assert service(client.get("/api/status").json(), "order")["restarts_15m"] == 2
    env.now += 16 * 60
    client.get("/api/status")
    env.now += 5
    assert service(client.get("/api/status").json(), "order")["restarts_15m"] == 0


def order_restarts(client) -> tuple:
    order = service(client.get("/api/status").json(), "order")
    return order["restarts_15m"], order["health"], order["reasons"]


def test_old_restarts_are_not_recent_after_the_page_was_closed(client, env):
    pod = env.kube.pods["order"][0]
    pod.update(restarts=1, started="2026-12-08T09:00:00Z")
    assert order_restarts(client)[0] == 0
    env.now += 3 * 3600  # page closed; three restarts, the last one two hours ago
    pod.update(restarts=4, started="2026-12-08T11:05:00Z")
    assert order_restarts(client) == (0, "ok", [])


def test_restarts_that_cannot_be_dated_show_no_number(client, env):
    pod = env.kube.pods["order"][0]
    pod.update(restarts=1, started="2026-12-08T09:00:00Z")
    client.get("/api/status")
    env.now += 3 * 3600  # 13:05; the two newest starts are recent, the other two could be any time
    pod.update(restarts=5, started="2026-12-08T13:04:00Z",
               last={"startedAt": "2026-12-08T13:00:00Z", "finishedAt": "2026-12-08T13:03:00Z"})
    count, health, reasons = order_restarts(client)
    assert count is None
    assert health == "warn" and reasons == ["restarted in the last 15 min"]


def test_restart_dated_by_the_pod_itself(client, env):
    """First sight of a pod with 59 restarts: its own start times say one was recent."""
    pod = env.kube.pods["order"][0]
    pod.update(restarts=59, started="2026-12-08T10:03:00Z",
               last={"startedAt": "2026-12-08T04:00:00Z", "finishedAt": "2026-12-08T10:02:50Z"})
    assert order_restarts(client)[0] == 1
    # The container that ended recently had started long ago, and nothing restarted it yet.
    pod.update(waiting="CrashLoopBackOff", ready=False)
    assert order_restarts(client)[0] == 0


def test_restarts_of_a_new_pod_all_count(client, env):
    env.kube.pods["order"][0].update(restarts=3, created="2026-12-08T09:55:00Z",
                                     started="2026-12-08T10:04:00Z")
    assert order_restarts(client)[0] == 3


def test_restarts_watched_all_along_leave_the_window_one_by_one(client, env):
    pod = env.kube.pods["order"][0]
    seen = []
    for second in range(0, 25 * 60, 5):
        env.now = NOW + second
        if second in (60, 300, 540):
            pod["restarts"] += 1
        seen.append(service(client.get("/api/status").json(), "order")["restarts_15m"])
    at = lambda second: seen[second // 5]
    assert [at(55), at(60), at(300), at(540)] == [0, 1, 2, 3]
    assert [at(950), at(965), at(1205), at(1445)] == [3, 2, 1, 0]


# ----------------------------------------------------------------------------- header guard
@pytest.mark.parametrize("path", ["/api/faults/S7/inject", "/api/faults/clear",
                                  "/api/baseline/check", "/api/baseline/restore"])
@pytest.mark.parametrize("headers", [{}, {"X-Console": "0"}, {"X-Console": "yes"}])
def test_post_without_header_is_403(client, env, path, headers):
    response = client.post(path, headers=headers)
    assert response.status_code == 403
    assert env.backend.calls == []


def test_other_host_is_refused(env):
    app = create_app(sources=env.sources, backend=env.backend, state_dir=env.state_dir,
                     runner=lambda job: job(), clock=lambda: env.now)
    with TestClient(app, base_url="http://evil.example") as c:
        assert c.get("/api/status").status_code == 400


def test_console_binds_loopback_only(capsys):
    assert console_main(["--host", "0.0.0.0"]) == 2
    assert "127.0.0.1 only" in capsys.readouterr().err


# ----------------------------------------------------------------------------- faults
def test_faults_catalog(client):
    body = client.get("/api/faults").json()
    ids = [f["id"] for f in body["faults"]]
    assert ids == ["S7", "S9", "S4", "S1", "S3", "S6", "S8", "catalog-rollout"]
    for fault in body["faults"]:
        assert fault["description"] and fault["symptom"] and fault["target"]
    assert [f["id"] for f in body["faults"] if f["coexists"]] == ["catalog-rollout"]


def test_inject_then_second_fault_is_409(client, env):
    response = client.post("/api/faults/S7/inject", headers=HEADERS)
    assert response.status_code == 202
    fault = response.json()["fault"]
    assert (fault["id"], fault["phase"], fault["run_id"]) == ("S7", "active", "r-20261208-901")
    assert fault["injected_at"] == INJECTED and fault["elapsed_s"] == 300
    assert fault["expires_at"] is None
    assert env.backend.calls == [("inject", "S7", "payment", None)]
    second = client.post("/api/faults/S4/inject", headers=HEADERS)
    assert second.status_code == 409
    assert "one fault at a time" in second.json()["detail"]
    # catalog-rollout may sit next to one fault, but only once
    assert client.post("/api/faults/catalog-rollout/inject", headers=HEADERS).status_code == 202
    assert client.post("/api/faults/catalog-rollout/inject", headers=HEADERS).status_code == 409
    status = client.get("/api/status").json()
    assert status["catalog_rollout"]["phase"] == "active"
    assert status["fault"]["id"] == "S7"
    assert env.backend.names() == ["inject", "catalog_rollout"]


def test_expiring_fault_has_expiry(client, env):
    client.post("/api/faults/S1/inject", headers=HEADERS)
    fault = client.get("/api/status").json()["fault"]
    assert fault["expires_at"] == "2026-12-08T10:05:00.000Z"
    assert fault["expired"] is True and fault["expires_in_s"] == 0


def test_open_command_line_run_blocks_and_is_not_cleared_here(client, env):
    env.backend.open = {"run_id": "r-20261208-004", "scenario_id": "S4", "target": "payment",
                        "injected_at": INJECTED, "gt_path": "/repo/eval/ground_truth/x.json",
                        "befores": []}
    fault = client.get("/api/status").json()["fault"]
    assert (fault["id"], fault["source"], fault["run_id"]) == ("S4", "command line",
                                                               "r-20261208-004")
    assert client.post("/api/faults/S7/inject", headers=HEADERS).status_code == 409
    response = client.post("/api/faults/clear", headers=HEADERS)
    assert response.status_code == 409 and "command line" in response.json()["detail"]
    assert env.backend.names() == []


def test_unknown_fault_and_bad_params(client, env):
    assert client.post("/api/faults/S99/inject", headers=HEADERS).status_code == 404
    response = client.post("/api/faults/S6/inject", headers=HEADERS,
                           json={"params": {"nope": "1"}})
    assert response.status_code == 400
    assert client.get("/api/status").json()["fault"] is None
    ok = client.post("/api/faults/S6/inject", headers=HEADERS,
                     json={"params": {"payment_timeout_ms": "30"}})
    assert ok.status_code == 202
    assert env.backend.calls == [("inject", "S6", "order", {"payment_timeout_ms": "30"})]


def test_failed_injection_that_changed_nothing(client, env):
    env.backend.inject = lambda *a: (_ for _ in ()).throw(inject.InjectError("kubectl failed"))
    assert client.post("/api/faults/S7/inject", headers=HEADERS).status_code == 202
    assert client.get("/api/status").json()["fault"] is None
    events = client.get("/api/events").json()["events"]
    assert events[0]["kind"] == "inject_failed" and "kubectl failed" in events[0]["text"]


def test_failed_injection_that_changed_something_can_be_cleared(client, env):
    env.backend.fail_inject = "rollout status timed out"  # applied, then the wait failed
    client.post("/api/faults/S7/inject", headers=HEADERS)
    fault = client.get("/api/status").json()["fault"]
    assert fault["phase"] == "active" and "timed out" in fault["error"]
    assert client.post("/api/faults/clear", headers=HEADERS).status_code == 202
    assert env.backend.names() == ["inject", "clear"]


def test_clear(client, env):
    client.post("/api/faults/S7/inject", headers=HEADERS)
    response = client.post("/api/faults/clear", headers=HEADERS)
    assert response.status_code == 202
    body = response.json()
    assert body["fault"] is None
    assert body["last_cleared"]["how"] == "console clear"
    assert env.backend.names() == ["inject", "clear"]
    assert env.backend.calls[-1] == ("clear", "r-20261208-901")
    kinds = [e["kind"] for e in client.get("/api/events").json()["events"]]
    assert {"clear", "inject"} <= set(kinds)
    assert client.post("/api/faults/clear", headers=HEADERS).status_code == 409  # nothing left


def test_undo_catalog_rollout(client, env):
    client.post("/api/faults/catalog-rollout/inject", headers=HEADERS)
    response = client.post("/api/faults/clear", headers=HEADERS, json={"id": "catalog-rollout"})
    assert response.status_code == 202 and response.json()["catalog_rollout"] is None
    assert env.backend.calls[-1] == ("catalog_restore", "shoplite:catalog-2.3.0")


def test_reconcile_after_external_rollback(client, env):
    client.post("/api/faults/S7/inject", headers=HEADERS)
    assert client.get("/api/status").json()["fault"]["phase"] == "active"
    env.backend.reverted = "payment back on 1.4.0"  # RootTrace's executor rolled it back
    body = client.get("/api/status").json()
    assert body["fault"] is None
    assert body["last_cleared"]["how"] == "rollback"
    assert ("close_reverted", "r-20261208-901", "payment back on 1.4.0") in env.backend.calls
    client.get("/api/status")
    assert env.backend.names() == ["inject", "close_reverted"]  # never cleared, never rolled
    events = client.get("/api/events").json()["events"]
    assert any(e["kind"] == "clear" and "cleared by rollback" in e["text"] for e in events)


def test_reconcile_at_startup(env):
    env.state_dir.mkdir(parents=True)
    (env.state_dir / "state.json").write_text(json.dumps({"fault": {
        "id": "S7", "scenario": "S7", "target": "payment", "phase": "active",
        "run_id": "r-20261208-901", "injected_at": INJECTED, "started_at": INJECTED}}))
    env.backend.open = None  # cleared with inject.py while the console was down
    with env.client() as c:
        body = c.get("/api/faults").json()
    assert body["fault"] is None
    assert body["last_cleared"]["how"] == "outside the console"


def test_catalog_undone_outside(client, env):
    client.post("/api/faults/catalog-rollout/inject", headers=HEADERS)
    assert client.get("/api/status").json()["catalog_rollout"]["phase"] == "active"
    env.kube.deployments["catalog"]["image"] = "shoplite:catalog-2.3.0"
    assert client.get("/api/status").json()["catalog_rollout"] is None


# ----------------------------------------------------------------------------- events
def test_roottrace_down_events_still_work(client, env):
    env.http.rt_down = True
    client.post("/api/faults/S7/inject", headers=HEADERS)
    response = client.get("/api/events")
    assert response.status_code == 200
    body = response.json()
    assert body["sources"]["roottrace"] == "unreachable"
    assert [e["kind"] for e in body["events"]] == ["inject"]
    assert body["timeline"]["injected_at"] == INJECTED


def test_events_and_timeline(client, env):
    t0 = epoch(INJECTED)
    env.now = t0 - 120
    client.get("/api/status")  # first sight of the versions
    client.post("/api/faults/catalog-rollout/inject", headers=HEADERS)
    env.now = NOW
    client.post("/api/faults/S7/inject", headers=HEADERS)
    env.kube.roll("payment", "shoplite:payment-1.5.0", "2026-12-08T10:00:01Z")
    env.http.alert_ranges = [{"metric": {"alertname": "HighErrorRate", "service_name": "order",
                                         "alertstate": "firing"},
                              "values": [[t0 + 40 + 5 * i, "1"] for i in range(20)]}]
    env.http.incidents = [{"id": "INC-0007", "title": "order errors", "status": "open",
                           "alert_count": 2, "services": ["order", "gateway"],
                           "first_alert_at": "2026-12-08T10:00:38Z"},
                          {"id": "INC-0001", "title": "old", "status": "resolved",
                           "alert_count": 1, "services": ["auth"],
                           "first_alert_at": "2026-12-01T10:00:00Z"}]
    env.http.details["INC-0007"] = {"alerts": [{"received_at": "2026-12-08T10:00:52Z"},
                                               {"received_at": "2026-12-08T10:01:10Z"}]}
    body = client.get("/api/events").json()
    kinds = {e["kind"] for e in body["events"]}
    assert {"inject", "version", "alert_firing", "alert_resolved", "incident"} <= kinds
    version = next(e for e in body["events"] if e["kind"] == "version")
    assert version["text"] == "payment 1.4.0 → 1.5.0 (revision 2)"
    timeline = body["timeline"]
    assert timeline["fault"] == "S7" and timeline["incident_id"] == "INC-0007"
    assert timeline["seconds"]["inject_to_alert"] == 40
    assert timeline["seconds"]["alert_to_incident"] == 12
    assert timeline["seconds"]["inject_to_incident"] == 52
    assert timeline["catalog_at"] is not None
    assert body["events"] == sorted(body["events"], key=lambda e: e["at"], reverse=True)
    # The old incident has no detail fetched (only incidents of the last 2 h are looked up).
    assert not any(u.endswith("/INC-0001") for u in env.http.urls)


# ------------------------------------------------------- the timeline while a new run starts
def previous_run(client, env) -> None:
    """An S7 run with its alert and incident, cleared."""
    client.post("/api/faults/S7/inject", headers=HEADERS)
    t0 = epoch(INJECTED)
    env.http.alert_ranges = [alert_series(t0 + 60)]
    env.http.incidents = [incident("INC-0007", "2026-12-08T10:01:00Z")]
    env.http.details["INC-0007"] = {"alerts": [{"received_at": "2026-12-08T10:01:10Z"}]}
    client.post("/api/faults/clear", headers=HEADERS)


def alert_series(start: float) -> dict:
    return {"metric": {"alertname": "HighErrorRate", "service_name": "order",
                       "alertstate": "firing"},
            "values": [[start + 5 * i, "1"] for i in range(10)]}


def incident(ident: str, first_alert_at: str) -> dict:
    return {"id": ident, "title": "HighErrorRate on order", "status": "open", "alert_count": 1,
            "services": ["order"], "first_alert_at": first_alert_at}


def test_timeline_shows_the_new_run_while_it_is_injecting(env):
    jobs = []
    with env.client(runner=jobs.append) as client:
        client.post("/api/faults/S7/inject", headers=HEADERS)
        jobs.pop()()
        previous_run_id = client.get("/api/events").json()["timeline"]["run_id"]
        assert previous_run_id == "r-20261208-901"
        env.http.alert_ranges = [alert_series(epoch(INJECTED) + 60)]
        client.post("/api/faults/clear", headers=HEADERS)
        jobs.pop()()

        client.post("/api/faults/S6/inject", headers=HEADERS)  # the job has not started
        timeline = client.get("/api/events").json()["timeline"]
        assert timeline["fault"] == "S6"
        assert {timeline[k] for k in ("run_id", "injected_at", "first_alert_at", "first_alert",
                                      "incident_opened_at", "incident_id", "cleared_at")} == {None}
        assert set(timeline["seconds"].values()) == {None}
        # Nothing is injected yet, so there is no time since the injection either.
        assert client.get("/api/status").json()["fault"]["elapsed_s"] is None

        # inject.py made the change and now waits for the rollout: still "injecting".
        env.now += 10
        injected = "2026-12-08T10:05:04.000Z"
        env.backend.open = {"run_id": "r-20261208-902", "scenario_id": "S6", "target": "order",
                            "injected_at": injected, "gt_path": f"{CONSOLE_GT}/x.json"}
        fault = client.get("/api/status").json()["fault"]
        assert (fault["phase"], fault["injected_at"], fault["elapsed_s"]) == (
            "injecting", injected, 6)
        timeline = client.get("/api/events").json()["timeline"]
        assert (timeline["fault"], timeline["run_id"], timeline["injected_at"]) == (
            "S6", "r-20261208-902", injected)
        assert timeline["first_alert_at"] is None and timeline["cleared_at"] is None


def test_timeline_shows_a_command_line_run_instead_of_the_previous_one(client, env):
    previous_run(client, env)
    assert client.get("/api/events").json()["timeline"]["incident_id"] == "INC-0007"
    env.backend.open = {"run_id": "r-20261208-004", "scenario_id": "S4", "target": "payment",
                        "injected_at": "2026-12-08T10:04:30Z", "befores": [],
                        "gt_path": "/repo/eval/ground_truth/x.json"}
    client.get("/api/status")
    timeline = client.get("/api/events").json()["timeline"]
    assert (timeline["fault"], timeline["run_id"]) == ("S4", "r-20261208-004")
    assert timeline["first_alert_at"] is None and timeline["incident_id"] is None


def finished_run(client, env) -> float:
    """previous_run with the clear at NOW; returns when it was cleared."""
    previous_run(client, env)
    return env.now


def test_timeline_never_run(client, env):
    assert client.get("/api/events").json()["timeline"] is None
    client.post("/api/faults/catalog-rollout/inject", headers=HEADERS)  # not a fault
    assert client.get("/api/events").json()["timeline"] is None


def test_timeline_stays_while_the_fault_is_active(client, env):
    client.post("/api/faults/S7/inject", headers=HEADERS)
    env.http.alert_ranges = [alert_series(epoch(INJECTED) + 60)]
    env.now += 3 * 3600
    timeline = client.get("/api/events").json()["timeline"]
    assert timeline["run_id"] == "r-20261208-901" and timeline["cleared_at"] is None
    assert timeline["seconds"]["inject_to_alert"] == 60  # not only for the first 30 min


@pytest.mark.parametrize("since_clear", [0, 60, 10 * 60])
def test_timeline_of_a_just_cleared_run_keeps_all_its_times(client, env, since_clear):
    env.now = finished_run(client, env) + since_clear
    timeline = client.get("/api/events").json()["timeline"]
    assert timeline["run_id"] == "r-20261208-901" and timeline["incident_id"] == "INC-0007"
    assert timeline["cleared_at"] == "2026-12-08T10:05:00.000Z"
    assert timeline["seconds"] == {"catalog_to_inject": None, "inject_to_alert": 60,
                                   "alert_to_incident": 10, "inject_to_incident": 70,
                                   "incident_to_clear": 230}


def test_timeline_of_a_long_run_keeps_its_first_alert_after_the_clear(client, env):
    client.post("/api/faults/S7/inject", headers=HEADERS)
    env.http.alert_ranges = [alert_series(epoch(INJECTED) + 60)]
    env.now += 40 * 60
    client.post("/api/faults/clear", headers=HEADERS)
    env.now += 9 * 60
    assert client.get("/api/events").json()["timeline"]["seconds"]["inject_to_alert"] == 60


def test_timeline_hides_a_run_cleared_11_minutes_ago(client, env):
    env.now = finished_run(client, env) + 11 * 60
    body = client.get("/api/events").json()
    assert body["timeline"] is None
    assert {"inject", "clear"} <= {e["kind"] for e in body["events"]}  # the log keeps it
    env.backend.open = {"run_id": "r-20261208-902", "scenario_id": "S7", "target": "payment",
                        "injected_at": "2026-12-08T10:15:50Z", "befores": [],
                        "gt_path": f"{CONSOLE_GT}/r-20261208-902.json"}
    client.get("/api/status")  # a new run brings it back
    timeline = client.get("/api/events").json()["timeline"]
    assert timeline["run_id"] == "r-20261208-902" and timeline["cleared_at"] is None


# ------------------------------------------------------- when the incident was created
PROBE = {"name": "ProbeFailing", "source": "k8s", "severity": "warning",
         "received_at": "2026-12-08T10:00:17Z"}


def test_incident_time_ignores_a_warning_held_before_it_existed(client, env):
    """The recorded run: a probe warning 17 s after the injection was held; the first error
    alert opened the incident 106 s after it."""
    client.post("/api/faults/S7/inject", headers=HEADERS)
    env.http.alert_ranges = [alert_series(epoch(INJECTED) + 90)]
    env.http.incidents = [incident("INC-0030", "2026-12-08T10:00:07Z")]
    env.http.details["INC-0030"] = {"alerts": [
        PROBE, {"name": "HighErrorRate", "source": "prometheus", "severity": "critical",
                "received_at": "2026-12-08T10:01:46Z"}]}
    timeline = client.get("/api/events").json()["timeline"]
    assert timeline["incident_opened_at"] == "2026-12-08T10:01:46.000Z"
    assert timeline["incident_first_seen"] is False
    assert timeline["seconds"]["alert_to_incident"] == 16
    assert timeline["seconds"]["inject_to_incident"] == 106


def test_incident_time_falls_back_to_first_seen_and_says_so(client, env):
    client.post("/api/faults/S7/inject", headers=HEADERS)
    env.http.details_down = True
    env.now = NOW
    client.get("/api/events")  # watching, no incident yet
    env.now += 5
    env.http.incidents = [incident("INC-0030", "2026-12-08T10:00:07Z")]
    client.get("/api/events")
    env.now += 5  # it stays at the first time it was seen
    body = client.get("/api/events").json()
    assert body["timeline"]["incident_opened_at"] == "2026-12-08T10:05:05.000Z"
    assert body["timeline"]["incident_first_seen"] is True
    event = next(e for e in body["events"] if e["kind"] == "incident")
    assert "first seen" in event["text"] and "opened" not in event["text"]
    # The real time replaces it as soon as the API gives it.
    env.http.details_down = False
    env.http.details["INC-0030"] = {"alerts": [{"received_at": "2026-12-08T10:05:03Z"}]}
    timeline = client.get("/api/events").json()["timeline"]
    assert timeline["incident_opened_at"] == "2026-12-08T10:05:03.000Z"
    assert timeline["incident_first_seen"] is False


def test_incident_that_was_there_before_the_console_looked_gets_no_made_up_time(client, env):
    client.post("/api/faults/S7/inject", headers=HEADERS)
    env.http.details_down = True
    env.http.incidents = [incident("INC-0030", "2026-12-08T10:00:07Z")]
    body = client.get("/api/events").json()
    assert body["timeline"]["incident_opened_at"] is None
    event = next(e for e in body["events"] if e["kind"] == "incident")
    assert "opened" not in event["text"] and "first alert" in event["text"]


def test_no_gap_when_the_incident_came_before_the_alert(client, env):
    client.post("/api/faults/S1/inject", headers=HEADERS)  # a pod event opens it at once
    env.http.alert_ranges = [alert_series(epoch(INJECTED) + 60)]
    env.http.incidents = [incident("INC-0029", "2026-12-08T10:00:07Z")]
    env.http.details["INC-0029"] = {"alerts": [{"name": "CrashLoopBackOff", "source": "k8s",
                                                "severity": "critical",
                                                "received_at": "2026-12-08T10:00:20Z"}]}
    seconds = client.get("/api/events").json()["timeline"]["seconds"]
    assert seconds["alert_to_incident"] is None
    assert (seconds["inject_to_alert"], seconds["inject_to_incident"]) == (60, 20)


def test_incident_of_the_shown_run_keeps_its_time_hours_later(env):
    with env.client() as client:
        client.post("/api/faults/S7/inject", headers=HEADERS)
    env.now += 5 * 3600
    env.http.incidents = [incident("INC-0030", "2026-12-08T10:00:07Z")]
    env.http.details["INC-0030"] = {"alerts": [PROBE, {"received_at": "2026-12-08T10:01:46Z"}]}
    with env.client() as client:  # the console was restarted
        timeline = client.get("/api/events").json()["timeline"]
    assert timeline["incident_opened_at"] == "2026-12-08T10:01:46.000Z"


def test_rollback_shows_as_version_event(client, env):
    env.kube.roll("payment", "shoplite:payment-1.5.0", "2026-12-08T10:00:01Z")
    client.get("/api/status")
    env.kube.deployments["payment"].update(image="shoplite:payment-1.4.0", revision=3)
    old = next(rs for rs in env.kube.replicasets if rs["metadata"]["name"] == "payment-1")
    old["metadata"]["annotations"][REV] = "3"  # the old ReplicaSet is reused
    client.get("/api/status")
    texts = [e["text"] for e in client.get("/api/events").json()["events"]
             if e["kind"] == "version"]
    assert texts[0] == ("payment 1.5.0 → 1.4.0 (revision 3): an earlier ReplicaSet came "
                        "back (rollback)")


def test_series(client, env):
    body = client.get("/api/series?service=payment").json()
    assert body["step_s"] == 15 and len(body["t"]) == 41
    payment = body["services"]["payment"]
    assert list(body["services"]) == ["payment"]
    assert payment["rps"][-1] == 5.0 and payment["error_ratio"][-1] == 0.0
    assert payment["p95_ms"][-1] == pytest.approx(90.0)
    assert set(client.get("/api/series").json()["services"]) == set(monitor.HTTP_SERVICES)
    assert client.get("/api/series?service=postgres").status_code == 404


# ----------------------------------------------------------------------------- baseline
def test_baseline_check_and_restore(client, env):
    assert client.post("/api/baseline/restore", headers=HEADERS).status_code == 409  # no check
    clean = client.post("/api/baseline/check", headers=HEADERS).json()
    assert clean["clean"] is True and clean["differences"] == []
    client.post("/api/faults/S7/inject", headers=HEADERS)
    env.kube.roll("payment", "shoplite:payment-1.5.0", "2026-12-08T10:00:01Z")
    env.kube.configmaps["order-config"]["PAYMENT_TIMEOUT_MS"] = "40"
    env.kube.networkchaos = ["exp-1234abcd"]
    env.backend.flags = {"receipt_kb": 340}
    check = client.post("/api/baseline/check", headers=HEADERS).json()
    keys = {d["key"]: d for d in check["differences"]}
    assert set(keys) == {"run", "version:payment", "config:order-config:PAYMENT_TIMEOUT_MS",
                         "network", "flag:order"}
    assert keys["version:payment"]["fix"]["image"] == "shoplite:payment-1.4.0"
    assert keys["version:payment"]["fix"]["commit_annotation"] == "e207e70 payment: release"
    assert keys["config:order-config:PAYMENT_TIMEOUT_MS"]["fix"]["value"] == "1500"
    # The run's clear puts payment back; the restore re-checks and does the rest.
    env.backend.clear = None  # restore goes through backend.restore, never clear directly
    original_restore = env.backend.restore

    def restore(fix):
        if fix["kind"] == "run":
            env.kube.roll("payment", "shoplite:payment-1.4.0", "2026-12-08T10:06:00Z")
        return original_restore(fix)
    env.backend.restore = restore
    response = client.post("/api/baseline/restore", headers=HEADERS)
    assert response.status_code == 202 and response.json()["started"] is True
    done = [c for c in env.backend.calls if c[0] == "restore"]
    assert [c[1] for c in done] == ["run", "config", "chaos", "flag"]
    status = client.get("/api/status").json()
    assert status["restore"]["phase"] == "done" and status["fault"] is None
    again = client.post("/api/baseline/restore", headers=HEADERS)
    assert again.status_code == 409 and "already used" in again.json()["detail"]


def test_baseline_restore_check_expires(client, env):
    env.kube.configmaps["order-config"]["PAYMENT_TIMEOUT_MS"] = "40"
    client.post("/api/baseline/check", headers=HEADERS)
    env.now += 11 * 60
    assert client.post("/api/baseline/restore", headers=HEADERS).status_code == 409


def test_pods_not_ready_are_reported_not_restored(client, env):
    env.kube.pods["inventory"][0].update(ready=False, waiting="CrashLoopBackOff")
    check = client.post("/api/baseline/check", headers=HEADERS).json()
    [diff] = check["differences"]
    assert diff["key"] == "pods:inventory" and diff["fix"] is None
    body = client.post("/api/baseline/restore", headers=HEADERS).json()
    assert body["started"] is False and body["left"]


# ----------------------------------------------------------------------------- the real backend
def test_real_backend_is_a_dev_run_outside_eval(cluster, tmp_path, monkeypatch):
    """InjectorBackend through inject.py's own code against conftest's FakeCluster: a dev run
    in the console's folder, no capture, and a rollback is noticed without a second write."""
    runs = tmp_path / "console" / "runs"
    backend = InjectorBackend(runs)
    monkeypatch.setattr(inject, "DEFAULT_GT_DIR", tmp_path / "eval-gt")
    result = backend.inject("S7", "payment", None)
    run_id = result["run_id"]
    assert run_id.endswith("-901") and result["baseline_quiet"] is True
    truth = json.loads((runs / f"{run_id}.json").read_text())
    assert truth["notes"] == "console dev run (no capture)"
    assert truth["baseline_check"]["quiet"] is True
    assert not (tmp_path / "eval-gt").exists()
    assert backend.owns(backend.open_run())
    assert cluster.image == "shoplite:payment-1.5.0"
    assert backend.reverted_outside(backend.open_run()) is None
    patches = len(cluster.patches)

    cluster.image = "shoplite:payment-1.4.0"  # the executor's rollback
    how = backend.reverted_outside(backend.open_run())
    assert how == "payment back on 1.4.0"
    backend.close_reverted(backend.open_run(), how)
    assert backend.open_run() is None
    assert json.loads((runs / f"{run_id}.json").read_text())["cleared_at"]
    assert len(cluster.patches) == patches  # nothing written to roll it back again
    assert backend.allocate_run_id().endswith("-902")


def test_real_backend_catalog_rollout_and_clear(cluster, tmp_path):
    backend = InjectorBackend(tmp_path / "runs")
    before = backend.catalog_rollout()
    assert cluster.catalog["image"] == "shoplite:catalog-2.3.1"
    assert inject.load_state()["open"] is None  # does not take inject.py's open-run slot
    backend.catalog_restore(before)
    assert cluster.catalog["image"] == "shoplite:catalog-2.3.0"
    assert cluster.catalog["annotation"] == "e207e70 catalog: release 2.3.0"


def test_real_backend_refuses_to_clear_a_command_line_run(cluster, tmp_path):
    inject.inject("S7", "payment", gt_dir=tmp_path / "cli-gt")
    backend = InjectorBackend(tmp_path / "runs")
    assert not backend.owns(backend.open_run())
    with pytest.raises(inject.InjectError, match="not started by the console"):
        backend.clear(backend.open_run()["run_id"])


# ----------------------------------------------------------------------------- boundaries
def test_console_source_boundaries():
    for path in (CHAOS / "console").rglob("*"):
        if path.suffix not in (".py", ".html"):
            continue
        text = path.read_text()
        assert "opentelemetry" not in text, path
        assert "from app" not in text and "import app\n" not in text, path
        assert "eval/ground_truth" not in text and "ground_truth/" not in text, path
        if path.suffix == ".html":
            assert "http://" not in text.replace("http://www.w3.org/2000/svg", ""), path
            assert "https://" not in text, path


def test_fonts_are_served_and_nothing_else(client):
    html = client.get("/").text
    urls = set(re.findall(r'url\("(/fonts/[^"]+)"\)', html))
    assert len(urls) == 2
    for url in urls:
        response = client.get(url)
        assert response.status_code == 200, url
        assert response.headers["content-type"] == "font/woff2"
        assert response.content[:4] == b"wOF2"
    assert client.get("/fonts/archivo-OFL.txt").status_code == 404
    assert client.get("/fonts/..%2Findex.html").status_code == 404


def test_page_shows_hypocenter_but_keeps_the_cluster_name(client):
    html = client.get("/").text
    pattern = re.search(r"const brand = .*\.replace\(/(.+?)/g, PRODUCT\)", html).group(1)
    product = re.search(r'const PRODUCT = "(.+?)"', html).group(1)

    def brand(text):
        return re.sub(pattern, product, text)

    assert brand(catalog.BY_ID["catalog-rollout"]["symptom"]) == (
        "none: a coincidental change that Hypocenter should rule out.")
    # The real kube context: error messages must name what exists.
    assert brand('context "kind-roottrace" does not exist') == (
        'context "kind-roottrace" does not exist')
    # The old name is written nowhere on the page except in brand()'s own pattern.
    assert html.replace(pattern, "").count("RootTrace") == 0


def test_lasts_from_params():
    assert catalog.lasts_s(catalog.BY_ID["S1"], {"hold_s": "120"}) == 120
    assert catalog.lasts_s(catalog.BY_ID["S1"], None) == 300
    assert catalog.lasts_s(catalog.BY_ID["S7"], None) is None


# ----------------------------------------------------------------------------- S8 Deployment timeout
class _SyncedOrderKube(FakeKube):
    """FakeKube whose order Deployment and order-config mirror FakeCluster live state."""

    def __init__(self, cluster):
        super().__init__()
        self.cluster = cluster
        self.order_missing = False
        self.hide_order_container = False

    def _shop(self) -> dict:
        data = super()._shop()
        items = data["items"]
        idx = next(i for i, o in enumerate(items)
                   if o["kind"] == "Deployment" and o["metadata"]["name"] == "order")
        if self.order_missing:
            items.pop(idx)
            return {"items": items}
        dep = json.loads(self.cluster.kubectl("get", "deployment", "order", "-n", "shop"))
        if self.hide_order_container:
            dep["spec"]["template"]["spec"]["containers"] = [
                {"name": "helper", "image": "sidecar:1.0.0", "env": []}
            ]
        items[idx] = {
            "kind": "Deployment",
            "metadata": {"name": "order", **dep["metadata"]},
            "spec": {"replicas": self.deployments["order"]["replicas"], **dep["spec"]},
            "status": {"conditions": [{"type": "Progressing",
                                       "lastUpdateTime": "2026-12-02T14:31:03Z"}]},
        }
        return {"items": items}

    def __call__(self, *args: str) -> str:
        if args[1] == "configmaps":
            self.calls.append(args)
            if self.down:
                raise monitor.SourceDown("kubectl: connection refused")
            merged = {**self.configmaps["order-config"], **self.cluster.config}
            cfg = {**self.configmaps, "order-config": merged}
            return json.dumps({"items": [{"metadata": {"name": n}, "data": d}
                                         for n, d in cfg.items()]})
        return super().__call__(*args)


class _RealS8Env:
    def __init__(self, tmp_path: Path, cluster, monkeypatch):
        self.kube = _SyncedOrderKube(cluster)
        self.http = FakeHttp()
        self.cluster = cluster
        self.state_dir = inject.LOCAL_DIR / "console"
        self.runs_dir = self.state_dir / "runs"
        self.eval_gt = tmp_path / "eval" / "ground_truth"
        monkeypatch.setattr(inject, "EVAL_DIR", tmp_path / "eval")
        monkeypatch.setattr(inject, "DEFAULT_GT_DIR", self.eval_gt)
        self.sources = Sources(kubectl=self.kube, http_get=self.http,
                               prometheus_url=FakeHttp.PROM, api_url=FakeHttp.API, ttl_s=0,
                               clock=time.time)
        self.backend = InjectorBackend(self.runs_dir)

    def app(self):
        return create_app(sources=self.sources, backend=self.backend, state_dir=self.state_dir,
                          runner=lambda job: job(), allowed_hosts=("testserver",),
                          clock=time.time)

    def client(self) -> TestClient:
        return TestClient(self.app())


@pytest.fixture
def s8_console(tmp_path, cluster, monkeypatch):
    return _RealS8Env(tmp_path, cluster, monkeypatch)


def test_s8_catalog_entry_distinct_from_s6(client):
    faults = {f["id"]: f for f in client.get("/api/faults").json()["faults"]}
    assert "S8" in faults and "S6" in faults
    s8_meta, s6_meta = faults["S8"], faults["S6"]
    assert s8_meta["target"] == "order"
    assert s8_meta["coexists"] is False and s8_meta["lasts_s"] is None
    assert "PAYMENT_TIMEOUT_MS=40" in s8_meta["description"]
    assert "Deployment" in s8_meta["description"]
    assert "order-config" in s8_meta["description"] and "unchanged" in s8_meta["description"]
    assert s6_meta["description"] == "Set PAYMENT_TIMEOUT_MS=40 in order-config and restart order."
    assert s8_meta["title"] != s6_meta["title"] and s8_meta["description"] != s6_meta["description"]


def test_s8_confirmation_flow_ui_contract_and_param_rejection(s8_console):
    """Verify index.html uses dynamic /api/faults confirmation for all non-coexisting faults and
    cannot execute POST without clicking Inject; browser JS execution is not available here."""
    with s8_console.client() as c:
        html = c.get("/").text
        assert "/api/faults" in html
        assert "ask({ kind: \"inject\", id: f.id })" in html
        assert "Inject ${f.id} into ${f.target}?" in html
        assert "S.confirm = null" in html
        assert "`/api/faults/${encodeURIComponent(c.id)}/inject`" in html

        bad = c.post("/api/faults/S8/inject", headers=HEADERS,
                     json={"params": {"payment_timeout_ms": "30"}})
        assert bad.status_code == 400
        assert c.get("/api/status").json()["fault"] is None
        assert s8_console.cluster.patches == []


def test_s8_console_inject_updates_state_and_targets_order_deployment(s8_console):
    with s8_console.client() as c:
        res = c.post("/api/faults/S8/inject", headers=HEADERS)
        assert res.status_code == 202
        fault = res.json()["fault"]
        run_id = fault["run_id"]
        assert (fault["id"], fault["scenario"], fault["target"], fault["phase"]) == (
            "S8", "S8", "order", "active")
        assert run_id.endswith("-901")
        assert {"name": "PAYMENT_TIMEOUT_MS", "value": "40"} in s8_console.cluster.order["env"]
        assert s8_console.cluster.config["PAYMENT_TIMEOUT_MS"] == "1500"
        assert (s8_console.runs_dir / f"{run_id}.json").is_file()
        assert not s8_console.eval_gt.exists()
        events = c.get("/api/events").json()["events"]
        assert any(e["kind"] == "inject" and e["fault"] == "S8" for e in events)


def test_s8_active_fault_restrictions_and_catalog_coexistence(s8_console):
    with s8_console.client() as c:
        assert c.post("/api/faults/S8/inject", headers=HEADERS).status_code == 202
        conflict_s6 = c.post("/api/faults/S6/inject", headers=HEADERS)
        assert conflict_s6.status_code == 409
        assert "one fault at a time" in conflict_s6.json()["detail"]
        conflict_s7 = c.post("/api/faults/S7/inject", headers=HEADERS)
        assert conflict_s7.status_code == 409
        # catalog-rollout coexists with S8, only once.
        assert c.post("/api/faults/catalog-rollout/inject", headers=HEADERS).status_code == 202
        assert c.post("/api/faults/catalog-rollout/inject", headers=HEADERS).status_code == 409

        assert c.post("/api/faults/clear", headers=HEADERS).status_code == 202
        assert c.post("/api/faults/S6/inject", headers=HEADERS).status_code == 202
        conflict_s8 = c.post("/api/faults/S8/inject", headers=HEADERS)
        assert conflict_s8.status_code == 409


def test_s8_manual_clear_removes_override_and_records_timeline(s8_console):
    with s8_console.client() as c:
        run_id = c.post("/api/faults/S8/inject", headers=HEADERS).json()["fault"]["run_id"]
        clear_res = c.post("/api/faults/clear", headers=HEADERS)
        assert clear_res.status_code == 202
        body = clear_res.json()
        assert body["fault"] is None
        assert body["last_cleared"]["id"] == "S8"
        assert body["last_cleared"]["how"] == "console clear"
        assert all(e["name"] != "PAYMENT_TIMEOUT_MS" for e in s8_console.cluster.order["env"])
        assert s8_console.backend.open_run() is None
        gt = json.loads((s8_console.runs_dir / f"{run_id}.json").read_text())
        assert gt["cleared_at"]
        timeline = c.get("/api/events").json()["timeline"]
        assert timeline["fault"] == "S8" and timeline["cleared_how"] == "console clear"


def test_s8_reconcile_active_while_present_then_rollback_without_duplicate_mutation(s8_console):
    with s8_console.client() as c:
        run_id = c.post("/api/faults/S8/inject", headers=HEADERS).json()["fault"]["run_id"]
        assert s8_console.cluster.order["revision"] == 2

        # Override still present with "40": stays active across reconcile polls.
        poll1 = c.get("/api/status").json()
        assert poll1["fault"]["id"] == "S8" and poll1["fault"]["phase"] == "active"
        assert poll1["last_cleared"] is None

        # Simulate RootTrace rollback removing PAYMENT_TIMEOUT_MS and advancing revision.
        s8_console.cluster.order["env"] = [
            e for e in s8_console.cluster.order["env"] if e["name"] != "PAYMENT_TIMEOUT_MS"
        ]
        s8_console.cluster.order["revision"] += 1
        patches_before = len(s8_console.cluster.patches)
        calls_before = len(s8_console.cluster.calls)

        poll2 = c.get("/api/status").json()
        assert poll2["fault"] is None
        assert poll2["last_cleared"]["id"] == "S8"
        assert poll2["last_cleared"]["how"] == "rollback"
        assert len(s8_console.cluster.patches) == patches_before
        assert not [call for call in s8_console.cluster.calls[calls_before:]
                    if call[0] in ("patch", "rollout")]
        assert s8_console.cluster.config == {"PAYMENT_TIMEOUT_MS": "1500", "LOG_LEVEL": "INFO"}
        assert s8_console.backend.open_run() is None
        gt = json.loads((s8_console.runs_dir / f"{run_id}.json").read_text())
        assert gt["cleared_at"] and "cleared outside the injector" in gt["notes"]
        events = c.get("/api/events").json()["events"]
        assert any(e["kind"] == "clear" and e["how"] == "rollback"
                   and "cleared by rollback" in e["text"] for e in events)


def test_s8_reconcile_adopts_and_closes_rollback_after_console_restart(s8_console):
    with s8_console.client() as c:
        run_id = c.post("/api/faults/S8/inject", headers=HEADERS).json()["fault"]["run_id"]
    # Simulate console state loss on restart while inject_state.json retains open_run["befores"].
    (s8_console.state_dir / "state.json").unlink()
    s8_console.cluster.order["env"] = [
        e for e in s8_console.cluster.order["env"] if e["name"] != "PAYMENT_TIMEOUT_MS"
    ]
    s8_console.cluster.order["revision"] += 1
    patches_before = len(s8_console.cluster.patches)
    with s8_console.client() as c:
        status = c.get("/api/status").json()
    assert status["fault"] is None
    assert status["last_cleared"] == {
        "id": "S8", "run_id": run_id, "at": status["last_cleared"]["at"], "how": "rollback"}
    assert len(s8_console.cluster.patches) == patches_before
    assert s8_console.backend.open_run() is None


@pytest.mark.parametrize("changed", [
    {"name": "PAYMENT_TIMEOUT_MS", "value": "200"},
    {"name": "PAYMENT_TIMEOUT_MS", "valueFrom": {"configMapKeyRef": {"name": "other", "key": "K"}}},
])
def test_s8_reconcile_external_modification_is_not_rollback(s8_console, caplog, changed):
    with s8_console.client() as c:
        run_id = c.post("/api/faults/S8/inject", headers=HEADERS).json()["fault"]["run_id"]
        s8_console.cluster.order["env"] = [
            changed if e["name"] == "PAYMENT_TIMEOUT_MS" else e
            for e in s8_console.cluster.order["env"]
        ]
        patches_before = len(s8_console.cluster.patches)
        with caplog.at_level("WARNING", logger="console"):
            status = c.get("/api/status").json()
        assert status["fault"]["id"] == "S8" and status["fault"]["phase"] == "active"
        assert status["last_cleared"] is None
        assert len(s8_console.cluster.patches) == patches_before
        assert any("reconcile S8:" in rec.message for rec in caplog.records)
        assert {"name": "PAYMENT_TIMEOUT_MS", **{k: v for k, v in changed.items() if k != "name"}} in s8_console.cluster.order["env"]
        # Manual clear also refuses to delete the externally modified value.
        c.post("/api/faults/clear", headers=HEADERS)
        assert len(s8_console.cluster.patches) == patches_before
        after_clear = c.get("/api/status").json()
        assert after_clear["fault"]["id"] == "S8" and "clear failed" in after_clear["fault"]["error"]
        assert s8_console.backend.open_run()["run_id"] == run_id


def test_s8_reconcile_failed_deployment_read_leaves_fault_active(s8_console, caplog, monkeypatch):
    with s8_console.client() as c:
        run_id = c.post("/api/faults/S8/inject", headers=HEADERS).json()["fault"]["run_id"]
        patches_before = len(s8_console.cluster.patches)

        # Case 1: kubectl get deployment order raises InjectError.
        original = inject.kubectl
        monkeypatch.setattr(
            inject, "kubectl",
            lambda *a, **kw: (_ for _ in ()).throw(inject.InjectError("apiserver unavailable"))
            if a[:3] == ("get", "deployment", "order") else original(*a, **kw),
        )
        with caplog.at_level("WARNING", logger="console"):
            status1 = c.get("/api/status").json()
        assert status1["fault"]["id"] == "S8" and status1["fault"]["phase"] == "active"
        assert status1["last_cleared"] is None

        # Case 2: Deployment missing the expected order container.
        monkeypatch.setattr(
            inject, "kubectl",
            lambda *a, **kw: json.dumps({"metadata": {"annotations": {}},
                                         "spec": {"template": {"spec": {"containers": []}}}})
            if a[:3] == ("get", "deployment", "order") else original(*a, **kw),
        )
        status2 = c.get("/api/status").json()
        assert status2["fault"]["id"] == "S8" and status2["last_cleared"] is None
        assert len(s8_console.cluster.patches) == patches_before
        assert s8_console.backend.open_run()["run_id"] == run_id


def test_s8_repeated_reconcile_emits_no_duplicate_events_or_mutations(s8_console):
    with s8_console.client() as c:
        c.post("/api/faults/S8/inject", headers=HEADERS)
        s8_console.cluster.order["env"] = [
            e for e in s8_console.cluster.order["env"] if e["name"] != "PAYMENT_TIMEOUT_MS"
        ]
        s8_console.cluster.order["revision"] += 1
        patches_before = len(s8_console.cluster.patches)

        for _ in range(5):
            status = c.get("/api/status").json()
            assert status["fault"] is None
            assert status["last_cleared"]["how"] == "rollback"
        assert len(s8_console.cluster.patches) == patches_before
        clear_events = [e for e in c.get("/api/events").json()["events"] if e["kind"] == "clear"]
        assert len(clear_events) == 1


def test_s8_repeated_inject_after_rollback_then_manual_clear(s8_console):
    with s8_console.client() as c:
        first_id = c.post("/api/faults/S8/inject", headers=HEADERS).json()["fault"]["run_id"]
        s8_console.cluster.order["env"] = [
            e for e in s8_console.cluster.order["env"] if e["name"] != "PAYMENT_TIMEOUT_MS"
        ]
        s8_console.cluster.order["revision"] += 1
        assert c.get("/api/status").json()["fault"] is None

        second = c.post("/api/faults/S8/inject", headers=HEADERS)
        assert second.status_code == 202
        second_id = second.json()["fault"]["run_id"]
        assert second_id != first_id and second_id.endswith("-902")
        assert {"name": "PAYMENT_TIMEOUT_MS", "value": "40"} in s8_console.cluster.order["env"]

        assert c.post("/api/faults/clear", headers=HEADERS).status_code == 202
        final_status = c.get("/api/status").json()
        assert final_status["fault"] is None
        assert final_status["last_cleared"]["how"] == "console clear"
        assert all(e["name"] != "PAYMENT_TIMEOUT_MS" for e in s8_console.cluster.order["env"])
        assert s8_console.cluster.config == {"PAYMENT_TIMEOUT_MS": "1500", "LOG_LEVEL": "INFO"}
        assert s8_console.backend.open_run() is None


def test_s8_console_local_only_persistence_never_touches_eval(tmp_path, cluster, monkeypatch):
    eval_gt = tmp_path / "eval" / "ground_truth"
    monkeypatch.setattr(inject, "EVAL_DIR", tmp_path / "eval")
    monkeypatch.setattr(inject, "DEFAULT_GT_DIR", eval_gt)
    outside_runs = tmp_path / "outside-console" / "runs"

    with pytest.raises(inject.InjectError, match="local-only"):
        InjectorBackend(outside_runs).inject("S8", "order", None)
    assert not outside_runs.exists()
    assert not eval_gt.exists()

    local_runs = inject.LOCAL_DIR / "console" / "runs"
    result = InjectorBackend(local_runs).inject("S8", "order", None)
    assert (local_runs / f"{result['run_id']}.json").is_file()
    assert not eval_gt.exists()
    InjectorBackend(local_runs).clear(result["run_id"])


def test_s8_existing_s6_and_baseline_check_preserved(s8_console):
    with s8_console.client() as c:
        res = c.post("/api/faults/S6/inject", headers=HEADERS,
                     json={"params": {"payment_timeout_ms": "30"}})
        assert res.status_code == 202
        assert s8_console.cluster.config["PAYMENT_TIMEOUT_MS"] == "30"
        assert c.post("/api/faults/clear", headers=HEADERS).status_code == 202
        assert s8_console.cluster.config["PAYMENT_TIMEOUT_MS"] == "1500"
        assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is True


# ----------------------------------------------------------------------------- S8 baseline (Phase 1D)
def test_s8_catalog_wording_has_no_unverified_rate(client):
    faults = {f["id"]: f for f in client.get("/api/faults").json()["faults"]}
    s8_sym = faults["S8"]["symptom"]
    assert "half" not in s8_sym.lower()
    assert "%" not in s8_sym
    assert "payment timeout" in s8_sym.lower()
    assert "gateway 5xx" in s8_sym.lower()
    assert ("rolling back" in s8_sym.lower() or "rollback" in s8_sym.lower())
    assert "order" in s8_sym.lower()
    # S6 must remain unchanged.
    assert faults["S6"]["description"] == "Set PAYMENT_TIMEOUT_MS=40 in order-config and restart order."
    assert faults["S6"]["symptom"].startswith("about half")


def test_s8_baseline_healthy_order_deployment_is_clean(s8_console):
    with s8_console.client() as c:
        check = c.post("/api/baseline/check", headers=HEADERS).json()
        assert check["clean"] is True
        assert check["differences"] == []
        assert "DB_PASSWORD" not in json.dumps(check)
        assert "shoplite-db" not in json.dumps(check)


def test_s8_baseline_detects_leftover_override_without_open_run(s8_console):
    s8_console.cluster.order["env"].append({"name": "PAYMENT_TIMEOUT_MS", "value": "40"})
    with s8_console.client() as c:
        assert c.get("/api/status").json()["fault"] is None
        check = c.post("/api/baseline/check", headers=HEADERS).json()
        assert check["clean"] is False
        [diff] = check["differences"]
        assert diff["key"] == "env:order:PAYMENT_TIMEOUT_MS"
        assert diff["kind"] == "env"
        assert diff["service"] == "order"
        assert "order" in diff["text"] and "PAYMENT_TIMEOUT_MS" in diff["text"]
        assert "40" in diff["text"]
        assert diff["fix"] == {
            "kind": "env",
            "deployment": "order",
            "container": "order",
            "name": "PAYMENT_TIMEOUT_MS",
            "value": "40",
        }
        serialized = json.dumps(check)
        for secret in ("POD_NAME", "POD_NAMESPACE", "DB_PASSWORD", "shoplite-db"):
            assert secret not in serialized


def test_s8_baseline_restore_removes_override_waits_rollout_and_preserves_env_configmap(s8_console):
    base_env = list(s8_console.cluster.order["env"])
    base_cfg = dict(s8_console.cluster.config)
    s8_console.cluster.order["env"].append({"name": "PAYMENT_TIMEOUT_MS", "value": "40"})
    with s8_console.client() as c:
        c.post("/api/baseline/check", headers=HEADERS)
        calls_before = len(s8_console.cluster.calls)
        res = c.post("/api/baseline/restore", headers=HEADERS)
        assert res.status_code == 202 and res.json()["started"] is True

        cluster_calls = s8_console.cluster.calls[calls_before:]
        assert ("get", "deployment", "order", "-n", "shop", "-o", "json") in cluster_calls
        patch_calls = [call for call in cluster_calls if call[0] == "patch"]
        assert len(patch_calls) == 1
        assert patch_calls[0][:7] == ("patch", "deployment", "order", "-n", "shop", "--type", "strategic")
        payload = json.loads(patch_calls[0][patch_calls[0].index("-p") + 1])
        assert payload == {"spec": {"template": {"spec": {"containers": [{
            "name": "order",
            "env": [{"name": "PAYMENT_TIMEOUT_MS", "$patch": "delete"}],
        }]}}}}
        assert ("rollout", "status", "deployment/order", "-n", "shop", "--timeout=300s") in cluster_calls
        assert not [call for call in cluster_calls if "configmap" in call]

        assert s8_console.cluster.order["env"] == base_env
        assert s8_console.cluster.order["envFrom"] == [{"configMapRef": {"name": "order-config"}}]
        assert s8_console.cluster.order["image"] == "shoplite:order-2.0.1"
        assert s8_console.cluster.order["annotation"] == "e207e70 order: release 2.0.1"
        assert s8_console.cluster.config == base_cfg

        status = c.get("/api/status").json()
        assert status["restore"]["phase"] == "done"
        assert status["restore"]["failed"] == []
        assert status["restore"]["done"]
        assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is True


def test_s8_baseline_multi_container_targets_named_order_container_only(s8_console):
    sidecar = {"name": "helper", "image": "sidecar:1.0.0",
               "env": [{"name": "PAYMENT_TIMEOUT_MS", "value": "40"},
                       {"name": "KEEP", "value": "1"}]}
    s8_console.cluster.order["extra_containers"] = [sidecar]
    # Make sidecar index 0 and order index 1 inside kube shop_objects() and FakeCluster.
    original_kube = s8_console.kube._shop

    def sidecar_first():
        shop = original_kube()
        dep = next(o for o in shop["items"]
                   if o["kind"] == "Deployment" and o["metadata"]["name"] == "order")
        dep["spec"]["template"]["spec"]["containers"].reverse()
        return shop

    s8_console.kube._shop = sidecar_first
    with s8_console.client() as c:
        # Sidecar has PAYMENT_TIMEOUT_MS=40, order does not -> baseline is healthy.
        healthy = c.post("/api/baseline/check", headers=HEADERS).json()
        assert healthy["clean"] is True

        # Now order (at index 1) gets PAYMENT_TIMEOUT_MS=40 -> detected & restored without touching sidecar.
        s8_console.cluster.order["env"].append({"name": "PAYMENT_TIMEOUT_MS", "value": "40"})
        chk = c.post("/api/baseline/check", headers=HEADERS).json()
        assert chk["clean"] is False
        assert [d["key"] for d in chk["differences"]] == ["env:order:PAYMENT_TIMEOUT_MS"]
        assert c.post("/api/baseline/restore", headers=HEADERS).json()["started"] is True
        assert s8_console.cluster.order["extra_containers"] == [sidecar]
        assert all(e["name"] != "PAYMENT_TIMEOUT_MS" for e in s8_console.cluster.order["env"])
        assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is True


def test_s8_baseline_check_and_restore_idempotent(s8_console):
    s8_console.cluster.order["env"].append({"name": "PAYMENT_TIMEOUT_MS", "value": "40"})
    with s8_console.client() as c:
        first = c.post("/api/baseline/check", headers=HEADERS).json()
        second = c.post("/api/baseline/check", headers=HEADERS).json()
        assert first["differences"] == second["differences"]
        assert s8_console.cluster.patches == []

        assert c.post("/api/baseline/restore", headers=HEADERS).json()["started"] is True
        patches_after = len(s8_console.cluster.patches)
        calls_after = len(s8_console.cluster.calls)

        clean = c.post("/api/baseline/check", headers=HEADERS).json()
        assert clean["clean"] is True
        again = c.post("/api/baseline/restore", headers=HEADERS).json()
        assert again == {"started": False, "fixes": [], "left": []}
        assert len(s8_console.cluster.patches) == patches_after
        assert not [call for call in s8_console.cluster.calls[calls_after:]
                    if call[0] in ("patch", "rollout")]


def test_s8_baseline_restore_when_override_already_removed_is_noop(s8_console):
    s8_console.cluster.order["env"].append({"name": "PAYMENT_TIMEOUT_MS", "value": "40"})
    with s8_console.client() as c:
        chk = c.post("/api/baseline/check", headers=HEADERS).json()
        assert chk["differences"][0]["fix"]["kind"] == "env"
        # External actor removes the override before restore runs.
        s8_console.cluster.order["env"] = [
            e for e in s8_console.cluster.order["env"] if e["name"] != "PAYMENT_TIMEOUT_MS"
        ]
        patches_before = len(s8_console.cluster.patches)
        calls_before = len(s8_console.cluster.calls)

        res = c.post("/api/baseline/restore", headers=HEADERS)
        assert res.status_code == 202 and res.json()["started"] is True
        assert len(s8_console.cluster.patches) == patches_before
        assert not [call for call in s8_console.cluster.calls[calls_before:]
                    if call[0] in ("patch", "rollout")]
        status = c.get("/api/status").json()
        assert status["restore"]["phase"] == "done" and status["restore"]["failed"] == []
        assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is True


@pytest.mark.parametrize("other_entry", [
    {"name": "PAYMENT_TIMEOUT_MS", "value": "200"},
    {"name": "PAYMENT_TIMEOUT_MS",
     "valueFrom": {"secretKeyRef": {"name": "ext-secret", "key": "pw-key"}}},
])
def test_s8_baseline_external_value_or_valuefrom_not_deleted(s8_console, other_entry):
    # Case 1: Present at Check baseline -> reported non-restorable (fix is None), never leaks secrets.
    s8_console.cluster.order["env"].append(other_entry)
    with s8_console.client() as c:
        chk = c.post("/api/baseline/check", headers=HEADERS).json()
        assert chk["clean"] is False
        [diff] = chk["differences"]
        assert diff["key"] == "env:order:PAYMENT_TIMEOUT_MS"
        assert diff["kind"] == "env" and diff["fix"] is None
        assert "ext-secret" not in json.dumps(chk) and "pw-key" not in json.dumps(chk)
        rest = c.post("/api/baseline/restore", headers=HEADERS).json()
        assert rest["started"] is False and rest["left"] == [diff["text"]]
        assert s8_console.cluster.patches == []

    # Case 2: Changed from "40" to external value/valueFrom BETWEEN check and restore -> refused.
    s8_console.cluster.order["env"] = [
        e for e in s8_console.cluster.order["env"] if e["name"] != "PAYMENT_TIMEOUT_MS"
    ] + [{"name": "PAYMENT_TIMEOUT_MS", "value": "40"}]
    with s8_console.client() as c:
        assert c.post("/api/baseline/check", headers=HEADERS).json()["differences"][0]["fix"]["kind"] == "env"
        s8_console.cluster.order["env"] = [
            other_entry if e["name"] == "PAYMENT_TIMEOUT_MS" else e
            for e in s8_console.cluster.order["env"]
        ]
        c.post("/api/baseline/restore", headers=HEADERS)
        assert s8_console.cluster.patches == []
        status = c.get("/api/status").json()
        assert status["restore"]["phase"] == "failed"
        assert any("modified externally" in f for f in status["restore"]["failed"])
        assert other_entry in s8_console.cluster.order["env"]


def test_s8_baseline_missing_resources_and_failed_reads(s8_console):
    with s8_console.client() as c:
        # 1. Kubernetes read down.
        s8_console.kube.down = True
        down = c.post("/api/baseline/check", headers=HEADERS).json()
        assert down["clean"] is False
        assert any(d["kind"] == "unchecked" and d["fix"] is None for d in down["differences"])
        assert c.post("/api/baseline/restore", headers=HEADERS).json()["started"] is False

        # 2. Deployment/order missing.
        s8_console.kube.down = False
        s8_console.kube.order_missing = True
        missing_dep = c.post("/api/baseline/check", headers=HEADERS).json()
        assert missing_dep["clean"] is False
        assert any(d["key"] == "missing:order" and d["fix"] is None for d in missing_dep["differences"])

        # 3. Deployment/order present without order container.
        s8_console.kube.order_missing = False
        s8_console.kube.hide_order_container = True
        missing_ctr = c.post("/api/baseline/check", headers=HEADERS).json()
        assert missing_ctr["clean"] is False
        assert any(d["key"] == "missing:order:order" and d["fix"] is None
                   for d in missing_ctr["differences"])
        assert c.post("/api/baseline/restore", headers=HEADERS).json()["started"] is False
        assert s8_console.cluster.patches == []

        # 4. order container disappears between check and restore.
        s8_console.kube.hide_order_container = False
        s8_console.cluster.order["env"].append({"name": "PAYMENT_TIMEOUT_MS", "value": "40"})
        assert c.post("/api/baseline/check", headers=HEADERS).json()["differences"][0]["fix"]["kind"] == "env"
        original_kubectl = inject.kubectl
        try:
            inject.kubectl = (lambda *a, **kw:
                              json.dumps({"metadata": {"annotations": {}},
                                          "spec": {"template": {"spec": {"containers": []}}}})
                              if a[:3] == ("get", "deployment", "order")
                              else original_kubectl(*a, **kw))
            c.post("/api/baseline/restore", headers=HEADERS)
        finally:
            inject.kubectl = original_kubectl
        status = c.get("/api/status").json()
        assert status["restore"]["phase"] == "failed"
        assert status["restore"]["failed"]
        assert s8_console.cluster.patches == []


def test_s8_baseline_restore_rollout_failure_preserves_recoverability(s8_console, monkeypatch):
    s8_console.cluster.order["env"].append({"name": "PAYMENT_TIMEOUT_MS", "value": "40"})
    with s8_console.client() as c:
        c.post("/api/baseline/check", headers=HEADERS)
        s8_console.cluster.fail_rollout = True
        c.post("/api/baseline/restore", headers=HEADERS)
        status = c.get("/api/status").json()
        assert status["restore"]["phase"] == "failed"
        assert any("rollout status failed" in f for f in status["restore"]["failed"])
        events = c.get("/api/events").json()["events"]
        assert any(e["kind"] == "restore" and "FAILED" in e["text"] for e in events)

        # Recover: restore once cluster rollout recovers (re-plant override if patch didn't land).
        s8_console.cluster.fail_rollout = False
        if all(e["name"] != "PAYMENT_TIMEOUT_MS" for e in s8_console.cluster.order["env"]):
            assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is True
        else:
            c.post("/api/baseline/check", headers=HEADERS)
            assert c.post("/api/baseline/restore", headers=HEADERS).json()["started"] is True
            assert c.get("/api/status").json()["restore"]["phase"] == "done"
            assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is True


def test_s8_existing_baseline_checks_and_restores_unaffected(s8_console):
    s8_console.kube.roll("payment", "shoplite:payment-1.5.0", "2026-12-08T10:00:01Z")
    s8_console.cluster.image = "shoplite:payment-1.5.0"
    s8_console.cluster.annotation = "a1b2c3d payment: bad release"
    s8_console.cluster.config["PAYMENT_TIMEOUT_MS"] = "40"
    s8_console.cluster.order["env"].append({"name": "PAYMENT_TIMEOUT_MS", "value": "40"})
    s8_console.kube.networkchaos = ["exp-1234abcd"]
    s8_console.cluster.chaos["exp-1234abcd"] = {}
    with s8_console.client() as c:
        chk = c.post("/api/baseline/check", headers=HEADERS).json()
        keys = {d["key"] for d in chk["differences"]}
        assert keys == {
            "version:payment",
            "config:order-config:PAYMENT_TIMEOUT_MS",
            "env:order:PAYMENT_TIMEOUT_MS",
            "network",
        }
        assert c.post("/api/baseline/restore", headers=HEADERS).json()["started"] is True
        s8_console.kube.deployments["payment"]["image"] = "shoplite:payment-1.4.0"
        s8_console.kube.networkchaos = []
        status = c.get("/api/status").json()
        assert status["restore"]["phase"] == "done"
        assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is True


def test_s8_full_lifecycle_regressions(s8_console):
    with s8_console.client() as c:
        # Lifecycle 1a: Healthy -> S8 inject -> manual clear -> Healthy.
        assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is True
        assert c.post("/api/faults/S8/inject", headers=HEADERS).status_code == 202
        mid = c.post("/api/baseline/check", headers=HEADERS).json()
        assert {d["key"] for d in mid["differences"]} == {"run", "env:order:PAYMENT_TIMEOUT_MS"}
        assert c.post("/api/faults/clear", headers=HEADERS).status_code == 202
        assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is True

        # Lifecycle 1b: Healthy -> S8 inject -> simulated external rollback -> reconcile -> Healthy.
        assert c.post("/api/faults/S8/inject", headers=HEADERS).status_code == 202
        s8_console.cluster.order["env"] = [
            e for e in s8_console.cluster.order["env"] if e["name"] != "PAYMENT_TIMEOUT_MS"
        ]
        s8_console.cluster.order["revision"] += 1
        assert c.get("/api/status").json()["last_cleared"]["how"] == "rollback"
        assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is True

        # Lifecycle 2: Leftover override without active run -> Check -> Restore -> Healthy.
        s8_console.cluster.order["env"].append({"name": "PAYMENT_TIMEOUT_MS", "value": "40"})
        assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is False
        assert c.post("/api/baseline/restore", headers=HEADERS).json()["started"] is True
        assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is True


def test_s8_baseline_local_only_no_eval_writes_or_db_access(s8_console):
    s8_console.cluster.order["env"].append({"name": "PAYMENT_TIMEOUT_MS", "value": "40"})
    with s8_console.client() as c:
        assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is False
        rest = c.post("/api/baseline/restore", headers=HEADERS).json()
        assert rest["started"] is True
        assert c.post("/api/baseline/check", headers=HEADERS).json()["clean"] is True
    assert not s8_console.eval_gt.exists()
    assert not s8_console.runs_dir.exists()
    assert inject.load_state() == {"open": None}
    assert s8_console.http.urls == []


def test_s8_baseline_ui_renders_arbitrary_diffs_dynamically(s8_console):
    """Verify index.html renders baseline diffs by .kind/.text/.fix without filtering out 'env'."""
    with s8_console.client() as c:
        html = c.get("/").text
        assert "chk.differences.map" in html
        assert "chk.differences" in html and "d.kind" in html
        assert 'd.fix ? "restore puts back" : "left as is"' in html
        assert 'ask({ kind: "restore" })' in html


def test_s8_reconcile_after_failed_clear_rollout_does_not_misclassify_rollback(s8_console):
    with s8_console.client() as c:
        run_id = c.post("/api/faults/S8/inject", headers=HEADERS).json()["fault"]["run_id"]
        s8_console.cluster.fail_rollout = True
        c.post("/api/faults/clear", headers=HEADERS)
        status1 = c.get("/api/status").json()
        assert status1["fault"] is not None
        assert status1["fault"]["id"] == "S8" and status1["fault"]["run_id"] == run_id
        assert status1["last_cleared"] is None
        assert s8_console.backend.open_run()["run_id"] == run_id

        s8_console.cluster.fail_rollout = False
        c.post("/api/faults/clear", headers=HEADERS)
        status2 = c.get("/api/status").json()
        assert status2["fault"] is None
        assert status2["last_cleared"]["how"] == "console clear"
