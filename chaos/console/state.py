"""The console's own state: .local/console/state.json. One fault (an inject.py run) and the
catalog rollout at most, the last baseline check, the version each deployment was last seen
on, and the console's own events (injections, clears, version changes). Written atomically.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import tempfile
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MAX_EVENTS = 200
log = logging.getLogger("console")


def iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse_iso(text: str | None) -> float | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text).timestamp()  # 3.11+ reads Z
    except ValueError:
        return None


def empty() -> dict:
    return {"fault": None, "catalog": None, "last_cleared": None, "baseline_check": None,
            "restore": None, "versions": {}, "events": []}


class StateStore:
    def __init__(self, path: Path, clock=time.time):
        self.path = path
        self.clock = clock
        self.lock = threading.RLock()
        self.data = self._load()

    def _load(self) -> dict:
        if not self.path.exists():
            return empty()
        try:
            data = json.loads(self.path.read_text())
        except ValueError:
            bad = self.path.with_suffix(".bad.json")
            self.path.replace(bad)
            log.warning("state file unreadable; moved to %s, starting empty", bad)
            return empty()
        return {**empty(), **data}

    def save(self) -> None:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".state.", suffix=".tmp")
            try:
                with os.fdopen(fd, "w") as handle:
                    json.dump(self.data, handle, indent=2)
                    handle.write("\n")
                os.replace(tmp, self.path)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise

    def get(self, key: str) -> Any:
        with self.lock:
            return copy.deepcopy(self.data.get(key))

    def set(self, **fields: Any) -> None:
        with self.lock:
            self.data.update(fields)
            self.save()

    def event(self, kind: str, text: str, service: str | None = None, at: float | None = None,
              **extra: Any) -> dict:
        item = {"at": iso(self.clock() if at is None else at), "kind": kind, "service": service,
                "text": text, **extra}
        with self.lock:
            self.data["events"] = [*self.data["events"], item][-MAX_EVENTS:]
            self.save()
        log.info("event %s: %s", kind, text)
        return item
