"""Transaction-scoped internal events: PG NOTIFY + structured commit logs + SSE hub.

Events are published inside the caller's SQLAlchemy Session transaction via
``SELECT pg_notify('rt_events', ...)``. PostgreSQL buffers NOTIFY until COMMIT
and discards it on ROLLBACK; structured log lines follow the same guarantee via
Session ``after_commit`` / ``after_rollback`` listeners.

``EventHub`` runs a single sync ``psycopg`` LISTEN connection on a background
daemon thread per API process and fans out matching events to per-client
bounded ``asyncio.Queue`` instances via ``loop.call_soon_threadsafe(...)``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import psycopg
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

CHANNEL = "rt_events"
MAX_NOTIFY_BYTES = 7500  # well below PostgreSQL's 8000-byte NOTIFY limit
_PENDING_EVENTS = "rt_core_pending_events"

# Fixed blueprint event names (consumed by SSE).
INVESTIGATION_STEP = "investigation.step"
HYPOTHESIS_UPDATED = "hypothesis.updated"
ACTION_UPDATED = "action.updated"

BLUEPRINT_EVENT_NAMES = (
    INVESTIGATION_STEP,
    HYPOTHESIS_UPDATED,
    ACTION_UPDATED,
)


@event.listens_for(Session, "after_commit")
def _log_committed_events(session: Session) -> None:
    for event_name, payload in session.info.pop(_PENDING_EVENTS, ()):
        logger.info("%s %s", event_name, payload)


@event.listens_for(Session, "after_rollback")
def _discard_rolled_back_events(session: Session) -> None:
    session.info.pop(_PENDING_EVENTS, None)


def _utc_iso(at: datetime | None = None) -> str:
    value = at or datetime.now(UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def action_updated_payload(action_id: str, status: str) -> dict[str, str]:
    """Event data shape for ``action.updated`` (no producer yet)."""
    return {"action_id": str(action_id), "status": status}


def publish(
    session: Session,
    incident_id: str,
    event_name: str,
    data: dict[str, Any],
    *,
    at: datetime | None = None,
) -> dict[str, Any]:
    """Emit a small event on PG channel ``rt_events`` and log it on commit.

    Must be called inside an active transaction; if the caller rolls back,
    PostgreSQL discards the NOTIFY and the commit log listener discards the log.
    """
    envelope: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "incident_id": incident_id,
        "event": event_name,
        "data": data,
        "at": _utc_iso(at),
    }
    payload = json.dumps(envelope, sort_keys=True, separators=(",", ":"), default=str)
    size = len(payload.encode("utf-8"))
    if size > MAX_NOTIFY_BYTES:
        raise ValueError(
            f"event payload for {event_name!r} is {size} bytes (max {MAX_NOTIFY_BYTES})"
        )

    session.execute(
        text("SELECT pg_notify(:channel, :payload)"),
        {"channel": CHANNEL, "payload": payload},
    ).close()
    session.info.setdefault(_PENDING_EVENTS, []).append((event_name, payload))
    return envelope


# ------------------------------------------------------------------ LISTEN hub


@dataclass(eq=False)
class Subscriber:
    incident_id: str
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[dict[str, Any] | None]
    closed: bool = field(default=False)


class EventHub:
    """One PG LISTEN connection per API process, fanning out to asyncio queues.

    Uses a sync ``psycopg`` connection on a daemon thread and delivers messages
    via ``loop.call_soon_threadsafe`` so it works identically on Linux/WSL2 and
    native Windows (where ProactorEventLoop breaks psycopg async).
    """

    def __init__(
        self,
        database_url: str,
        *,
        initial_backoff_s: float = 0.1,
        max_backoff_s: float = 5.0,
    ) -> None:
        self._dsn = (
            make_url(database_url)
            .set(drivername="postgresql")
            .render_as_string(hide_password=False)
        )
        self._initial_backoff_s = initial_backoff_s
        self._max_backoff_s = max_backoff_s
        self._lock = threading.Lock()
        self._subscribers: set[Subscriber] = set()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._conn: psycopg.Connection[Any] | None = None
        self.listener_pid: int | None = None

    def start(self, wait_timeout_s: float = 2.0) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._ready.clear()
            self._thread = threading.Thread(
                target=self._listen_loop,
                name="rt-pg-listen",
                daemon=True,
            )
            self._thread.start()
        self._ready.wait(timeout=wait_timeout_s)

    def stop(self, timeout_s: float = 2.0) -> None:
        self._stop.set()
        with self._lock:
            conn = self._conn
            thread = self._thread
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout_s)
        with self._lock:
            subs = list(self._subscribers)
            self._subscribers.clear()
        for sub in subs:
            self._enqueue_close(sub)

    def subscribe(
        self,
        incident_id: str,
        loop: asyncio.AbstractEventLoop,
        *,
        maxsize: int = 64,
    ) -> Subscriber:
        self.start()
        sub = Subscriber(
            incident_id=incident_id,
            loop=loop,
            queue=asyncio.Queue(maxsize=maxsize),
        )
        with self._lock:
            self._subscribers.add(sub)
        return sub

    def unsubscribe(self, sub: Subscriber) -> None:
        sub.closed = True
        with self._lock:
            self._subscribers.discard(sub)

    def _enqueue_close(self, sub: Subscriber) -> None:
        def _close() -> None:
            sub.closed = True
            with contextlib.suppress(asyncio.QueueEmpty):
                sub.queue.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                sub.queue.put_nowait(None)

        with contextlib.suppress(RuntimeError):
            sub.loop.call_soon_threadsafe(_close)

    def _dispatch(self, envelope: dict[str, Any]) -> None:
        incident_id = envelope.get("incident_id")
        is_reconnect = bool(envelope.get("_reconnect"))
        with self._lock:
            targets = [
                sub
                for sub in self._subscribers
                if not sub.closed and (is_reconnect or sub.incident_id == incident_id)
            ]
        for sub in targets:
            self._deliver(sub, envelope)

    def _deliver(self, sub: _SubscriberAlias, item: dict[str, Any]) -> None:
        def _put() -> None:
            if sub.closed:
                return
            try:
                sub.queue.put_nowait(item)
            except asyncio.QueueFull:
                logger.warning(
                    "sse: dropping slow subscriber for incident %s", sub.incident_id
                )
                self.unsubscribe(sub)
                with contextlib.suppress(asyncio.QueueEmpty):
                    sub.queue.get_nowait()
                with contextlib.suppress(asyncio.QueueFull):
                    sub.queue.put_nowait(None)

        with contextlib.suppress(RuntimeError):
            sub.loop.call_soon_threadsafe(_put)

    def _listen_loop(self) -> None:
        backoff = self._initial_backoff_s
        connected_before = False
        while not self._stop.is_set():
            try:
                with psycopg.connect(
                    self._dsn, autocommit=True, connect_timeout=5
                ) as conn:
                    with self._lock:
                        self._conn = conn
                        self.listener_pid = conn.info.backend_pid
                    conn.execute(f"LISTEN {CHANNEL};")
                    self._ready.set()
                    backoff = self._initial_backoff_s
                    if connected_before:
                        logger.info("sse: PG LISTEN reconnected; refreshing clients")
                        self._dispatch({"_reconnect": True})
                    connected_before = True

                    while not self._stop.is_set():
                        for notify in conn.notifies(timeout=0.25):
                            try:
                                envelope = json.loads(notify.payload)
                            except json.JSONDecodeError:
                                logger.warning("sse: ignoring malformed notify payload")
                                continue
                            if isinstance(envelope, dict):
                                self._dispatch(envelope)
                        # Probe connection health when idle so terminated sockets are caught promptly.
                        if conn.closed:
                            break
                        conn.execute("SELECT 1")
            except (psycopg.Error, OSError) as exc:
                if self._stop.is_set():
                    break
                logger.warning("sse: PG LISTEN disconnected (%s)", type(exc).__name__)
            finally:
                with self._lock:
                    self._conn = None
                    self.listener_pid = None
            if not self._stop.is_set():
                self._stop.wait(backoff)
                backoff = min(backoff * 2, self._max_backoff_s)


_SubscriberAlias = Subscriber
