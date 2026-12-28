"""Load and save one code fix as JSON: .local/code-fixes/<investigation id>.json.

A write validates the fix, writes a temporary file in the same folder, flushes it
to disk and renames it over the real file, all while holding an exclusive lock on
<investigation id>.json.lock. Readers need no lock: the rename is atomic, so they
see the old file or the new one, never half of one. The lock is an flock, so it
holds across threads and across processes (API and worker).

save_fix replaces the file with a fix you already have. update_fix reads, changes
and writes under one hold of the lock; see its docstring.
"""

from __future__ import annotations

import fcntl
import os
import re
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from app.codefix.schemas import CodeFixResponse
from app.config import REPO_ROOT

DEFAULT_ROOT = REPO_ROOT / ".local" / "code-fixes"

# The id becomes a file name, so it may not carry a path or start with a dot.
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

# Lock files this thread holds right now. flock locks are per open file, so a thread
# that asked for the same lock again (save_fix inside update_fix's change) would wait
# on itself forever; it takes part in the lock it already holds instead.
_held = threading.local()


def _fix_path(investigation_id: str, root: Path | None) -> Path:
    if not _SAFE_ID.fullmatch(investigation_id):
        raise ValueError(f"unsafe investigation id: {investigation_id!r}")
    return (root or DEFAULT_ROOT) / f"{investigation_id}.json"


@contextmanager
def _locked(path: Path) -> Iterator[None]:
    held: set[Path] = _held.__dict__.setdefault("paths", set())
    if path in held:
        yield
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".lock"), "a") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        held.add(path)
        try:
            yield
        finally:
            held.discard(path)
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _read(path: Path) -> CodeFixResponse | None:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    return CodeFixResponse.model_validate_json(raw)


def _write(path: Path, fix: CodeFixResponse) -> CodeFixResponse:
    """Replace the file. The caller holds the lock. Returns the validated fix."""
    # Validate again from plain data: a model built with model_copy/construct is not checked.
    checked = CodeFixResponse.model_validate(fix.model_dump())
    data = checked.model_dump_json(indent=2)
    fd, tmp_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return checked


def load_fix(investigation_id: str, root: Path | None = None) -> CodeFixResponse | None:
    """The stored fix, or None when there is none. A damaged file raises ValidationError."""
    return _read(_fix_path(investigation_id, root))


def save_fix(
    investigation_id: str, fix: CodeFixResponse, root: Path | None = None
) -> Path:
    """Write the fix, replacing any earlier one. Returns the file written.

    Do not use it for a change that depends on what is stored now: another writer
    can get in between your load and your save. Use update_fix for that.
    """
    path = _fix_path(investigation_id, root)
    with _locked(path):
        _write(path, fix)
    return path


def update_fix(
    investigation_id: str,
    change: Callable[[CodeFixResponse | None], CodeFixResponse],
    root: Path | None = None,
) -> CodeFixResponse:
    """Load the current fix (or None), call change(current), save what it returns.

    The lock is held from the load to the save, so no other writer can get in
    between: two callers cannot both start from the same old state and overwrite
    each other. Returns the saved fix. If change raises, nothing is written, the
    old file stays as it was, and the exception reaches the caller.

    Use update_fix for any change that depends on the current state, such as
    approving or drafting again. Do no slow work inside change (no Gemini call,
    no test run): every other writer of this fix waits for it. Do that work first,
    then call update_fix with the result.

    Calling save_fix or update_fix for the same fix from inside change does not
    deadlock, but what change returns is saved last and replaces it.
    """
    path = _fix_path(investigation_id, root)
    with _locked(path):
        return _write(path, change(_read(path)))
