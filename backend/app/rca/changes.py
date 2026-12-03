"""Change proximity (blueprint: C).

For each change on service s before its onset, with dt in minutes between 0 and 30:
C(s) = max exp(-dt / 5). A service with no onset has C = 0. Changes after the onset
get no proximity. initial_deploy True is listed but not counted; None is counted
and flagged.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from datetime import datetime

from app.rca import config
from app.rca.types import ChangeProximity, ChangeRecord, ConsideredChange


def _key(ch: ChangeRecord) -> tuple:
    return (
        ch.at,
        ch.service,
        ch.kind,
        ch.revision if ch.revision is not None else -1,
        ch.commit or "",
        ch.old_version or "",
        ch.new_version or "",
        {True: 2, False: 1, None: 0}[ch.initial_deploy],
    )


def proximity(
    changes: Iterable[ChangeRecord], onsets: Mapping[str, datetime | None]
) -> ChangeProximity:
    max_min = config.CHANGE_PROXIMITY_MAX.total_seconds() / 60
    decay_min = config.CHANGE_DECAY.total_seconds() / 60
    c: dict[str, float] = {s: 0.0 for s in onsets}
    rows = []
    for ch in sorted(changes, key=_key):
        c.setdefault(ch.service, 0.0)
        onset = onsets.get(ch.service)
        has = onset is not None
        dt = (onset - ch.at).total_seconds() / 60 if has else None
        precedes = has and dt >= 0
        after = has and dt < 0
        prox = None
        if precedes:
            prox = math.exp(-dt / decay_min) if dt <= max_min else 0.0
        counted = bool(precedes and prox and ch.initial_deploy is not True)
        if counted:
            c[ch.service] = max(c[ch.service], prox)
        rows.append(
            ConsideredChange(
                service=ch.service,
                kind=ch.kind,
                at=ch.at,
                delta_t_min=round(dt, 3) if dt is not None else None,
                proximity=prox,
                service_has_onset=has,
                precedes_onset=precedes,
                after_onset=after,
                initial_deploy=ch.initial_deploy,
                initial_deploy_unknown=ch.initial_deploy is None,
                counted=counted,
            )
        )
    return ChangeProximity(c=dict(sorted(c.items())), considered=tuple(rows))
