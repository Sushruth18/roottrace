"""Fixtures: a fake cluster behind inject.kubectl, a fake Prometheus/Jaeger behind
inject.http_get_json (quiet unless a test says otherwise), and state/ground truth in tmp_path."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import inject


class FakeCluster:
    """Just enough of kubectl for inject.py: one deployment (get / patch / rollout), one
    ConfigMap (get / merge patch) and Chaos Mesh objects (list / get / create from stdin /
    delete).

    Like Chaos Mesh, creating a NetworkChaos writes a PodNetworkChaos with actions per selected
    pod in shop (two payment pods), and deleting it empties their specs and leaves them, plus
    an empty one for an order pod (seen on the cluster on 2026-12-05)."""

    def __init__(self):
        self.calls: list[tuple[str, ...]] = []
        self.image = "shoplite:payment-1.4.0"
        self.annotation = "e207e70 payment: release 1.4.0"
        self.revision = 1
        self.fail_rollout = False
        self.config = {"PAYMENT_TIMEOUT_MS": "1500", "LOG_LEVEL": "INFO"}
        self.restarts = 0
        self.chaos: dict[str, dict] = {}  # name -> object, all in one namespace
        self.pnc: dict[str, dict] = {}  # PodNetworkChaos in shop: name -> object
        self.writes_pnc = True  # False: Chaos Mesh writes no PodNetworkChaos
        self.chaos_injects = True  # False: Chaos Mesh never reports AllInjected
        self.stdin: list[str] = []

    @staticmethod
    def pnc_object(name: str, spec: dict) -> dict:
        return {"apiVersion": "chaos-mesh.org/v1alpha1", "kind": "PodNetworkChaos",
                "metadata": {"name": name, "namespace": "shop"}, "spec": spec}

    def _chaos(self, args: tuple[str, ...], stdin: str | None) -> str:
        if args[:3] == ("create", "-f", "-"):
            obj = json.loads(stdin)
            name = obj["metadata"]["name"]
            if name in self.chaos:
                raise inject.InjectError(f"kubectl create failed: {name} already exists")
            status = "True" if self.chaos_injects else "False"
            obj["status"] = {"conditions": [{"type": "AllInjected", "status": status}]}
            self.chaos[name] = obj
            if self.writes_pnc:
                for pod in ("payment-a", "payment-b"):
                    self.pnc[pod] = self.pnc_object(pod, {
                        "ipsets": [{"name": "t-1", "cidrs": ["10.244.0.9/32"]}],
                        "tcs": [{"type": "netem", "ipset": "t-1", "device": "eth0"}]})
            return f"created {name}"
        store = self.pnc if args[1] == inject.POD_NETWORK_CHAOS else self.chaos
        if args[0] == "delete":
            gone = store.pop(args[2], None)
            if gone is not None and store is self.chaos and self.writes_pnc:
                for pod in ("payment-a", "payment-b"):  # its own; others keep theirs
                    if pod in self.pnc:
                        self.pnc[pod]["spec"] = {}
                self.pnc["order-a"] = self.pnc_object("order-a", {})
            return ""
        if args[0] == "get" and args[2] == "-n":  # list
            return json.dumps({"items": list(store.values())})
        if args[0] == "get":
            obj = store.get(args[2])
            return json.dumps(obj) if obj else ""
        raise AssertionError(f"unexpected kubectl call {args}")

    def kubectl(self, *args: str, stdin: str | None = None) -> str:
        self.calls.append(args)
        if stdin is not None:
            self.stdin.append(stdin)
        if args[0] == "create" or (len(args) > 1 and "chaos-mesh.org" in args[1]):
            return self._chaos(args, stdin)
        if args[:2] == ("get", "configmap"):
            return json.dumps({"data": dict(self.config)})
        if args[:2] == ("patch", "configmap"):
            for key, value in json.loads(args[args.index("-p") + 1])["data"].items():
                if value is None:
                    self.config.pop(key, None)
                else:
                    self.config[key] = value
            return ""
        if args[:2] == ("rollout", "restart"):
            self.restarts += 1
            self.revision += 1
            return ""
        if args[0] == "get":
            return json.dumps({
                "metadata": {"annotations": {"deployment.kubernetes.io/revision": str(self.revision)}},
                "spec": {"template": {
                    "metadata": {"annotations": {"roottrace.io/commit": self.annotation}},
                    "spec": {"containers": [{"name": "payment", "image": self.image}]},
                }},
            })
        if args[0] == "patch":
            patch = json.loads(args[args.index("-p") + 1])
            template = patch["spec"]["template"]
            self.image = template["spec"]["containers"][0]["image"]
            self.annotation = template["metadata"]["annotations"]["roottrace.io/commit"]
            self.revision += 1
            return ""
        if args[0] == "rollout":
            if self.fail_rollout:
                raise inject.InjectError("kubectl rollout status failed: timed out")
            return ""
        raise AssertionError(f"unexpected kubectl call {args}")

    @property
    def patches(self) -> list[tuple[str, ...]]:
        return [call for call in self.calls if call[0] == "patch"]


class FakeTelemetry:
    """Prometheus and Jaeger as the quiet-baseline check asks them: query_range on the 5xx
    counters and on ALERTS, an instant query for the services, Jaeger's v3 trace search.

    Quiet by default. `counters`, `alerts` and `traces` hold what a test plants; `down` names
    stores that do not answer."""

    SERVICES = ("auth", "catalog", "gateway", "inventory", "order", "payment")

    def __init__(self):
        self.counters: list[dict] = []  # Prometheus matrix series
        self.alerts: list[dict] = []
        self.traces: dict[str, dict] = {}  # service -> Jaeger v3 body
        self.down: set[str] = set()  # "prometheus", "jaeger"
        self.requests: list[tuple[str, dict]] = []

    @staticmethod
    def ok(result) -> tuple[int, dict]:
        return 200, {"status": "success", "data": {"resultType": "matrix", "result": result}}

    def __call__(self, url: str, params: dict) -> tuple[int, object]:
        self.requests.append((url, dict(params)))
        if url.startswith(inject.PROMETHEUS_URL):
            if "prometheus" in self.down:
                raise inject.urllib.error.URLError("connection refused")
            query = params["query"]
            if url.endswith("/api/v1/query"):
                return self.ok([{"metric": {"service_name": s}, "value": [params["time"], "3"]}
                                for s in self.SERVICES])
            if query.startswith("ALERTS"):
                return self.ok(self.alerts)
            return self.ok(self.counters)
        if url.startswith(inject.JAEGER_URL):
            if "jaeger" in self.down:
                raise TimeoutError("timed out")
            body = self.traces.get(params["query.service_name"])
            if body is None:
                return 404, {"error": {"httpCode": 404, "message": "No traces found"}}
            return 200, body
        raise AssertionError(f"unexpected GET {url}")


@pytest.fixture(autouse=True)
def no_subprocess(monkeypatch):
    """No test starts kubectl or the backend's capture for real; `capturer` replaces this."""

    def refuse(command, **kwargs):
        raise AssertionError(f"a test started a real subprocess: {command}")

    monkeypatch.setattr(inject.subprocess, "run", refuse)


@pytest.fixture(autouse=True)
def telemetry(monkeypatch):
    """No test reaches a real Prometheus or Jaeger."""
    fake = FakeTelemetry()
    monkeypatch.setattr(inject, "http_get_json", fake)
    return fake


@pytest.fixture
def cluster(monkeypatch, tmp_path):
    fake = FakeCluster()
    monkeypatch.setattr(inject, "kubectl", fake.kubectl)
    monkeypatch.setattr(inject, "ensure_context", lambda: None)
    monkeypatch.setattr(inject, "LOCAL_DIR", tmp_path / "local")
    monkeypatch.setattr(inject, "STATE_FILE", tmp_path / "local" / "inject_state.json")
    return fake


@pytest.fixture
def gt_dir(tmp_path):
    return tmp_path / "gt"
