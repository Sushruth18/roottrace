"""scripts/check_code_demo.py against fake kubectl, docker, git and pgrep programs on PATH; the
HTTP reads are replaced. No test reaches a cluster, Docker, GitHub or the shop repository."""

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import check
import check_code_demo as demo
import inject
import pytest

SECRET = "ghp_SECRETTOKEN"

FAKE = r'''#!/usr/bin/env python3
import json, os, sys
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
world = json.load(open(os.environ["FAKE_WORLD"]))
stdin = sys.stdin.read() if "-i" in args else ""
with open(os.environ["FAKE_WORLD"] + ".log", "a") as log:
    log.write(json.dumps({"tool": name, "args": args, "stdin": stdin}) + "\n")
def pod(app):
    return {"metadata": {"name": app + "-1", "namespace": "shop", "labels": {"app": app}},
            "spec": {"containers": [{"name": app, "image": world["image"]}]},
            "status": {"phase": "Running", "containerStatuses": [
                {"name": app, "ready": world["ready"]}]}}
if name == "git":
    rest = args[2:]
    if rest[0] == "log":
        print(world["tag_sha"] + " shoplite: first public version")
    elif rest[0] == "status":
        print(world["dirty"], end="")
    elif rest[0] == "rev-parse":
        sys.exit(0 if rest[-1].removeprefix("refs/tags/") in world["tags"] else 1)
    elif rest[0] == "ls-remote":
        print("https://x:ghp_SECRETTOKEN@github.com/a/b", file=sys.stderr)
        sys.exit(world["github"])
elif name == "docker":
    if args[0] == "image":
        sys.exit(0 if args[-1] in world["images"] else 1)
    print(world["change"], end="")
elif name == "pgrep":
    sys.exit(0 if args[-1] not in world["dead"] else 1)
elif args[:2] == ["config", "current-context"]:
    print(world["context"])
elif "exec" in args:
    print(world["empty"])
elif "deployments" in args:
    print(json.dumps({"items": [{"metadata": {"name": "inventory"}, "spec": {"template": {
        "metadata": {"annotations": {"roottrace.io/commit": world["sha"] + " note"}},
        "spec": {"containers": [{"name": "inventory", "image": world["image"]}]}}}}]}))
else:
    print(json.dumps({"items": [pod("inventory")]}))
'''


class Machine(check.Source):
    def __init__(self):
        self.alerts: list[dict] = []
        self.health = {"db": "ok", "prometheus": "ok", "telemetry_source": "live",
                       "gemini_circuit": "closed"}
        self.calls: list[dict] | None = []
        self.model: str | None = "gemini-3.6-flash"

    def get_json(self, url, params=None):
        if url.endswith("/api/health"):
            return 200, self.health
        if url.endswith("/api/llm-calls"):
            return 500, None
        assert url.endswith("/api/v1/alerts"), url
        return 200, {"data": {"alerts": self.alerts}}

    def call_log(self):
        return self.calls

    def model_investigate(self):
        return self.model


class World:
    def __init__(self, tmp_path: Path):
        self.path = tmp_path / "world.json"
        self.machine = Machine()
        self.state = {"context": "kind-roottrace", "image": "shoplite:inventory-1.7.0",
                      "ready": True, "sha": "750bffb", "tag_sha": "750bffb", "empty": "20",
                      "change": "", "dirty": "",
                      "tags": ["inventory-1.7.0", "inventory-1.8.0"], "github": 0,
                      "images": ["shop-test:1"], "dead": []}

    def run(self, capsys, **changes) -> tuple[int, dict[str, str], str]:
        self.state.update(changes)
        self.path.write_text(json.dumps(self.state))
        code = demo.main(self.machine)
        out = capsys.readouterr()
        lines = {line[6:].split("  ")[0]: line for line in out.out.splitlines()
                 if line.startswith(("PASS", "FAIL"))}
        return code, lines, out.out + out.err

    def calls(self) -> list[dict]:
        return [json.loads(x) for x in Path(f"{self.path}.log").read_text().splitlines()]


