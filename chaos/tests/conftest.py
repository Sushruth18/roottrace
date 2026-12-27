"""Fixtures: a fake cluster behind inject.kubectl, a fake Prometheus/Jaeger behind
inject.http_get_json (quiet unless a test says otherwise), and state/ground truth in tmp_path."""

import copy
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
        # ns observability: the rules ConfigMap Prometheus mounts, and its profile annotation.
        self.profile_annotation: str | None = "standard"
        self.image = "shoplite:payment-1.4.0"
        self.annotation = "e207e70 payment: release 1.4.0"
        self.revision = 1
        self.fail_rollout = False
        # The catalog deployment, next to the payment one above (C2).
        self.catalog = {"image": "shoplite:catalog-2.3.0",
                        "annotation": "e207e70 catalog: release 2.3.0", "revision": 1}
        self.order = {
            "image": "shoplite:order-2.0.1",
            "annotation": "e207e70 order: release 2.0.1",
            "revision": 1,
            "envFrom": [{"configMapRef": {"name": "order-config"}}],
            "env": [
                {"name": "POD_NAME", "valueFrom": {"fieldRef": {"fieldPath": "metadata.name"}}},
                {"name": "POD_NAMESPACE", "valueFrom": {"fieldRef": {"fieldPath": "metadata.namespace"}}},
                {"name": "DB_PASSWORD", "valueFrom": {"secretKeyRef": {"name": "shoplite-db", "key": "order"}}},
            ],
            "extra_containers": [],
        }
        self.config = {"PAYMENT_TIMEOUT_MS": "1500", "LOG_LEVEL": "INFO"}
        self.restarts = 0
        self.chaos: dict[str, dict] = {}  # name -> object, all in one namespace
        self.pnc: dict[str, dict] = {}  # PodNetworkChaos in shop: name -> object
        self.writes_pnc = True  # False: Chaos Mesh writes no PodNetworkChaos
        self.chaos_injects = True  # False: Chaos Mesh never reports AllInjected
        self.stdin: list[str] = []
        # Pods (one per app) and their loopback admin servers, reached with kubectl exec.
        self.pods: dict[str, dict] = {app: self.pod_status(app) for app in ("inventory", "order")}
        self.admin: dict[str, dict] = {"order": {"receipt_kb": 0, "receipt_hold_s": 600},
                                       "inventory": {"query_delay_s": 0.0}}
        self.down_polls = 3  # after an exit: pod listings until the container is Ready again
        self._down_left = 0
        self.exec_failures = 0  # the next n kubectl exec calls fail (container restarting)
        self.exits_without_answer = False  # the process goes before kubectl reads the answer
        self.never_restarts = False  # an admin call that should end the process does not
        self.execs: list[tuple[str, str, str, str]] = []  # (pod, method, path, body)

    @staticmethod
    def pod_status(app: str, restarts: int = 0, ready: bool = True, waiting: str | None = None,
                   last: dict | None = None) -> dict:
        return {"metadata": {"name": f"{app}-7d4b9c-x1", "labels": {"app": app}},
                "status": {"containerStatuses": [{
                    "name": app, "ready": ready, "restartCount": restarts,
                    "state": {"waiting": {"reason": waiting}} if waiting else {"running": {}},
                    "lastState": {"terminated": last} if last else {}}]}}

    def _pod_list(self, app: str) -> str:
        pod = self.pods.get(app)
        if pod is not None and not pod["status"]["containerStatuses"][0]["ready"]:
            self._down_left -= 1
            if self._down_left <= 0:
                status = pod["status"]["containerStatuses"][0]
                status.update(ready=True, state={"running": {}})
        return json.dumps({"items": [pod] if pod else []})

    def _exit(self, app: str) -> None:
        status = self.pods[app]["status"]["containerStatuses"][0]
        status.update(ready=False, restartCount=status["restartCount"] + 1,
                      state={"waiting": {"reason": "CrashLoopBackOff"}},
                      lastState={"terminated": {"reason": "Error", "exitCode": 1,
                                                "finishedAt": "2026-12-05T19:00:00Z"}})
        self._down_left = self.down_polls

    def _exec(self, args: tuple[str, ...]) -> str:
        pod, method, path, body = args[3], args[-3], args[-2], args[-1]
        app = pod.split("-")[0]
        self.execs.append((pod, method, path, body))
        assert args[4:9] == ("-c", app, "--", "python", "-c")
        if self.exec_failures:
            self.exec_failures -= 1
            raise inject.InjectError("kubectl exec -n shop failed: container not found")
        if not self.pods[app]["status"]["containerStatuses"][0]["ready"]:
            raise inject.InjectError("kubectl exec -n shop failed: container not running")
        state = self.admin[app]
        if (method, path) == ("GET", "/state"):
            return f"200\n{json.dumps(state)}\n"
        if (method, path) == ("DELETE", "/state"):
            self.admin[app] = {key: type(v)() if key != "receipt_hold_s" else 600
                               for key, v in state.items()}
            return f"200\n{json.dumps(self.admin[app])}\n"
        if (method, path) == ("POST", "/state"):
            update = json.loads(body)
            if set(update) - set(state):
                return '422\n{"detail": "extra"}\n'
            state.update(update)
            return f"200\n{json.dumps(state)}\n"
        if (method, path) == ("POST", "/index/reload") and app == "inventory":
            hold_s = json.loads(body or "{}").get("hold_s", 300)
            if not self.never_restarts:
                self._exit(app)
            if self.exits_without_answer:
                raise inject.InjectError("kubectl exec -n shop failed: exit code 137")
            return f'202\n{{"hold_s": {hold_s}}}\n'
        return '404\n{"detail": "Not Found"}\n'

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
        if args[:3] == ("get", "deployment", "prometheus"):
            return json.dumps({"spec": {"template": {"spec": {"volumes": [
                {"name": "rules", "configMap": {"name": "prometheus-rules-abc"}}]}}}})
        if args[:3] == ("get", "configmap", "prometheus-rules-abc"):
            annotation = self.profile_annotation
            return json.dumps({"metadata": {"annotations": {
                "roottrace.io/alert-profile": annotation} if annotation else {}}})
        if args[0] == "exec":
            return self._exec(args)
        if args[:2] == ("get", "pods"):
            return self._pod_list(args[args.index("-l") + 1].removeprefix("app="))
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
            if len(args) > 2 and args[2] == "deployment/order":
                self.order["revision"] += 1
            return ""
        if args[:3] == ("get", "deployment", "order"):
            containers = [
                {
                    "name": "order",
                    "image": self.order["image"],
                    "envFrom": copy.deepcopy(self.order["envFrom"]),
                    "env": copy.deepcopy(self.order["env"]),
                },
                *copy.deepcopy(self.order["extra_containers"]),
            ]
            return json.dumps({
                "metadata": {
                    "name": "order",
                    "annotations": {
                        "deployment.kubernetes.io/revision": str(self.order["revision"]),
                    },
                },
                "spec": {"template": {
                    "metadata": {"annotations": {
                        "roottrace.io/commit": self.order["annotation"],
                    }},
                    "spec": {"containers": containers},
                }},
            })
        if args[:3] == ("patch", "deployment", "order"):
            assert args[args.index("--type") + 1] == "strategic"
            template = json.loads(args[args.index("-p") + 1])["spec"]["template"]
            notes = (template.get("metadata") or {}).get("annotations") or {}
            if "roottrace.io/commit" in notes:
                self.order["annotation"] = notes["roottrace.io/commit"]
            for c_patch in (template.get("spec") or {}).get("containers") or []:
                if c_patch.get("name") != "order":
                    continue
                if "image" in c_patch:
                    self.order["image"] = c_patch["image"]
                if "envFrom" in c_patch:
                    self.order["envFrom"] = copy.deepcopy(c_patch["envFrom"])
                for entry in c_patch.get("env") or []:
                    env_list = self.order["env"]
                    idx = next((i for i, e in enumerate(env_list) if e["name"] == entry["name"]), None)
                    if entry.get("$patch") == "delete":
                        if idx is not None:
                            env_list.pop(idx)
                    elif idx is not None:
                        env_list[idx] = copy.deepcopy(entry)
                    else:
                        env_list.append(copy.deepcopy(entry))
            self.order["revision"] += 1
            return ""
        if args[:3] == ("get", "deployment", "catalog"):
            return json.dumps({
                "metadata": {"annotations": {
                    "deployment.kubernetes.io/revision": str(self.catalog["revision"])}},
                "spec": {"template": {
                    "metadata": {"annotations": {
                        "roottrace.io/commit": self.catalog["annotation"]}},
                    "spec": {"containers": [{"name": "catalog", "image": self.catalog["image"]}]},
                }},
            })
        if args[:3] == ("patch", "deployment", "catalog"):
            template = json.loads(args[args.index("-p") + 1])["spec"]["template"]
            self.catalog = {
                "image": template["spec"]["containers"][0]["image"],
                "annotation": template["metadata"]["annotations"]["roottrace.io/commit"],
                "revision": self.catalog["revision"] + 1}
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


