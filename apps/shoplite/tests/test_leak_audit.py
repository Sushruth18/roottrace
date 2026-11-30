"""Tests for scripts/leak_audit.sh at the repository root."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "leak_audit.sh"


def tools_available() -> bool:
    """The script needs bash and a grep with -P (not the case on stock macOS)."""
    if not shutil.which("bash"):
        return False
    try:
        return subprocess.run(["grep", "-qP", "a"], input=b"a").returncode == 0
    except OSError:
        return False


pytestmark = pytest.mark.skipif(not tools_available(), reason="needs bash and grep -P")


def audit(*args) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SCRIPT), *map(str, args)], capture_output=True, text=True, timeout=30
    )


def write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


@pytest.mark.parametrize(
    "text",
    [
        "fault_rate", "scenario_id", "faults", "injected", "canaries", "ground-truth", "Chaos",
        "GROUND_TRUTH",
        # the other spellings and neighbours
        "fault", "canary", "ground truth", "groundtruth", "db_fault", "2chaos", '{"inject":1}',
    ],
)  # fmt: skip
def test_hit(tmp_path, text):
    log = write(tmp_path / "service.log", f"first line\nvalue {text} here\n")
    result = audit(log)
    assert result.returncode == 1
    assert f"{log}:2:" in result.stdout
    assert "clean" not in result.stdout
    assert "value" not in result.stdout  # the matched word only, never the whole line


@pytest.mark.parametrize("text", ["default", "defaults", "the default timeout", "DEFAULT_X"])
def test_clean(tmp_path, text):
    result = audit(write(tmp_path / "service.log", f"{text}\n"))
    assert result.returncode == 0, result.stdout
    assert "leak audit: clean" in result.stdout


def test_searches_directories_recursively(tmp_path):
    write(tmp_path / "ok.log", "fine\n")
    nested = write(tmp_path / "a" / "b" / "deep.log", "a scenario\n")
    result = audit(tmp_path)
    assert result.returncode == 1
    assert f"{nested}:1:scenario" in result.stdout


def test_reports_what_it_scanned(tmp_path):
    write(tmp_path / "one.log", "a\nb\n")
    write(tmp_path / "two.log", "c")  # no trailing newline still counts
    write(tmp_path / "empty.log", "")
    result = audit(tmp_path)
    assert result.returncode == 0
    assert "scanned 2 file(s), 3 line(s)" in result.stdout


@pytest.mark.parametrize("args", [[], ["/no/such/path"], [".", "."]], ids=["none", "missing", "two"])
def test_bad_arguments(args):
    result = audit(*args)
    assert result.returncode == 2
    assert "usage:" in result.stderr
    assert "clean" not in result.stdout


@pytest.mark.parametrize("layout", ["empty directory", "only empty files", "empty file"])
def test_nothing_to_scan_is_not_clean(tmp_path, layout):
    target = tmp_path
    if layout == "only empty files":
        write(tmp_path / "gateway.log", "")
        write(tmp_path / "sub" / "order.log", "")
    elif layout == "empty file":
        target = write(tmp_path / "gateway.log", "")
    result = audit(target)
    assert result.returncode == 2
    assert "no files to scan" in result.stderr
    assert "clean" not in result.stdout


@pytest.mark.skipif(os.geteuid() == 0 if hasattr(os, "geteuid") else True, reason="root reads all")
def test_unreadable_file_is_not_clean(tmp_path):
    write(tmp_path / "ok.log", "fine\n")
    write(tmp_path / "locked.log", "secret\n").chmod(0)
    result = audit(tmp_path)
    assert result.returncode == 2
    assert "clean" not in result.stdout
