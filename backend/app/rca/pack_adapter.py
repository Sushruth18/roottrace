"""RcaResult -> the evidence pack's candidate rows (app.ai.pack_inputs format,
unchanged). The pack row has no onset_source or flags, so those travel as short
plain strings for PackInputs.notes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import get_args

from app.ai.pack_inputs import CandidateScore as PackCandidate
from app.ai.pack_inputs import ScoreComponents
from app.ai.schemas import Services
from app.rca.types import RcaResult

_SERVICES = frozenset(get_args(Services))
_GLOBAL_FLAGS = {
    "low_sample": "fewer than 5 error traces: error-origin shares (O) are a low sample",
    "baseline_traces_missing": "no baseline traces: added self-time (T) is 0 for all",
}


@dataclass(frozen=True)
class PackCandidates:
    candidates: list[PackCandidate]
    notes: list[str]  # for PackInputs.notes
    skipped_services: tuple[str, ...]  # scored, but not in the Services enum
    flags: tuple[str, ...]  # e.g. "skipped_service:<name>"


def _r(x: float) -> float:
    return round(x, 3)


def to_pack_candidates(result: RcaResult) -> PackCandidates:
    rows, notes, skipped = [], [], []
    global_flags: set[str] = set()
    for c in result.candidates:
        if c.service not in _SERVICES:
            skipped.append(c.service)
            continue
        rows.append(
            PackCandidate(
                service=c.service,
                score=c.score,
                components=ScoreComponents(
                    A=_r(c.A),
                    O=_r(c.O),
                    T=_r(c.T),
                    E=_r(c.E),
                    K=_r(c.K),
                    C=_r(c.C),
                    D=_r(c.D),
                ),
                onset=c.onset_ts,
            )
        )
        if c.onset_source is not None:
            notes.append(f"{c.service}: onset from {c.onset_source}")
        global_flags.update(f for f in c.flags if f in _GLOBAL_FLAGS)
        local = [f for f in c.flags if f not in _GLOBAL_FLAGS]
        if local:
            notes.append(
                f"{c.service}: {', '.join(f.replace('_', ' ') for f in local)}"
            )
    notes.extend(_GLOBAL_FLAGS[f] for f in sorted(global_flags))
    skipped_t = tuple(sorted(skipped))
    return PackCandidates(
        candidates=rows,
        notes=notes,
        skipped_services=skipped_t,
        flags=tuple(f"skipped_service:{s}" for s in skipped_t),
    )
