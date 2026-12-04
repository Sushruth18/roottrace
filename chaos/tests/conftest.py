"""Fixtures: a fake cluster behind inject.kubectl, and state/ground truth in tmp_path."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import inject  # noqa: E402


class FakeCluster:
    """Just enough of kubectl for inject.py: one deployment (get / patch / rollout) and one
    ConfigMap (get / merge patch)."""

    def __init__(self):
        self.calls: list[tuple[str, ...]] = []
        self.image = "shoplite:payment-1.4.0"
        self.annotation = "e207e70 payment: release 1.4.0"
        self.revision = 1
        self.fail_rollout = False
        self.config = {"PAYMENT_TIMEOUT_MS": "1500", "LOG_LEVEL": "INFO"}
        self.restarts = 0

    def kubectl(self, *args: str) -> str:
        self.calls.append(args)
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