def rules_body(timings: dict) -> dict:
    """GET /api/v1/rules for {alert: (for seconds, interval seconds)}, one group per alert."""
    return {"status": "success", "data": {"groups": [
        {"interval": every, "rules": [{"type": "alerting", "name": name, "duration": wait}]}
        for name, (wait, every) in timings.items()]}}


class FakeTelemetry:
    """Prometheus and Jaeger as the quiet-baseline check asks them: query_range on the 5xx
    counters and on ALERTS, an instant query for the services, Jaeger's v3 trace search.

    It also answers /api/v1/rules with the timings of `profile` (what Prometheus has loaded).

    Quiet by default. `counters`, `alerts` and `traces` hold what a test plants; `down` names
    stores that do not answer ("rules": only /api/v1/rules)."""

    SERVICES = ("auth", "catalog", "gateway", "inventory", "order", "payment")

    def __init__(self):
        self.counters: list[dict] = []  # Prometheus matrix series
        self.alerts: list[dict] = []
        self.traces: dict[str, dict] = {}  # service -> Jaeger v3 body
        self.down: set[str] = set()  # "prometheus", "jaeger"
        self.profile = "standard"  # which rules file is loaded
        self.requests: list[tuple[str, dict]] = []

    @staticmethod
    def ok(result) -> tuple[int, dict]:
        return 200, {"status": "success", "data": {"resultType": "matrix", "result": result}}

    def __call__(self, url: str, params: dict) -> tuple[int, object]:
        self.requests.append((url, dict(params)))
        if url == f"{inject.PROMETHEUS_URL}/api/v1/rules":
            # Its own switch ("rules"): "prometheus" down is about the quiet-baseline queries.
            if "rules" in self.down:
                raise inject.urllib.error.URLError("connection refused")
            return 200, rules_body(inject.alert_profile.expected(self.profile))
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


class FakeApi:
    """RootTrace's POST /api/alerts, behind inject.http_post_json."""

    AT = "2026-12-07T10:00:00.250000Z"

    def __init__(self):
        self.posts: list[tuple[str, dict]] = []
        self.status = 201
        self.down = False

    def __call__(self, url: str, body: dict) -> tuple[int, object]:
        self.posts.append((url, dict(body)))
        if self.down:
            raise inject.urllib.error.URLError("connection refused")
        if self.status != 201:
            return self.status, "refused"
        alert = {**body, "id": "5f0c7a1e-0000-4000-8000-000000000001", "source": "manual",
                 "incident_id": "INC-0042", "status": "firing", "starts_at": self.AT,
                 "received_at": self.AT}
        return 201, {"alert": alert, "incident_id": "INC-0042"}


@pytest.fixture(autouse=True)
def api(monkeypatch):
    """No test files an alert with a real API."""
    fake = FakeApi()
    monkeypatch.setattr(inject, "http_post_json", fake)
    monkeypatch.setattr(inject, "API_URL", "http://localhost:8000")
    return fake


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
