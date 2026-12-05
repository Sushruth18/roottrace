"""What S1 and S3 rely on in deploy/shop: the marker files' emptyDir, order's memory limit,
and an admin port that no Service or container port names."""

from pathlib import Path

import inject
import pytest

SHOP = inject.ROOT / "deploy" / "shop"
STATE_DIR = "/var/run/shoplite"  # apps/shoplite Settings.state_dir and the image's STATE_DIR


def documents(name: str) -> list[dict]:
    return [d for d in inject.yaml.safe_load_all((SHOP / f"{name}.yaml").read_text()) if d]


def deployment(name: str) -> dict:
    (found,) = [d for d in documents(name) if d["kind"] == "Deployment"]
    return found


@pytest.mark.parametrize("name", ["inventory", "order"])
def test_state_dir_is_an_emptydir_mounted_in_the_container(name):
    spec = deployment(name)["spec"]["template"]["spec"]
    (container,) = spec["containers"]
    mounts = {m["mountPath"]: m["name"] for m in container.get("volumeMounts") or []}
    assert STATE_DIR in mounts
    volumes = {v["name"]: v for v in spec.get("volumes") or []}
    assert "emptyDir" in volumes[mounts[STATE_DIR]]
    # Not set to something else in the manifest: the image's STATE_DIR applies.
    config = next(d for d in documents(name) if d["kind"] == "ConfigMap")
    assert "STATE_DIR" not in config["data"]
    assert "STATE_DIR" not in {e["name"] for e in container.get("env") or []}


def test_order_memory_limit_is_256mi():
    (container,) = deployment("order")["spec"]["template"]["spec"]["containers"]
    assert container["resources"]["limits"]["memory"] == "256Mi"


@pytest.mark.parametrize("name", ["inventory", "order"])
def test_one_replica_as_the_admin_call_expects(name):
    assert deployment(name)["spec"]["replicas"] == 1


@pytest.mark.parametrize("path", sorted(Path(SHOP).glob("*.yaml")), ids=lambda p: p.name)
def test_admin_port_is_in_no_service_or_container_port(path):
    for doc in documents(path.stem):
        ports = []
        if doc["kind"] == "Service":
            ports = [p.get("targetPort") for p in doc["spec"]["ports"]] + \
                    [p.get("port") for p in doc["spec"]["ports"]]
        elif doc["kind"] == "Deployment":
            ports = [p.get("containerPort") for c in doc["spec"]["template"]["spec"]["containers"]
                     for p in c.get("ports") or []]
        assert inject.ADMIN_PORT not in ports and str(inject.ADMIN_PORT) not in map(str, ports)
        if doc["kind"] == "ConfigMap":
            assert "ADMIN_PORT" not in (doc.get("data") or {})
