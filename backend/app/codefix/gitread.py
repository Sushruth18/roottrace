"""Read-only access to a local clone through the git command line.

Every call is an argument list (never a shell) with a timeout. A SHA is 7 to 40 hex
characters and nothing else; a path is read only if the settings map it. Nothing here
writes to the clone, and nothing contacts a remote: a commit that is not in the clone
is reported, and a person runs `git fetch` themselves. Git's own environment variables
are not passed on, and a folder that is not the top of its own clone is refused.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterable
from pathlib import Path

SHA_RE = re.compile(r"[0-9a-fA-F]{7,40}")
DEFAULT_TIMEOUT_S = 10.0
MAX_SUBJECTS = 20
MAX_OUTPUT_BYTES = 2_000_000
_HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")


class GitError(Exception):
    """Git could not answer."""


class CloneMissing(GitError):
    """The clone is not there, or is not a git repository."""


class CommitMissing(GitError):
    """The commit is not in the clone."""


class PathNotReadable(GitError):
    """The path is not one the settings allow, or it is not in that commit."""


def check_sha(sha: object) -> str:
    if not isinstance(sha, str) or not SHA_RE.fullmatch(sha):
        raise ValueError(f"not a commit SHA (7 to 40 hex characters): {sha!r}")
    return sha


class Git:
    def __init__(
        self,
        clone: Path,
        readable: Iterable[str],
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self.clone = Path(clone)
        self.readable = frozenset(readable)
        self.timeout_s = timeout_s
        self._checked = False

    # -- plumbing --

    def _run(self, *args: str) -> subprocess.CompletedProcess[bytes]:
        """Run git in the mapped clone, once it is known to be that clone."""
        if not self._checked:
            self._check_clone()
            self._checked = True
        return self._exec(*args)

    def _check_clone(self) -> None:
        """Git also accepts a folder inside some other repository; we do not."""
        if not self.clone.is_dir():
            raise CloneMissing(f"the clone {self.clone} does not exist")
        done = self._exec("rev-parse", "--show-toplevel")
        top = os.fsdecode(done.stdout).removesuffix("\n")
        if (
            done.returncode != 0
            or not top
            or Path(top).resolve() != self.clone.resolve()
        ):
            raise CloneMissing(f"{self.clone} is not a git clone")

    def _exec(self, *args: str) -> subprocess.CompletedProcess[bytes]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env |= {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_NO_LAZY_FETCH": "1",  # a partial clone would fetch what it lacks
        }
        try:
            done = subprocess.run(
                ["git", "-C", str(self.clone), *args],
                capture_output=True,
                timeout=self.timeout_s,
                env=env,
                check=False,
            )
        except FileNotFoundError as exc:
            raise GitError("git is not installed") from exc
        except subprocess.TimeoutExpired as exc:
            raise GitError(f"git timed out after {self.timeout_s:g}s") from exc
        if len(done.stdout) > MAX_OUTPUT_BYTES:
            raise GitError("git returned too much output")
        return done

    @staticmethod
    def _text(done: subprocess.CompletedProcess[bytes]) -> str:
        return done.stdout.decode("utf-8", errors="replace")

    @staticmethod
    def _stderr(done: subprocess.CompletedProcess[bytes]) -> str:
        return done.stderr.decode("utf-8", errors="replace").strip()

    def problem(self) -> str | None:
        """Why the clone cannot be used, or None."""
        try:
            done = self._run("rev-parse", "--git-dir")
        except GitError as exc:
            return str(exc)
        return None if done.returncode == 0 else f"{self.clone} is not a git clone"

    # -- questions --

    def resolve(self, sha: str) -> str:
        """The full SHA of a commit in the clone."""
        check_sha(sha)
        done = self._run("rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}")
        if done.returncode == 0:
            return self._text(done).strip()
        if done.returncode == 1 and not self._stderr(done):
            raise CommitMissing(f"commit {sha} is not in the clone")
        if "not a git repository" in self._stderr(done):
            raise CloneMissing(f"{self.clone} is not a git clone")
        raise GitError(self._stderr(done) or f"git could not resolve {sha}")

    def show_file(self, sha: str, path: str) -> str:
        """The text of a mapped file at a commit."""
        check_sha(sha)
        if path not in self.readable:
            raise PathNotReadable(f"{path} is not a path that may be read")
        done = self._run("show", "--no-textconv", f"{sha}:{path}")
        if done.returncode != 0:
            stderr = self._stderr(done)
            if "does not exist" in stderr or "exists on disk, but not in" in stderr:
                raise PathNotReadable(f"{path} does not exist at {sha}")
            if (
                "bad object" in stderr
                or "invalid object" in stderr
                or "unknown revision" in stderr
            ):
                raise CommitMissing(f"commit {sha} is not in the clone")
            raise GitError(stderr or f"git could not show {path} at {sha}")
        return self._text(done)

    def author(self, sha: str) -> str | None:
        check_sha(sha)
        done = self._run(
            "show", "-s", "--no-textconv", "--format=%an", f"{sha}^{{commit}}"
        )
        name = self._text(done).strip()
        return name if done.returncode == 0 and name else None

    def subject(self, sha: str) -> str | None:
        check_sha(sha)
        done = self._run(
            "show", "-s", "--no-textconv", "--format=%s", f"{sha}^{{commit}}"
        )
        text = self._text(done).strip()
        return text if done.returncode == 0 and text else None

    def subjects(self, old: str, new: str, limit: int = MAX_SUBJECTS) -> list[str]:
        """Subjects of the commits in old..new, newest first, at most `limit` and never
        more than MAX_SUBJECTS. Empty when git cannot say."""
        check_sha(old)
        check_sha(new)
        try:
            done = self._run(
                "log",
                "--format=%s",
                f"--max-count={max(1, min(int(limit), MAX_SUBJECTS))}",
                f"{old}..{new}",
                "--",
            )
        except GitError:
            return []
        if done.returncode != 0:
            return []
        return [line for line in self._text(done).splitlines() if line.strip()]

    def is_rollback(self, old: str, new: str) -> bool | None:
        """True when `new` is an ancestor of `old` and the two differ; None when git
        cannot tell (no clone, an unknown commit)."""
        try:
            full_old, full_new = self.resolve(old), self.resolve(new)
            if full_old == full_new:
                return False
            done = self._run("merge-base", "--is-ancestor", full_new, full_old)
        except (GitError, ValueError):
            return None
        if done.returncode == 0:
            return True
        return False if done.returncode == 1 else None

    def line_added(self, old: str, new: str, path: str, line: int) -> bool:
        """Whether `line` of `path` at `new` was added between `old` and `new`."""
        check_sha(old)
        check_sha(new)
        if path not in self.readable:
            raise PathNotReadable(f"{path} is not a path that may be read")
        done = self._run(
            "diff",
            "-U0",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            old,
            new,
            "--",
            path,
        )
        if done.returncode != 0:
            raise GitError(self._stderr(done) or "git diff failed")
        for text in self._text(done).splitlines():
            match = _HUNK.match(text)
            if match:
                start = int(match.group(1))
                count = int(match.group(2)) if match.group(2) is not None else 1
                if start <= line < start + count:
                    return True
        return False
