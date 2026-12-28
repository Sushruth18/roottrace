"""reset_demo.sh and repair_data.sh, run against fake kubectl, docker, git and curl programs on
PATH: no test reaches a cluster, Docker, Prometheus or the shop repository."""

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

FAKE = r'''#!/usr/bin/env python3
import json, os, sys
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
def record(stdin=""):
    with open(os.environ["FAKE_LOG"], "a") as log:
        log.write(json.dumps({"tool": name, "args": args, "stdin": stdin}) + "\n")
def turn(variable):
    """The next of a comma separated list of answers; the last one repeats."""
    path = os.environ["FAKE_LOG"] + "." + variable
    n = int(open(path).read()) if os.path.exists(path) else 0
    open(path, "w").write(str(n + 1))
    answers = os.environ[variable].split(",")
    return answers[min(n, len(answers) - 1)]
if name == "git":
    record()
    rest = args[2:] if args[0] == "-C" else args
    if rest[0] == "log":
        print("750bffb shoplite: first public version")
    elif rest[0] == "archive":
        print("ARCHIVE")
elif name == "docker":
    record("" if args[0] == "save" else sys.stdin.read())
    print("IMAGE")
elif name == "curl":
    record()
    state = turn("FAKE_ALERTS")
    if state == "down":
        sys.exit(7)
    alerts = [] if state == "none" else [{"state": state, "labels": {"alertname": "HighErrorRate"}}]
    print(json.dumps({"status": "success", "data": {"alerts": alerts}}))
elif args[:2] == ["config", "current-context"]:
    print(os.environ.get("FAKE_CONTEXT", "kind-roottrace"))
elif "get" in args:
    record()
    ready = turn("FAKE_READY") == "yes"
    print(json.dumps({"items": [
        {"kind": "Deployment", "metadata": {"name": "inventory", "generation": 2},
         "spec": {"replicas": 1},
         "status": {"observedGeneration": 2, "updatedReplicas": 1, "readyReplicas": int(ready),
                    "replicas": 1}},
        {"kind": "Pod", "metadata": {"name": "inventory-1"}, "status": {
            "phase": "Running", "containerStatuses": [{"ready": ready}]}}]}))
else:
    record(sys.stdin.read() if "-i" in args else "")
'''


class Shell:
    def __init__(self, tmp_path: Path):
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        for tool in ("git", "docker", "kubectl", "curl"):
            (bin_dir / tool).write_text(FAKE)
            (bin_dir / tool).chmod(0o755)
        shop = tmp_path / "shoplite"
        (shop / "sql").mkdir(parents=True)
        (shop / "sql" / "002_discounts.sql").write_text("ALTER TABLE products ADD x;\n")
        self.log = tmp_path / "calls.jsonl"
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
                    "RT_SHOP_REPO": str(shop), "FAKE_LOG": str(self.log),
                    "FAKE_ALERTS": "none", "FAKE_READY": "yes",
                    "RT_RESET_POLL_S": "0", "RT_RESET_TIMEOUT_S": "20"}
        self.env.pop("CLUSTER", None)

    def run(self, script: str, *args: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", f"scripts/{script}", *args], cwd=ROOT,
                              env={**self.env, **env}, capture_output=True, text=True,
                              check=False, timeout=60)

    def calls(self, tool: str) -> list[dict]:
        if not self.log.exists():
            return []
        entries = [json.loads(line) for line in self.log.read_text().splitlines()]
        return [e for e in entries if e["tool"] == tool]


@pytest.fixture
def shell(tmp_path):
    return Shell(tmp_path)


# ----------------------------------------------------------------------------- reset_demo.sh
def test_reset_releases_sets_discounts_waits_and_prints_the_safe_time(shell):
    result = shell.run("reset_demo.sh", FAKE_READY="no,yes", FAKE_ALERTS="firing,down,none")
    assert result.returncode == 0, result.stderr
    writes = [c for c in shell.calls("kubectl") if "patch" in c["args"] or "exec" in c["args"]]
    assert ["patch" in writes[0]["args"], "exec" in writes[1]["args"]] == [True, True]
    assert "shoplite:inventory-1.7.0" in " ".join(writes[0]["args"])
    assert "UPDATE products" in writes[1]["stdin"]
    assert len(shell.calls("curl")) == 3  # firing, then unreachable, then quiet
    assert "next release is safe from" in result.stdout


@pytest.mark.parametrize("env,waiting_for", [
    ({"FAKE_ALERTS": "firing"}, "HighErrorRate"),
    ({"FAKE_ALERTS": "down"}, "Prometheus"),
    ({"FAKE_READY": "no"}, "inventory"),
])
def test_reset_gives_up_without_a_safe_time(shell, env, waiting_for):
    result = shell.run("reset_demo.sh", RT_RESET_TIMEOUT_S="1", **env)
    assert result.returncode != 0 and waiting_for in result.stderr
    assert "safe from" not in result.stdout


def test_reset_refuses_another_cluster(shell):
    result = shell.run("reset_demo.sh", FAKE_CONTEXT="prod")
    assert result.returncode != 0 and "nothing changed" in result.stderr
    assert shell.calls("kubectl") == [] and shell.calls("docker") == []


# ----------------------------------------------------------------------------- repair_data.sh
def test_repair_without_apply_only_reads(shell):
    result = shell.run("repair_data.sh")
    assert result.returncode == 0, result.stderr
    (call,) = shell.calls("kubectl")
    sql = call["stdin"]
    assert sql.startswith("BEGIN READ ONLY;")
    assert "WHERE discount_percent IS NULL" in sql
    assert "UPDATE" not in sql


def test_repair_apply_is_one_transaction_with_counts(shell):
    result = shell.run("repair_data.sh", "--apply")
    assert result.returncode == 0, result.stderr
    (call,) = shell.calls("kubectl")
    assert "ON_ERROR_STOP=1" in call["args"]
    sql = call["stdin"]
    assert sql.count("BEGIN;") == 1 and sql.count("COMMIT;") == 1
    assert "UPDATE products SET discount_percent = 0 WHERE discount_percent IS NULL;" in sql
    assert sql.index("empty_before") < sql.index("UPDATE") < sql.index("empty_after")


@pytest.mark.parametrize("args,env", [(("--aply",), {}), (("--apply", "x"), {}),
                                      (("--apply",), {"FAKE_CONTEXT": "prod"})])
def test_repair_refuses(shell, args, env):
    result = shell.run("repair_data.sh", *args, **env)
    assert result.returncode != 0 and shell.calls("kubectl") == []
