"""An in-memory API server with just enough of a Deployment controller, and a fake
audit sink."""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import SecretStr

from executor.audit import AuditRecord
from executor.k8s import K8sError
from executor.service import Executor
from executor.tests.signing import KEY

REVISION = "deployment.kubernetes.io/revision"
COMMIT = "roottrace.io/commit"
SERVICES = frozenset({"gateway", "auth", "catalog", "order", "payment", "inventory"})
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
ACT_1 = "11111111-1111-4111-8111-111111111111"
ACT_2 = "22222222-2222-4222-8222-222222222222"
EXPECTED = {
    "from_revision": 2,
    "from_images": {"payment": "shoplite:payment-1.5.0"},
    "to_revision": 1,
    "to_images": {"payment": "shoplite:payment-1.4.0"},
}


def template(image: str, commit: str, **env: str) -> dict[str, Any]:
    return {
        "metadata": {
            "labels": {"app": "payment"},
            "annotations": {COMMIT: commit},
        },
        "spec": {
            "containers": [
                {
                    "name": "payment",
                    "image": image,
                    "env": [{"name": k, "value": v} for k, v in env.items()],
                    "resources": {"limits": {"memory": "256Mi"}},
                }
            ]
        },
    }


def replicaset(name: str, revision: int, tmpl: dict, uid: str = "uid-1") -> dict:
    tmpl = copy.deepcopy(tmpl)
    tmpl["metadata"]["labels"]["pod-template-hash"] = name.rsplit("-", 1)[-1]
    return {
        "metadata": {
            "name": name,
            "annotations": {
                REVISION: str(revision),
                "deployment.kubernetes.io/desired-replicas": "2",
            },
            "ownerReferences": [{"kind": "Deployment", "uid": uid, "controller": True}],
        },
        "spec": {"template": tmpl},
    }


OLD = template("shoplite:payment-1.4.0", "e207e70 payment: release 1.4.0", MODE="a")
NEW = template("shoplite:payment-1.5.0", "a1b2c3d payment: rounding", MODE="b")


