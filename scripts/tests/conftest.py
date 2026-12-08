"""A fake `observability` namespace and Prometheus: no test reaches a cluster."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "chaos"))
import alert_profile


def configmap(profile: str) -> dict:
    return {"kind": "ConfigMap", "metadata": {
        "name": f"prometheus-rules-{profile}", "namespace": "observability",
        "annotations": {alert_profile.ANNOTATION: profile}}}


class FakeStack:
    """The Prometheus Deployment, its rules ConfigMaps and what it has loaded. A restart
    (rollout after a patch) loads the mounted ConfigMap's profile."""

    def __init__(self):
        self.mounted = "prometheus-rules-standard"
        self.configmaps = {"prometheus-rules-standard": configmap("standard")}
        self.loaded = "standard"
        self.alerts: list[dict] = []
        self.writes: list[tuple[str, ...]] = []
        self.loads = True  # False: Prometheus never picks up the new rules

    def kubectl(self, *args: str, stdin: str | None = None) -> str:
        if args[:3] == ("get", "deployment", "prometheus"):
            return json.dumps({"spec": {"template": {"spec": {"volumes": [
                {"name": "config", "configMap": {"name": "prometheus-config-x"}},
                {"name": "rules", "configMap": {"name": self.mounted}}]}}}})
        if args[:2] == ("get", "configmap"):
            return json.dumps(self.configmaps[args[2]])
        assert "observability" in args, f"a write outside observability: {args}"
        if args[0] == "apply":
            self.writes.append(args)
            obj = json.loads(stdin)
            self.configmaps[obj["metadata"]["name"]] = obj
        elif args[0] == "patch":
            self.writes.append(args)
            patch = json.loads(args[args.index("-p") + 1])
            [volume] = patch["spec"]["template"]["spec"]["volumes"]
            assert volume["name"] == "rules"
            self.mounted = volume["configMap"]["name"]
        elif args[:2] == ("rollout", "status"):
            if self.loads:
                self.loaded = self.mounted.removeprefix("prometheus-rules-")
        else:
            raise AssertionError(f"unexpected kubectl call {args}")
        return ""

    def get_json(self, url: str, params: dict) -> tuple[int, object]:
        if url.endswith("/api/v1/rules"):
            groups = [{"interval": every,
                       "rules": [{"type": "alerting", "name": name, "duration": wait}]}
                      for name, (wait, every) in alert_profile.expected(self.loaded).items()]
            return 200, {"status": "success", "data": {"groups": groups}}
        if url.endswith("/api/v1/alerts"):
            return 200, {"status": "success", "data": {"alerts": self.alerts}}
        raise AssertionError(f"unexpected GET {url}")


@pytest.fixture
def stack():
    return FakeStack()
