"""A copy of the shop as a small git clone with two commits, and its real log lines.

The copy holds only tracked files of BASE_COMMIT (`git archive`): no .venv, nothing
local. Callers make the folder and delete it when the bug is finished.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import tarfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from codefix_eval.bugs import Bug, Call

REPO_ROOT = Path(__file__).resolve().parents[1]
BASE = "apps/shoplite"
BASE_COMMIT = "2d01444273404dd04d8790a101b0a792eff3215a"  # the last one to touch BASE
SHOP_PYTHON = REPO_ROOT / BASE / ".venv" / "bin" / "python"
TIMEOUT_S = 60


@dataclass(frozen=True)
class Release:
    clone: Path
    old: str  # full SHAs
    new: str


@dataclass(frozen=True)
class Served:
    statuses: list[int]
    log_lines: list[str]


def missing() -> str | None:
    """Why the shop cannot be run here, or None."""
    if not SHOP_PYTHON.exists():
        return f"{BASE} has no environment: run `uv sync --frozen` in {BASE}"
    try:
        _git(REPO_ROOT, "cat-file", "-e", f"{BASE_COMMIT}^{{commit}}")
    except subprocess.CalledProcessError:
        return f"commit {BASE_COMMIT} is not in this clone"
    return None


def _git(folder: Path, *args: str) -> bytes:
    """Git in `folder`, without the user's settings, so the commits are always the same."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_CEILING_DIRECTORIES": str(folder.resolve().parent),
        "GIT_AUTHOR_NAME": "Ada Dev",
        "GIT_AUTHOR_EMAIL": "ada@example.test",
        "GIT_COMMITTER_NAME": "Ada Dev",
        "GIT_COMMITTER_EMAIL": "ada@example.test",
        "GIT_AUTHOR_DATE": "2026-12-01T09:00:00+0000",
        "GIT_COMMITTER_DATE": "2026-12-01T09:00:00+0000",
    }
    return subprocess.run(
        ["git", "-C", str(folder), *args],
        check=True,
        capture_output=True,
        timeout=TIMEOUT_S,
        env=env,
    ).stdout


def _unpack(archive: bytes, folder: Path) -> None:
    folder.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(folder, filter="data")


def edited(text: str, edits: Iterable[tuple[str, str]]) -> str:
    for old, new in edits:
        if text.count(old) != 1:
            raise ValueError(f"found {text.count(old)} times, not once: {old!r}")
        text = text.replace(old, new)
    return text


def build(bug: Bug, folder: Path) -> Release:
    """`folder` must not exist yet."""
    _unpack(_git(REPO_ROOT, "archive", f"{BASE_COMMIT}:{BASE}"), folder)
    _git(folder, "init", "-q", "-b", "main", "--template=")
    old = _commit(folder, "shop: base")
    source, tests = folder / bug.path, folder / bug.test_path
    source.write_text(edited(source.read_text(), bug.edits))
    tests.write_text(tests.read_text().rstrip("\n") + "\n" + bug.tests)
    return Release(folder, old, _commit(folder, bug.message))


def _commit(folder: Path, message: str) -> str:
    _git(folder, "add", "-A")
    _git(folder, "commit", "-q", "-m", message)
    return _git(folder, "rev-parse", "HEAD").decode().strip()


def files_at(release: Release, commit: str, folder: Path) -> Path:
    _unpack(_git(release.clone, "archive", commit), folder)
    return folder


def shop_env(**extra: str) -> dict[str, str]:
    """Nothing of the developer's shell, so no secret and no setting leaks in."""
    return {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONDONTWRITEBYTECODE": "1",
        **extra,
    }


def serve(root: Path, bug: Bug, version: str, calls: Iterable[Call]) -> Served:
    """Send `calls` to the service in `root`; its answers and everything it logged."""
    out = root.parent / f"{root.name}-statuses.json"
    job = {
        "root": str(root),
        "out": str(out),
        "rows": bug.rows,
        "calls": [[c.method, c.path, c.body] for c in calls],
    }
    state = root.parent / f"{root.name}-state"
    state.mkdir(exist_ok=True)
    done = subprocess.run(
        [str(SHOP_PYTHON), str(Path(__file__).with_name("serve.py"))],
        input=json.dumps(job),
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        cwd=root,
        env=shop_env(
            SERVICE_NAME=bug.service,
            SERVICE_VERSION=version,
            POD_NAME=f"{bug.service}-7c9d-x2x4k",
            STATE_DIR=str(state),
            OTEL_SEMCONV_STABILITY_OPT_IN="http",
        ),
        check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(f"the shop did not run: {done.stderr[-2000:]}")
    return Served(json.loads(out.read_text()), done.stdout.splitlines())
