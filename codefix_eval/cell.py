"""One result in the table."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Cell:
    value: str  # "yes", "no", "not known", "not run" or "n/a"
    reason: str | None = None