class FakeKube:
    def __init__(self, *, old: dict = OLD, new: dict = NEW, replicas: int = 2) -> None:
        self.deployment = {
            "metadata": {
                "name": "payment",
                "uid": "uid-1",
                "generation": 2,
                "annotations": {
                    REVISION: "2",
                    "kubectl.kubernetes.io/last-applied-configuration": "{}",
                },
            },
            "spec": {
                "replicas": replicas,
                "revisionHistoryLimit": 10,
                "template": copy.deepcopy(new),
            },
            "status": {},
        }
        self.replicasets = [
            replicaset("payment-old", 1, old),
            replicaset("payment-new", 2, new),
            replicaset("catalog-x", 9, old, uid="someone-else"),
        ]
        self._settle()
        self.deployments: dict[str, dict[str, Any]] = {
            "payment": self.deployment,
            "order": {
                "metadata": {
                    "name": "order",
                    "namespace": "shop",
                    "uid": "dep-uid-order-1",
                    "generation": 2,
                    "annotations": {REVISION: "2"},
                },
                "spec": {
                    "replicas": replicas,
                    "revisionHistoryLimit": 10,
                    "template": template("shoplite:order-1.4.0", "base order"),
                },
                "status": {
                    "observedGeneration": 2,
                    "replicas": replicas,
                    "updatedReplicas": replicas,
                    "availableReplicas": replicas,
                },
            },
            "catalog": {
                "metadata": {
                    "name": "catalog",
                    "namespace": "shop",
                    "uid": "dep-uid-catalog-1",
                    "generation": 2,
                    "annotations": {REVISION: "2"},
                },
                "spec": {
                    "replicas": replicas,
                    "revisionHistoryLimit": 10,
                    "template": template("shoplite:catalog-1.4.0", "base catalog"),
                },
                "status": {
                    "observedGeneration": 2,
                    "replicas": replicas,
                    "updatedReplicas": replicas,
                    "availableReplicas": replicas,
                },
            },
            "inventory": {
                "metadata": {
                    "name": "inventory",
                    "namespace": "shop",
                    "uid": "dep-uid-inventory-1",
                    "generation": 2,
                    "annotations": {REVISION: "2"},
                },
                "spec": {
                    "replicas": replicas,
                    "revisionHistoryLimit": 10,
                    "template": template("shoplite:inventory-1.4.0", "base inventory"),
                },
                "status": {
                    "observedGeneration": 2,
                    "replicas": replicas,
                    "updatedReplicas": replicas,
                    "availableReplicas": replicas,
                },
            },
        }
        self.configmaps: dict[str, dict[str, Any]] = {
            "order-config": {
                "metadata": {
                    "name": "order-config",
                    "namespace": "shop",
                    "uid": "cm-uid-order-1",
                    "resourceVersion": "42",
                    "labels": {"app": "order"},
                    "annotations": {},
                },
                "data": {
                    "PAYMENT_TIMEOUT_MS": "40",
                    "INVENTORY_TIMEOUT_MS": "1500",
                    "LOG_LEVEL": "INFO",
                    "PORT": "8000",
                },
            },
            "catalog-config": {
                "metadata": {
                    "name": "catalog-config",
                    "namespace": "shop",
                    "uid": "cm-uid-catalog-1",
                    "resourceVersion": "42",
                    "labels": {"app": "catalog"},
                    "annotations": {},
                },
                "data": {
                    "DB_POOL_TIMEOUT_MS": "1000",
                    "LOG_LEVEL": "INFO",
                    "PORT": "8000",
                },
            },
            "payment-config": {
                "metadata": {
                    "name": "payment-config",
                    "namespace": "shop",
                    "uid": "cm-uid-payment-1",
                    "resourceVersion": "42",
                    "labels": {"app": "payment"},
                    "annotations": {},
                },
                "data": {
                    "LOG_LEVEL": "INFO",
                    "PORT": "8000",
                },
            },
            "inventory-config": {
                "metadata": {
                    "name": "inventory-config",
                    "namespace": "shop",
                    "uid": "cm-uid-inventory-1",
                    "resourceVersion": "42",
                    "labels": {"app": "inventory"},
                    "annotations": {},
                },
                "data": {
                    "DB_POOL_TIMEOUT_MS": "1000",
                    "LOG_LEVEL": "INFO",
                    "PORT": "8000",
                },
            },
        }
        self.patches: list[tuple[list[dict], bool]] = []  # (operations, dry_run)
        self.configmap_patches: list[tuple[str, list[dict], bool]] = []
        self.reads = 0
        self.configmap_reads = 0
        self.stuck = False  # the rollout never finishes
        self.deadline_exceeded = False
        self.on_patch = None  # called before a real patch is applied

    @property
    def real_patches(self) -> list[list[dict]]:
        return [ops for ops, dry_run in self.patches if not dry_run]

    def _settle(self) -> None:
        wanted = self.deployment["spec"]["replicas"]
        self.deployment["status"] = {
            "observedGeneration": self.deployment["metadata"]["generation"],
            "replicas": wanted,
            "updatedReplicas": wanted,
            "availableReplicas": wanted,
        }

    def get_deployment(self, namespace: str, name: str) -> dict:
        assert namespace == "shop"
        self.reads += 1
        if name == self.deployment["metadata"]["name"]:
            return copy.deepcopy(self.deployment)
        if name in self.deployments:
            return copy.deepcopy(self.deployments[name])
        raise K8sError(f"GET deployments/{name}: HTTP 404 NotFound", 404)

    def get_configmap(self, namespace: str, name: str) -> dict:
        assert namespace == "shop"
        self.configmap_reads += 1
        cm = self.configmaps.get(name)
        if cm is None or cm["metadata"].get("namespace", "shop") != namespace:
            raise K8sError(f"GET configmaps/{name}: HTTP 404 NotFound", 404)
        return copy.deepcopy(cm)

    def patch_configmap(
        self, namespace: str, name: str, operations: list[dict], *, dry_run: bool
    ) -> dict:
        assert namespace == "shop"
        cm = self.configmaps.get(name)
        if cm is None or cm["metadata"].get("namespace", "shop") != namespace:
            raise K8sError(f"PATCH configmaps/{name}: HTTP 404 NotFound", 404)
        self.configmap_patches.append((name, copy.deepcopy(operations), dry_run))
        result = copy.deepcopy(cm)
        for op in operations:
            segments = [
                seg.replace("~1", "/").replace("~0", "~")
                for seg in op["path"].lstrip("/").split("/")
            ]
            *parents, leaf = segments
            node = result
            for key in parents:
                if leaf is None or key not in node:
                    raise K8sError("missing path", 422)
                node = node[key]
            if op["op"] == "test":
                if leaf not in node or node[leaf] != op["value"]:
                    raise K8sError("test failed", 422)
            elif op["op"] == "replace":
                node[leaf] = copy.deepcopy(op["value"])
            else:
                raise AssertionError(f"unsupported op {op['op']!r}")
        rv = result["metadata"].get("resourceVersion", "1")
        result["metadata"]["resourceVersion"] = str(int(rv) + 1)
        if not dry_run:
            self.configmaps[name] = copy.deepcopy(result)
        return copy.deepcopy(result)

    def list_replicasets(self, namespace: str) -> list[dict]:
        assert namespace == "shop"
        return copy.deepcopy(self.replicasets)

    def patch_deployment(
        self, namespace: str, name: str, operations: list[dict], *, dry_run: bool
    ) -> dict:
        assert namespace == "shop"
        target_dep = self.deployment if name == "payment" else self.deployments.get(name)
        if target_dep is None:
            raise K8sError(f"PATCH deployments/{name}: HTTP 404 NotFound", 404)
        self.patches.append((copy.deepcopy(operations), dry_run))
        if not dry_run and self.on_patch:
            hook, self.on_patch = self.on_patch, None
            hook(self)
        result = copy.deepcopy(target_dep)
        for op in operations:
            *parents, leaf = op["path"].lstrip("/").split("/")
            node = result
            for key in parents:
                node = node[key]
            if op["op"] == "test":
                if node[leaf] != op["value"]:
                    raise K8sError("test failed", 422)
            else:
                assert op["op"] == "replace"
                node[leaf] = copy.deepcopy(op["value"])
        result["metadata"]["generation"] += 1
        if not dry_run:
            self._roll(result, name=name)
        return copy.deepcopy(result)

    def _roll(self, deployment: dict, *, name: str = "payment") -> None:
        """What the controller does after a template change: a new ReplicaSet."""
        tmpl = deployment["spec"]["template"]
        suffix = hashlib.sha256(json.dumps(tmpl).encode()).hexdigest()[:6]
        revision = int(deployment["metadata"]["annotations"][REVISION]) + 1
        deployment["metadata"]["annotations"][REVISION] = str(revision)
        if name == "payment":
            self.deployment = deployment
        self.deployments[name] = deployment
        self.replicasets.append(replicaset(f"{name}-{suffix}", revision, tmpl))
        if name == "payment":
            self._settle()
            if self.stuck:
                self.deployment["status"]["availableReplicas"] = 0
            if self.deadline_exceeded:
                self.deployment["status"]["conditions"] = [
                    {"type": "Progressing", "reason": "ProgressDeadlineExceeded"}
                ]
        else:
            replicas = deployment["spec"]["replicas"]
            deployment["status"] = {
                "observedGeneration": deployment["metadata"]["generation"],
                "replicas": replicas,
                "updatedReplicas": replicas,
                "availableReplicas": replicas,
            }
            if self.stuck:
                deployment["status"]["availableReplicas"] = 0
            if self.deadline_exceeded:
                deployment["status"]["conditions"] = [
                    {"type": "Progressing", "reason": "ProgressDeadlineExceeded"}
                ]


