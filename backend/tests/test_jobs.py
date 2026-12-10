"""The job queue against real Postgres."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable
from datetime import timedelta

import pytest
from conftest import BACKEND_DIR
from sqlalchemy import func, select, update

from app.db.models import Job
from app.workers.handlers import Registry, register_handlers
from app.workers.jobs import enqueue
from app.workers.loop import (
    backoff_seconds,
    claim_job,
    ensure_recurring,
    recover_stale_jobs,
    run_job,
    worker_loop,
)


def _registry(handlers=None, **every_s) -> Registry:
    """The real registry, or one made of the given handlers."""
    if handlers is None:
        return register_handlers()
    registry = Registry()
    for kind, function in handlers.items():
        registry.add(kind, function, every_s=every_s.get(kind))
    return registry


def _all_jobs(sessions) -> list[Job]:
    with sessions() as session:
        return list(session.scalars(select(Job).order_by(Job.id)))


def _add(sessions, kind: str = "noop", **kwargs) -> int:
    with sessions.begin() as session:
        return enqueue(session, kind, **kwargs).id


def _get(sessions, job_id: int) -> Job:
    with sessions() as session:
        return session.get(Job, job_id)


def _set(sessions, job_id: int, **values) -> None:
    with sessions.begin() as session:
        session.execute(update(Job).where(Job.id == job_id).values(**values))


def _wait_for(condition: Callable[[], bool], timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


def _count(sessions, status: str) -> int:
    with sessions() as session:
        return session.scalar(
            select(func.count()).select_from(Job).where(Job.status == status)
        )


def test_200_jobs_across_4_threads_run_exactly_once(sessions, settings):
    runs: Counter[int] = Counter()
    lock = threading.Lock()

    def counting_noop(ctx):
        with lock:
            runs[ctx.job_id] += 1
        time.sleep(0.005)  # long enough that all four threads take part

    with sessions.begin() as session:
        ids = [enqueue(session, "noop").id for _ in range(200)]

    registry = _registry({"noop": counting_noop})
    stop = threading.Event()
    threads = [
        threading.Thread(
            target=worker_loop,
            args=(sessions, f"test:w{n}", stop, settings, registry),
        )
        for n in range(4)
    ]
    for thread in threads:
        thread.start()
    try:
        _wait_for(lambda: _count(sessions, "done") == 200)
    finally:
        stop.set()
        for thread in threads:
            thread.join(timeout=10)

    assert runs == Counter(ids)  # every job once, none twice
    with sessions() as session:
        jobs = session.scalars(select(Job)).all()
    assert {job.status for job in jobs} == {"done"}
    assert {job.attempts for job in jobs} == {1}
    assert len({job.locked_by for job in jobs}) == 4
    assert all(job.finished_at for job in jobs)


def test_claim_skips_a_row_locked_by_someone_else(sessions):
    first, second = _add(sessions), _add(sessions)
    with sessions.begin() as holder:
        holder.scalars(select(Job).where(Job.id == first).with_for_update()).one()
        assert claim_job(sessions, "test:w1").id == second


def test_claim_order_and_run_after(sessions):
    with sessions.begin() as session:
        now = session.scalar(select(func.now()))
        enqueue(session, "noop", run_after=now + timedelta(hours=1))
        later = enqueue(session, "noop", run_after=now - timedelta(seconds=1)).id
        earlier = enqueue(session, "noop", run_after=now - timedelta(seconds=60)).id
    assert claim_job(sessions, "test:w1").id == earlier
    assert claim_job(sessions, "test:w1").id == later
    assert claim_job(sessions, "test:w1") is None  # the future one is not due


def test_backoff_doubles_up_to_the_cap():
    assert [backoff_seconds(n, 2, 10) for n in range(1, 6)] == [2, 4, 8, 10, 10]


def test_failing_job_is_retried_with_backoff_then_failed(sessions, make_settings):
    settings = make_settings(job_backoff_base_s=30, job_backoff_max_s=600)

    def boom(ctx):
        raise RuntimeError("boom")

    job_id = _add(sessions, "boom", max_attempts=3)
    for attempt, delay in ((1, 30), (2, 60)):
        claimed = claim_job(sessions, "test:w1")
        assert claimed.attempts == attempt
        run_job(sessions, claimed, settings, _registry({"boom": boom}))

        job = _get(sessions, job_id)
        assert (job.status, job.attempts) == ("queued", attempt)
        assert job.error == "RuntimeError: boom"
        assert job.locked_by is None and job.finished_at is None
        with sessions() as session:
            wait = job.run_after - session.scalar(select(func.now()))
        assert delay - 5 < wait.total_seconds() <= delay
        assert claim_job(sessions, "test:w1") is None  # backing off
        _set(sessions, job_id, run_after=func.now())  # skip the wait

    registry = _registry({"boom": boom})
    run_job(sessions, claim_job(sessions, "test:w1"), settings, registry)
    job = _get(sessions, job_id)
    assert (job.status, job.attempts) == ("failed", 3)
    assert job.error == "RuntimeError: boom"
    assert job.finished_at is not None


def test_unknown_kind_fails_immediately(sessions, settings):
    job_id = _add(sessions, "no_such_kind", max_attempts=5)
    run_job(sessions, claim_job(sessions, "test:w1"), settings, _registry())
    job = _get(sessions, job_id)
    assert (job.status, job.attempts) == ("failed", 1)
    assert "unknown job kind" in job.error


def test_stale_running_job_is_recovered(sessions):
    stale = _add(sessions)
    fresh = _add(sessions)
    claim_job(sessions, "dead:w1")
    claim_job(sessions, "alive:w1")
    _set(sessions, stale, locked_at=func.now() - timedelta(hours=1))

    assert recover_stale_jobs(sessions, lock_timeout_s=300) == 1
    job = _get(sessions, stale)
    assert (job.status, job.attempts, job.locked_by) == ("queued", 1, None)
    assert "lock expired" in job.error
    assert _get(sessions, fresh).status == "running"
    assert claim_job(sessions, "test:w2").attempts == 2


def test_stale_job_with_no_attempts_left_fails(sessions):
    job_id = _add(sessions, max_attempts=1)
    claim_job(sessions, "dead:w1")
    _set(sessions, job_id, locked_at=func.now() - timedelta(hours=1))
    recover_stale_jobs(sessions, lock_timeout_s=300)
    job = _get(sessions, job_id)
    assert job.status == "failed" and job.finished_at is not None


def test_worker_that_lost_its_lock_cannot_overwrite_the_rerun(sessions, settings):
    job_id = _add(sessions)
    old = claim_job(sessions, "slow:w1")
    _set(sessions, job_id, locked_at=func.now() - timedelta(hours=1))
    recover_stale_jobs(sessions, lock_timeout_s=300)
    claim_job(sessions, "new:w1")

    run_job(sessions, old, settings, _registry())  # the slow worker finishes late
    job = _get(sessions, job_id)
    assert (job.status, job.locked_by) == ("running", "new:w1")


def test_dedupe_returns_the_active_job(sessions, settings):
    key = "investigate:INC-0001"
    first = _add(sessions, dedupe_key=key)
    assert _add(sessions, dedupe_key=key) == first  # queued
    claimed = claim_job(sessions, "test:w1")
    assert _add(sessions, dedupe_key=key) == first  # running
    run_job(sessions, claimed, settings, _registry())
    assert _add(sessions, dedupe_key=key) != first  # finished: a new one is allowed
    assert _add(sessions) != _add(sessions)  # no key, no dedupe


def test_concurrent_enqueues_with_one_key_create_one_job(sessions):
    start = threading.Barrier(8)
    ids: list[int] = []

    def add() -> None:
        start.wait(timeout=10)
        ids.append(_add(sessions, dedupe_key="investigate:INC-0001"))

    threads = [threading.Thread(target=add) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    assert len(ids) == 8 and len(set(ids)) == 1
    assert _count(sessions, "queued") == 1


def test_registered_kinds_and_stubs(sessions, make_settings):
    settings = make_settings(poll_alerts_enabled=True, poll_alerts_every_s=10)
    registry = register_handlers(settings)
    stubs = {
        "retry_degraded",
    }
    assert set(registry.handlers) == stubs | {
        "close_incidents",
        "dry_run_action",
        "execute_action",
        "health_check",
        "investigate",
        "poll_alerts",
        "reconcile_action",
        "verify_action",
        "noop",
        "sleep",
    }
    assert registry.recurring == {
        "poll_alerts": 10,
        "health_check": 15.0,
        "close_incidents": 60.0,
    }
    off = register_handlers(
        make_settings(poll_alerts_enabled=False, health_check_enabled=False)
    )
    assert off.recurring == {"close_incidents": 60.0}
    for kind in stubs:
        job_id = _add(sessions, kind, max_attempts=1)
        run_job(sessions, claim_job(sessions, "test:w1"), settings, registry)
        job = _get(sessions, job_id)
        assert job.status == "failed"
        assert job.error.startswith("NotImplementedError")


def test_registry_rejects_duplicates_and_bad_intervals():
    registry = Registry()
    registry.add("tick", print, every_s=10)
    with pytest.raises(ValueError, match="duplicate"):
        registry.add("tick", print)
    with pytest.raises(ValueError, match="positive"):
        registry.add("tock", print, every_s=0)
    assert registry.recurring == {"tick": 10}


# ------------------------------------------------------------------ recurring


def test_recurring_job_is_queued_again_after_it_finishes(sessions, settings):
    registry = _registry({"tick": lambda ctx: None}, tick=60)

    ensure_recurring(sessions, registry, settings)
    ensure_recurring(sessions, registry, settings)  # no second copy
    (first,) = _all_jobs(sessions)
    assert (first.status, first.dedupe_key) == ("queued", "recurring:tick")

    claimed = claim_job(sessions, "test:w1")
    ensure_recurring(sessions, registry, settings)  # running counts as scheduled
    assert len(_all_jobs(sessions)) == 1
    run_job(sessions, claimed, settings, registry)

    first, second = _all_jobs(sessions)
    assert (first.status, second.status) == ("done", "queued")
    assert second.dedupe_key == "recurring:tick"
    assert second.run_after - first.finished_at == timedelta(seconds=60)
    assert claim_job(sessions, "test:w1") is None  # not due yet


def test_recurring_job_retries_in_place_and_survives_final_failure(
    sessions, make_settings
):
    settings = make_settings(job_max_attempts=2, job_backoff_base_s=30)

    def boom(ctx):
        raise RuntimeError("boom")

    registry = _registry({"tick": boom}, tick=60)
    ensure_recurring(sessions, registry, settings)

    run_job(sessions, claim_job(sessions, "test:w1"), settings, registry)
    (job,) = _all_jobs(sessions)  # a retry is the same row, not a new run
    assert (job.status, job.attempts) == ("queued", 1)

    _set(sessions, job.id, run_after=func.now())
    run_job(sessions, claim_job(sessions, "test:w1"), settings, registry)
    failed, next_run = _all_jobs(sessions)
    assert (failed.status, next_run.status) == ("failed", "queued")
    assert next_run.attempts == 0


def test_one_off_job_of_a_recurring_kind_does_not_repeat(sessions, settings):
    registry = _registry({"tick": lambda ctx: None}, tick=60)
    _add(sessions, "tick")
    run_job(sessions, claim_job(sessions, "test:w1"), settings, registry)
    assert [job.status for job in _all_jobs(sessions)] == ["done"]


def test_broken_recurring_chain_is_restarted(sessions, make_settings):
    settings = make_settings(job_max_attempts=1)
    registry = _registry({"tick": lambda ctx: None}, tick=60)
    ensure_recurring(sessions, registry, settings)
    crashed = claim_job(sessions, "dead:w1")
    _set(sessions, crashed.id, locked_at=func.now() - timedelta(hours=1))
    recover_stale_jobs(sessions, lock_timeout_s=300)  # fails it: no attempts left

    run_job(sessions, crashed, settings, registry)  # late finish: lock was lost
    assert [job.status for job in _all_jobs(sessions)] == ["failed"]

    ensure_recurring(sessions, registry, settings)
    assert [job.status for job in _all_jobs(sessions)] == ["failed", "queued"]


def test_recurring_job_keeps_running_one_at_a_time(sessions, settings):
    lock = threading.Lock()
    runs: list[int] = []
    active = 0
    most_active = 0

    def tick(ctx):
        nonlocal active, most_active
        with lock:
            active += 1
            most_active = max(most_active, active)
            runs.append(ctx.job_id)
        time.sleep(0.02)
        with lock:
            active -= 1

    registry = _registry({"tick": tick}, tick=0.05)
    ensure_recurring(sessions, registry, settings)
    stop = threading.Event()
    threads = [
        threading.Thread(
            target=worker_loop,
            args=(sessions, f"test:w{n}", stop, settings, registry),
        )
        for n in range(3)
    ]
    for thread in threads:
        thread.start()
    try:
        _wait_for(lambda: len(runs) >= 5)
    finally:
        stop.set()
        for thread in threads:
            thread.join(timeout=10)

    assert most_active == 1 and len(runs) == len(set(runs))
    statuses = [job.status for job in _all_jobs(sessions)]
    assert statuses == ["done"] * len(runs) + ["queued"]


@pytest.mark.parametrize("stop_signal", [signal.SIGINT, signal.SIGTERM])
def test_worker_process_finishes_the_current_job_before_stopping(
    sessions, database_url, stop_signal
):
    job_id = _add(sessions, "sleep", payload={"seconds": 1.5})
    env = os.environ | {
        "RT_ENV": "test",
        "RT_DATABASE_URL": database_url,
        "RT_JOB_POLL_INTERVAL_S": "0.05",
        "RT_POLL_ALERTS_ENABLED": "false",  # no calls to a real Prometheus
    }
    process = subprocess.Popen(
        [sys.executable, "-m", "app.workers", "--concurrency", "2"],
        cwd=BACKEND_DIR,
        env=env,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        _wait_for(lambda: _get(sessions, job_id).status == "running")
        process.send_signal(stop_signal)
        _, log = process.communicate(timeout=20)
    finally:
        process.kill()

    assert process.returncode == 0, log
    assert f"received {stop_signal.name}" in log
    assert "worker stopped cleanly" in log
    assert _get(sessions, job_id).status == "done"
