"""Exercise the Docker boundary without a daemon or real drafted code."""

import os
import shutil
import subprocess

import pytest

from app.config import REPO_ROOT


@pytest.fixture
def checkout(tmp_path):
    script = tmp_path / "roottrace/scripts/test_fix.sh"
    script.parent.mkdir(parents=True)
    shutil.copyfile(REPO_ROOT / "scripts/test_fix.sh", script)
    shop = tmp_path / "shoplite"
    shop.mkdir()

    def git(*args):
        subprocess.run(["git", *args], cwd=shop, check=True, capture_output=True)

    git("init", "-b", "main")
    for name in ("tests", "shoplite", "sql", "scripts", "loadgen"):
        (shop / name).mkdir()
        (shop / name / "file").touch()
    (shop / "pyproject.toml").touch()
    git("add", ".")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-m",
        "release",
    )
    tree = tmp_path / "shop with spaces"
    git("worktree", "add", "-b", "fix/INC-0001", str(tree))
    docker = tmp_path / "docker"
    docker.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$@" > "$0.args"\necho "4 passed in 0.01s"\n'
    )
    docker.chmod(0o755)
    return script, shop, tree


def test_container_restrictions(tmp_path, checkout):
    script, _, shop = checkout
    result = subprocess.run(
        ["bash", script, shop],
        env={"PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "4 passed"
    args = (tmp_path / "docker.args").read_text().splitlines()
    assert args[0] == "run"
    for flag in ("--network=none", "--read-only", "--cap-drop=ALL", "--pull=never"):
        assert flag in args
    assert any(arg.startswith("--memory=") for arg in args)
    assert "timeout" in args
    assert "pytest" in args and "-c" not in args
    mounts = [arg for arg in args if arg.startswith("type=bind")]
    assert mounts and all("readonly" in arg for arg in mounts)
    assert all(f"src={shop}/" in arg for arg in mounts)
    assert not any(".git" in arg or ".env" in arg for arg in mounts)


@pytest.mark.parametrize("kind", ["unrelated", "primary", "dirty"])
def test_unapproved_checkout_never_mounted(tmp_path, checkout, kind):
    script, shop, tree = checkout
    if kind == "unrelated":
        tree = shutil.copytree(
            shop, tmp_path / "other", ignore=shutil.ignore_patterns(".git")
        )
    elif kind == "primary":
        tree = shop
    else:
        (tree / "tests/untracked").touch()
    result = subprocess.run(
        ["bash", script, tree],
        check=False,
        capture_output=True,
        env={"PATH": f"{tmp_path}:{os.environ['PATH']}"},
    )
    assert result.returncode != 0 and not (tmp_path / "docker.args").exists()


@pytest.mark.parametrize(
    "code,out,summary,ok",
    [
        (0, "1 passed", "1 passed", True),
        (1, "1 failed", "1 failed", False),
        (1, "1 error", "test run failed", False),
        (124, "", "timeout", False),
        (125, "secret", "test run failed", False),
        (0, "0 passed", "test run failed", False),
        (0, "1 passed, 1 skipped", "test run failed", False),
    ],
)
def test_only_test_counts_leave_runner(monkeypatch, tmp_path, code, out, summary, ok):
    from app.codefix import runner

    def fake(args, **kwargs):
        assert isinstance(args, list) and not kwargs.get("shell")
        assert kwargs["timeout"] > 0
        return subprocess.CompletedProcess(args, code, out + "\n", "secret")

    monkeypatch.setattr(subprocess, "run", fake)
    result = runner.run(tmp_path, "tests/test_code_fix.py::test_price")
    assert (result.summary, result.ok) == (summary, ok)
    assert "secret" not in result.output


def test_runner_timeout(monkeypatch, tmp_path):
    from app.codefix import runner

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("docker", 120)

    monkeypatch.setattr(subprocess, "run", timeout)
    assert runner.run(tmp_path, None).summary == "timeout"
