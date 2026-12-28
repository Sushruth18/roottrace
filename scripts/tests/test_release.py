"""release_from_shop_repo.sh, setup_discounts.sh and tag_release, run against fake git, docker and
kubectl programs on PATH: no test reaches a cluster, Docker or the shop repository."""

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SUBJECTS = {"inventory-1.7.0": "750bffb shoplite: first public version",
            "inventory-1.8.0": "ec05ac0 inventory: product discounts"}

FAKE = r'''#!/usr/bin/env python3
import json, os, sys
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
subjects = json.loads(os.environ["FAKE_SUBJECTS"])
def record(stdin=""):
    with open(os.environ["FAKE_LOG"], "a") as log:
        log.write(json.dumps({"tool": name, "args": args, "stdin": stdin}) + "\n")
if name == "git":
    record()
    rest = args[2:] if args[0] == "-C" else args
    if rest[0] == "log":
        tag = next(a for a in rest if a.startswith("refs/tags/")).removeprefix("refs/tags/")
        if tag not in subjects:
            sys.exit(128)
        print(subjects[tag])
    elif rest[0] == "archive":
        print("ARCHIVE-OF " + rest[-1])
elif name == "docker":
    if args[0] == "save":
        record()
        print("IMAGE " + args[-1])
    else:
        record(sys.stdin.read())
elif args[:2] == ["config", "current-context"]:
    print(os.environ.get("FAKE_CONTEXT", "kind-roottrace"))
else:
    record(sys.stdin.read() if "-i" in args else "")
'''


class Shell:
    def __init__(self, tmp_path: Path):
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        for tool in ("git", "docker", "kubectl"):
            (bin_dir / tool).write_text(FAKE)
            (bin_dir / tool).chmod(0o755)
        self.shop = tmp_path / "shoplite"
        (self.shop / "sql").mkdir(parents=True)
        (self.shop / "sql" / "002_discounts.sql").write_text("ALTER TABLE products ADD x;\n")
        self.log = tmp_path / "calls.jsonl"
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
                    "RT_SHOP_REPO": str(self.shop), "FAKE_LOG": str(self.log),
                    "FAKE_SUBJECTS": json.dumps(SUBJECTS)}
        self.env.pop("CLUSTER", None)

    def run(self, *command: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", *command], cwd=ROOT, env={**self.env, **env},
                              capture_output=True, text=True, check=False)

    def release(self, *args: str, **env: str) -> subprocess.CompletedProcess:
        return self.run("scripts/release_from_shop_repo.sh", *args, **env)

    def calls(self, tool: str) -> list[dict]:
        if not self.log.exists():
            return []
        entries = [json.loads(line) for line in self.log.read_text().splitlines()]
        return [e for e in entries if e["tool"] == tool]


@pytest.fixture
def shell(tmp_path):
    return Shell(tmp_path)


def test_release_builds_from_the_tag_loads_and_patches_once(shell):
    result = shell.release("inventory", "inventory-1.8.0")
    assert result.returncode == 0, result.stderr

    archive = [c["args"] for c in shell.calls("git") if "archive" in c["args"]]
    assert archive == [["-C", str(shell.shop), "archive", "--format=tar", "inventory-1.8.0"]]
    build, save, load = shell.calls("docker")
    assert build["args"] == ["build", "--quiet", "--build-arg", "SERVICE_NAME=inventory",
                             "--build-arg", "SERVICE_VERSION=1.8.0",
                             "--tag", "shoplite:inventory-1.8.0", "-"]
    assert build["stdin"] == "ARCHIVE-OF inventory-1.8.0\n"  # the context is the tag, no folder
    assert save["args"] == ["save", "shoplite:inventory-1.8.0"]
    assert load["args"][:3] == ["exec", "-i", "roottrace-control-plane"]
    assert load["stdin"] == "IMAGE shoplite:inventory-1.8.0\n"

    patch, rollout = [c["args"] for c in shell.calls("kubectl")]
    assert patch[:7] == ["--context", "kind-roottrace", "-n", "shop", "patch", "deployment",
                         "inventory"]
    assert json.loads(patch[patch.index("-p") + 1]) == {"spec": {"template": {
        "metadata": {"annotations": {"roottrace.io/commit":
                                     "ec05ac0 inventory: product discounts"}},
        "spec": {"containers": [{"name": "inventory", "image": "shoplite:inventory-1.8.0"}]}}}}
    assert rollout[2:] == ["-n", "shop", "rollout", "status", "deployment/inventory",
                           "--timeout=300s"]


def test_build_only_loads_the_image_and_changes_no_deployment(shell):
    result = shell.release("inventory", "inventory-1.8.0", "--build-only")
    assert result.returncode == 0, result.stderr
    assert [c["args"][0] for c in shell.calls("docker")] == ["build", "save", "exec"]
    assert shell.calls("kubectl") == []


@pytest.mark.parametrize("args,env,message", [
    (("inventory", "inventory-9.9.9"), {}, "no tag inventory-9.9.9"),
    (("inventory", "payment-1.8.0"), {}, "inventory-<x.y.z>"),
    (("inventory",), {}, "usage"),
    (("inventory", "inventory-1.8.0", "--nope"), {}, "usage"),
    (("inventory", "inventory-1.8.0"), {"FAKE_CONTEXT": "prod"}, "expected 'kind-roottrace'"),
])
def test_release_refuses_before_anything_is_built(shell, args, env, message):
    result = shell.release(*args, **env)
    assert result.returncode != 0 and message in result.stderr
    assert shell.calls("docker") == [] and shell.calls("kubectl") == []


def test_setup_discounts_sends_the_schema_then_the_values_and_counts(shell):
    result = shell.run("scripts/setup_discounts.sh")
    assert result.returncode == 0, result.stderr
    (call,) = shell.calls("kubectl")
    assert call["args"] == ["--context", "kind-roottrace", "-n", "shop", "exec", "-i",
                            "deploy/postgres", "--", "psql", "-U", "postgres", "-d", "shoplite",
                            "-v", "ON_ERROR_STOP=1"]
    sql = call["stdin"]
    assert sql.index("ALTER TABLE products ADD x;") < sql.index("UPDATE products")
    assert "right(sku, 3) IN ('005', '006', '007') THEN 0" in sql
    assert "right(sku, 3) IN ('008', '009', '010') THEN 10" in sql
    assert "ELSE NULL" in sql
    assert "GROUP BY discount_percent" in sql


def test_setup_discounts_refuses_another_cluster_or_a_missing_file(shell):
    result = shell.run("scripts/setup_discounts.sh", FAKE_CONTEXT="prod")
    assert result.returncode != 0 and shell.calls("kubectl") == []
    (shell.shop / "sql" / "002_discounts.sql").unlink()
    result = shell.run("scripts/setup_discounts.sh")
    assert result.returncode != 0 and "002_discounts.sql" in result.stderr
    assert shell.calls("kubectl") == []


def test_shop_up_gives_the_healthy_inventory_its_tags_commit(shell):
    source = "source scripts/kube_common.sh; tag_release inventory-1.7.0"
    assert shell.run("-c", source).stdout == "750bffb shoplite: first public version\n"
    manifest = (ROOT / "deploy" / "shop" / "inventory.yaml").read_text()
    assert 'roottrace.io/commit: "@INVENTORY_RELEASE@"' in manifest
    script = (ROOT / "scripts" / "shop_up.sh").read_text()
    assert "tag_release inventory-1.7.0" in script and "@INVENTORY_RELEASE@" in script