@pytest.fixture
def world(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("git", "docker", "kubectl", "pgrep"):
        (bin_dir / tool).write_text(FAKE)
        (bin_dir / tool).chmod(0o755)
    world = World(tmp_path)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_WORLD", str(world.path))
    monkeypatch.setenv("RT_CODE_TEST_IMAGE", "shop-test:1")
    monkeypatch.setattr(inject, "SHOP_REPO", tmp_path)
    return world


def failed(lines):
    return sorted(name for name, line in lines.items() if line.startswith("FAIL"))


def test_a_ready_machine_passes_every_line(world, capsys):
    code, lines, _ = world.run(capsys)
    assert code == 0 and failed(lines) == []
    assert set(lines) == {
        "pods shop", "inventory image and SHA", "products with an empty discount",
        "alerts firing now", "change in the last 30 min", "roottrace api", "worker process",
        "change watcher process", "shoplite repository", "code test image", "GitHub",
        "gemini gemini-3.5-flash-lite", "gemini gemini-3.6-flash", "gemini gemini-3.8-flash"}


def recent(seconds_ago):
    return f"{time.time() - seconds_ago}|inventory|rollout\n"


@pytest.mark.parametrize("changes,line,says", [
    ({"ready": False}, "pods shop", "inventory-1"),
    ({"image": "shoplite:inventory-1.8.0"}, "inventory image and SHA", "1.8.0"),
    ({"sha": "ec05ac0"}, "inventory image and SHA", "ec05ac0"),
    ({"empty": "0"}, "products with an empty discount", "0"),
    ({"change": recent(600)}, "change in the last 30 min", "rollout"),
    ({"dirty": " M a.py\n"}, "shoplite repository", "uncommitted"),
    ({"tags": ["inventory-1.7.0"]}, "shoplite repository", "inventory-1.8.0"),
    ({"images": []}, "code test image", "shop-test:1"),
    ({"github": 128}, "GitHub", "not reachable"),
    ({"dead": [check.WORKER_PATTERN]}, "worker process", "make rt-worker"),
    ({"dead": [check.WATCHER_PATTERN]}, "change watcher process", "make rt-watcher"),
])
def test_each_fault_fails_its_own_line(world, capsys, changes, line, says):
    code, lines, output = world.run(capsys, **changes)
    assert code == 1 and failed(lines) == [line]
    assert says in lines[line]
    assert SECRET not in output


def test_an_old_change_passes(world, capsys):
    assert world.run(capsys, change=recent(31 * 60))[0] == 0


def test_the_test_image_must_be_named(world, capsys, monkeypatch):
    monkeypatch.setenv("RT_CODE_TEST_IMAGE", "")
    code, lines, _ = world.run(capsys)
    assert code == 1 and failed(lines) == ["code test image"]
    assert "not set" in lines["code test image"]


def test_a_firing_alert_and_a_down_api_fail(world, capsys):
    world.machine.alerts = [{"state": "firing", "labels": {"alertname": "HighErrorRate"}}]
    world.machine.health = {"db": "error"}
    code, lines, _ = world.run(capsys)
    assert code == 1 and failed(lines) == ["alerts firing now", "roottrace api"]


def gemini_calls(model, n):
    now = datetime.now(UTC).isoformat()
    return [{"model": model, "status": "ok", "created_at": now}] * n


def test_the_investigate_model_needs_five_attempts_the_others_one(world, capsys):
    world.machine.calls = gemini_calls("gemini-3.6-flash", 11)  # 20 - 5 held back - 11 = 4
    code, lines, _ = world.run(capsys)
    assert code == 1 and failed(lines) == ["gemini gemini-3.6-flash"]
    assert "4 attempts left" in lines["gemini gemini-3.6-flash"]
    world.machine.calls = gemini_calls("gemini-3.5-flash-lite", 49)
    assert world.run(capsys)[0] == 0
    world.machine.calls = gemini_calls("gemini-3.5-flash-lite", 50)
    assert failed(world.run(capsys)[1]) == ["gemini gemini-3.5-flash-lite"]


def test_gemini_fails_when_it_cannot_be_counted_or_named(world, capsys):
    world.machine.model = None
    assert failed(world.run(capsys)[1]) == ["gemini investigate model"]
    world.machine.calls = None
    code, lines, _ = world.run(capsys)
    assert code == 1 and "gemini gemini-3.6-flash" in failed(lines)


def test_another_cluster_is_refused(world, capsys):
    code, lines, output = world.run(capsys, context="prod")
    assert code == 1 and lines == {} and "prod" in output


def test_nothing_is_written(world, capsys):
    world.run(capsys)
    for call in world.calls():
        if call["tool"] == "kubectl":
            assert {"get", "exec", "config"} & set(call["args"]), call
        if "exec" in call["args"]:
            assert call["stdin"].startswith("BEGIN READ ONLY;")