class NoAnswer(FakeKube):
    """The PATCH leaves, and no answer comes back (it may or may not land)."""

    def __init__(self, *, lands: bool, reads_fail: bool = False) -> None:
        super().__init__()
        self.lands, self.reads_fail = lands, reads_fail
        self.sent = 0

    def patch_deployment(self, namespace, name, operations, *, dry_run):
        if dry_run:
            return super().patch_deployment(namespace, name, operations, dry_run=True)
        self.sent += 1
        if self.lands:
            super().patch_deployment(namespace, name, operations, dry_run=False)
        if self.reads_fail:
            self.get_deployment = self._down
        raise K8sError("PATCH .../deployments/payment: ReadTimeout")

    @staticmethod
    def _down(*_: Any) -> dict:
        raise K8sError("GET: ConnectError")


class FakeAudit:
    def __init__(self) -> None:
        self.records: list[AuditRecord] = []
        self.up = True
        self.broken = False

    def ready(self) -> bool:
        return self.up

    def write(self, record: AuditRecord) -> None:
        if self.broken:
            raise ConnectionError("down")
        self.records.append(record)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def monotonic(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds

    def now(self) -> datetime:
        return NOW + timedelta(seconds=self.t)


def make_executor(
    kube: FakeKube | None = None,
    audit: FakeAudit | None = None,
    key: str | None = KEY,
) -> tuple[Executor, FakeKube, FakeAudit]:
    kube, audit, clock = kube or FakeKube(), audit or FakeAudit(), Clock()
    executor = Executor(
        kube,
        audit,
        None if key is None else SecretStr(key),
        services=SERVICES,
        now=clock.now,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    return executor, kube, audit


def proposal(**overrides: Any) -> dict[str, Any]:
    """An `actions` row before the dry run."""
    return {
        "id": ACT_1,
        "incident_id": "INC-0001",
        "action_id": "rollback_deployment",
        "target": "payment",
        "params": {},
        "dry_run_diff": None,
    } | overrides


def diff(**overrides: Any) -> dict[str, Any]:
    """The parts of a stored dry_run_diff that the executor reads."""
    return {
        "resource": "Deployment/payment",
        "namespace": "shop",
        "expected": EXPECTED,
    } | overrides


def approved(**overrides: Any) -> dict[str, Any]:
    """A row as it is approved, with the expected block of the default FakeKube."""
    return proposal(dry_run_diff=diff()) | overrides
