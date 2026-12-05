"""Per-process values consulted by the request handlers.

Held in memory, apart from marker files in STATE_DIR (an emptyDir in the cluster) that
outlive a restart of the container. Each marker has an expiry and is ignored after it.
"""

import contextlib
import ctypes
import json
import os
import time
from dataclasses import dataclass, replace
from pathlib import Path

MARKER_NAME = "stock-index.json"  # inventory: read at start-up, see services/inventory.py
RECEIPT_MARKER = "receipt-copies.json"  # order: the receipt copies switch, see below
MARKERS = (MARKER_NAME, RECEIPT_MARKER)


@dataclass(frozen=True)
class Values:
    receipt_kb: int = 0  # size each kept receipt copy is padded to; 0: none kept
    receipt_hold_s: int = 600  # how long a receipt_kb setting lasts, restarts included
    receipt_until: float = 0.0  # epoch seconds; receipt copies are kept until then
    error_rate: float = 0.0
    query_delay_s: float = 0.0


_values = Values()
_receipts: list[bytes] = []  # unbounded


def current() -> Values:
    return _values


def update(**changes) -> None:
    global _values
    _values = replace(_values, **changes)


def receipts_active(at: float | None = None) -> bool:
    return bool(_values.receipt_kb) and (time.time() if at is None else at) < _values.receipt_until


def keep_receipt(payload: bytes) -> None:
    """Keep a copy of `payload` padded to receipt_kb, while that setting lasts."""
    if receipts_active():
        # Padded with spaces, not zeros: zero-filled memory is not resident until written.
        _receipts.append(payload.ljust(_values.receipt_kb * 1024, b" "))


def kept_bytes() -> int:
    return sum(map(len, _receipts))


def _release() -> None:
    _receipts.clear()
    with contextlib.suppress(OSError, AttributeError):  # glibc only
        ctypes.CDLL(None).malloc_trim(0)


def reset() -> None:
    """Restore the defaults and release the kept copies."""
    global _values
    _values = Values()
    _release()


# ----------------------------------------------------------------------------- marker files
def set_marker(state_dir: str, duration_s: float, name: str = MARKER_NAME, **fields) -> float:
    """Write `name` with an expiry `duration_s` from now (and `fields`). Returns the expiry."""
    path = Path(state_dir) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    expires_at = time.time() + duration_s
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps({"expires_at": expires_at, **fields}))
    os.replace(partial, path)
    return expires_at


def clear_marker(state_dir: str, name: str = MARKER_NAME) -> None:
    (Path(state_dir) / name).unlink(missing_ok=True)


def read_marker(state_dir: str, name: str = MARKER_NAME) -> dict | None:
    """The marker's content while it has not expired. An unreadable one counts as absent."""
    try:
        data = json.loads((Path(state_dir) / name).read_text())
        if time.time() < float(data["expires_at"]):
            return data
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def marker_active(state_dir: str, name: str = MARKER_NAME) -> bool:
    """True while an unexpired marker exists."""
    return read_marker(state_dir, name) is not None


# ----------------------------------------------------------------------------- receipt copies
def start_receipts(state_dir: str, kb: int, hold_s: int) -> None:
    """Keep receipt copies of `kb` for `hold_s` seconds, across restarts of the process."""
    if not kb:
        stop_receipts(state_dir)
        update(receipt_hold_s=hold_s)
        return
    # The file first: if it cannot be written, nothing else changes.
    until = set_marker(state_dir, hold_s, RECEIPT_MARKER, kb=kb)
    update(receipt_kb=kb, receipt_hold_s=hold_s, receipt_until=until)


def stop_receipts(state_dir: str) -> None:
    clear_marker(state_dir, RECEIPT_MARKER)
    update(receipt_kb=0, receipt_until=0.0)
    _release()


def restore_receipts(state_dir: str) -> None:
    """At start-up: take up a receipt setting saved by an earlier process, or drop an
    expired one."""
    data = read_marker(state_dir, RECEIPT_MARKER)
    if data is None:
        clear_marker(state_dir, RECEIPT_MARKER)
        return
    try:
        kb = int(data["kb"])
    except (KeyError, TypeError, ValueError):
        clear_marker(state_dir, RECEIPT_MARKER)
        return
    update(receipt_kb=kb, receipt_until=float(data["expires_at"]))
