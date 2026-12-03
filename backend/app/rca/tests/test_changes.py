"""app/rca/changes.py: change proximity C. No network."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from app.rca.changes import proximity
from app.rca.types import ChangeRecord

ONSET = datetime(2026, 12, 3, 10, 4, 25, tzinfo=UTC)


def change(
    service: str, before: timedelta, initial: bool | None = False
) -> ChangeRecord:
    return ChangeRecord(
        service=service, kind="rollout", at=ONSET - before, initial_deploy=initial
    )


def test_thirty_seconds_before_onset():
    r = proximity([change("payment", timedelta(seconds=30))], {"payment": ONSET})
    assert math.isclose(r.c["payment"], math.exp(-0.1))
    (row,) = r.considered
    assert row.precedes_onset and row.counted and row.delta_t_min == 0.5


def test_service_without_onset_gives_zero():
    r = proximity([change("catalog", timedelta(minutes=3))], {"catalog": None})
    assert r.c["catalog"] == 0.0
    (row,) = r.considered
    assert not row.service_has_onset and row.proximity is None and not row.counted


def test_thirty_one_minutes_before_gives_zero():
    r = proximity([change("payment", timedelta(minutes=31))], {"payment": ONSET})
    assert r.c["payment"] == 0.0
    assert r.considered[0].proximity == 0.0 and not r.considered[0].counted


def test_after_onset_gets_no_proximity():
    r = proximity([change("payment", timedelta(seconds=-20))], {"payment": ONSET})
    assert r.c["payment"] == 0.0
    (row,) = r.considered
    assert row.after_onset and not row.precedes_onset and row.proximity is None


def test_initial_deploy_listed_but_excluded():
    r = proximity([change("payment", timedelta(seconds=30), True)], {"payment": ONSET})
    assert r.c["payment"] == 0.0
    (row,) = r.considered
    assert row.initial_deploy is True and not row.counted and row.proximity > 0.9


def test_initial_deploy_unknown_is_counted_and_flagged():
    r = proximity([change("payment", timedelta(minutes=1), None)], {"payment": ONSET})
    assert math.isclose(r.c["payment"], math.exp(-0.2))
    assert r.considered[0].initial_deploy_unknown and r.considered[0].counted


def test_max_over_changes():
    chs = [
        change("payment", timedelta(minutes=10)),
        change("payment", timedelta(minutes=1)),
    ]
    r = proximity(chs, {"payment": ONSET})
    assert math.isclose(r.c["payment"], math.exp(-0.2))
    assert proximity(list(reversed(chs)), {"payment": ONSET}) == r
