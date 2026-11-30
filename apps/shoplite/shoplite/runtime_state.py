"""Per-process values consulted by the request handlers.

Held in memory, apart from one marker file in STATE_DIR that outlives restarts.
"""

import contextlib
import ctypes
import json
import os
import time
from dataclasses import dataclass, replace
from pathlib import Path

MARKER_NAME = "stock-index.json"


@dataclass(frozen=True)
class Values:
    crash_duration_s: int = 300
    cache_growth_kb_per_request: int = 0
    error_rate: float = 0.0
    query_delay_s: float = 0.0


_values = Values()
_receipts: list[bytes] = []  # unbounded


def current() -> Values:
    return _values


def update(**changes) -> None:
    global _values
    _values = replace(_values, **changes)


def cache_receipt() -> None:
    size = _values.cache_growth_kb_per_request * 1024
    if size:
        # Non-zero bytes: zero-filled memory is not resident until it is written.
        _receipts.append(b"\x01" * size)


def cached_bytes() -> int:
    return sum(map(len, _receipts))


def reset() -> None:
    """Restore the defaults and release cached memory."""
    global _values
    _values = Values()
    _receipts.clear()
    with contextlib.suppress(OSError, AttributeError):  # glibc only
        ctypes.CDLL(None).malloc_trim(0)


def set_marker(state_dir: str, duration_s: int) -> None:
    path = Path(state_dir) / MARKER_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps({"expires_at": time.time() + duration_s}))
    os.replace(partial, path)


def clear_marker(state_dir: str) -> None:
    (Path(state_dir) / MARKER_NAME).unlink(missing_ok=True)


def marker_active(state_dir: str) -> bool:
    """True while an unexpired marker exists. An unreadable one counts as absent."""
    try:
        data = json.loads((Path(state_dir) / MARKER_NAME).read_text())
        return time.time() < float(data["expires_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
