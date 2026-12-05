"""SSE stream (/api/incidents/{id}/stream) integration tests."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime

import httpx
import pytest
import uvicorn
from sqlalchemy import text

from app.core import events
from app.db.models import Investigation
from app.db.seed import seed_services
from app.ingest.alerts import AlertIn, ingest_alert
from app.investigations.service import report_step, start_investigation
from app.main import create_app

NOW = datetime(2026, 12, 4, 15, 0, 0, tzinfo=UTC)


@pytest.fixture
def live_api(make_settings, sessions) -> Iterator[tuple[str, object]]:
    with sessions.begin() as session:
        seed_services(session)

    settings = make_settings(auto_investigate=False)
    app = create_app(settings)
    app.state.sse_ping_interval_s = 0.15
    app.state.sse_queue_maxsize = 4

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(64)
    port = sock.getsockname()[1]

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # running in a worker thread
    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [sock]}, daemon=True
    )
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{base_url}/api/health", timeout=0.5)
            if r.status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)

    try:
        yield base_url, app
    finally:
        hub = getattr(app.state, "event_hub", None)
        if hub is not None:
            hub.stop(timeout_s=2.0)
        server.should_exit = True
        thread.join(timeout=5.0)
        sock.close()


def _create_incident(sessions, settings, service: str = "payment") -> str:
    with sessions.begin() as session:
        res = ingest_alert(
            session,
            AlertIn(
                name="HighErrorRate",
                service=service,
                severity="critical",
                source="prometheus",
                starts_at=NOW,
            ),
            settings=settings,
            now=NOW,
        )
        return res.incident.id


async def _iter_sse(
    response: httpx.Response,
) -> AsyncIterator[dict]:
    event_id = None
    event_name = None
    data_lines: list[str] = []
    async for line in response.aiter_lines():
        if line == "":
            if data_lines or event_name is not None:
                yield {
                    "id": event_id,
                    "event": event_name,
                    "data": json.loads("\n".join(data_lines)),
                }
            event_id = None
            event_name = None
            data_lines = []
        elif line.startswith(":"):
            yield {"comment": line}
        elif line.startswith("id:"):
            event_id = line[3:].strip()
        elif line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())


@pytest.mark.anyio
async def test_stream_unknown_incident_returns_404(live_api):
    base_url, _ = live_api
    async with httpx.AsyncClient() as client:
        resp = await client.get(f"{base_url}/api/incidents/INC-9999/stream")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "not_found"


@pytest.mark.anyio
async def test_stream_initial_state_filtering_order_and_headers(live_api, sessions):
    base_url, app = live_api
    settings = app.state.settings
    inc1 = _create_incident(sessions, settings, service="payment")
    inc2 = _create_incident(sessions, settings, service="catalog")

    with sessions.begin() as session:
        inv1, _ = start_investigation(session, inc1, settings=settings)
        report_step(session, inv1.id, "collecting")

    async with (
        httpx.AsyncClient(timeout=5.0) as client,
        client.stream("GET", f"{base_url}/api/incidents/{inc1}/stream") as resp,
    ):
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        assert resp.headers["cache-control"] == "no-cache"
        assert resp.headers["x-accel-buffering"] == "no"

        stream = _iter_sse(resp)
        first = await asyncio.wait_for(anext(stream), timeout=2.0)
        assert first["event"] == "investigation.step"
        assert first["data"]["data"]["step"] == "collecting"
        assert first["data"]["incident_id"] == inc1

        # Publish 1 event for inc2 (must be ignored) and 3 for inc1
        with sessions.begin() as session:
            events.publish(
                session,
                inc2,
                events.INVESTIGATION_STEP,
                {
                    "investigation_id": "other",
                    "step": "scoring",
                    "status": "scoring",
                    "detail": None,
                },
            )
        with sessions.begin() as session:
            report_step(session, inv1.id, "scoring")
        with sessions.begin() as session:
            events.publish(
                session,
                inc1,
                events.HYPOTHESIS_UPDATED,
                {
                    "investigation_id": str(inv1.id),
                    "hypothesis_id": "hyp-1",
                    "rank": 1,
                    "status": "evidence_verified",
                },
            )
        with sessions.begin() as session:
            events.publish(
                session,
                inc1,
                events.ACTION_UPDATED,
                events.action_updated_payload("act-1", "approved"),
            )

        received = []
        while len(received) < 3:
            item = await asyncio.wait_for(anext(stream), timeout=2.0)
            if "comment" in item:
                continue
            received.append(item)

        assert [m["event"] for m in received] == [
            "investigation.step",
            "hypothesis.updated",
            "action.updated",
        ]
        assert all(m["data"]["incident_id"] == inc1 for m in received)
        assert all(m["id"] == m["data"]["id"] for m in received)
        assert received[0]["data"]["data"]["step"] == "scoring"
        assert received[1]["data"]["data"]["hypothesis_id"] == "hyp-1"
        assert received[2]["data"]["data"] == {
            "action_id": "act-1",
            "status": "approved",
        }


@pytest.mark.anyio
async def test_stream_sends_ping_when_idle(live_api, sessions):
    base_url, app = live_api
    inc = _create_incident(sessions, app.state.settings)

    t0 = time.monotonic()
    async with (
        httpx.AsyncClient(timeout=5.0) as client,
        client.stream("GET", f"{base_url}/api/incidents/{inc}/stream") as resp,
    ):
        assert resp.status_code == 200
        assert resp.headers["cache-control"] == "no-cache"
        assert resp.headers["connection"] == "keep-alive"
        assert resp.headers["x-accel-buffering"] == "no"

        stream = _iter_sse(resp)
        connected = await asyncio.wait_for(anext(stream), timeout=1.0)
        assert connected == {"comment": ": connected"}
        assert time.monotonic() - t0 < 1.0

        ping = await asyncio.wait_for(anext(stream), timeout=2.0)
        assert ping == {"comment": ": ping"}


@pytest.mark.anyio
async def test_stream_drops_slow_client_without_blocking_others(live_api, sessions):
    base_url, app = live_api
    app.state.sse_queue_maxsize = 2
    inc = _create_incident(sessions, app.state.settings)

    async with (
        httpx.AsyncClient(timeout=5.0) as slow_client,
        httpx.AsyncClient(timeout=5.0) as fast_client,
        slow_client.stream("GET", f"{base_url}/api/incidents/{inc}/stream"),
        fast_client.stream(
            "GET", f"{base_url}/api/incidents/{inc}/stream"
        ) as fast_resp,
    ):
        fast_stream = _iter_sse(fast_resp)

        async def drain_fast(expected: int) -> list[dict]:
            got: list[dict] = []
            while len(got) < expected:
                item = await asyncio.wait_for(anext(fast_stream), timeout=3.0)
                if "comment" not in item:
                    got.append(item)
            return got

        reader = asyncio.create_task(drain_fast(5))
        await asyncio.sleep(0.05)
        for idx in range(5):
            with sessions.begin() as session:
                events.publish(
                    session,
                    inc,
                    events.ACTION_UPDATED,
                    events.action_updated_payload(f"act-{idx}", "proposed"),
                )
        got = await reader
        assert [m["data"]["data"]["action_id"] for m in got] == [
            f"act-{i}" for i in range(5)
        ]


@pytest.mark.anyio
async def test_stream_reconnects_after_listener_drop(live_api, sessions):
    base_url, app = live_api
    settings = app.state.settings
    inc = _create_incident(sessions, settings)
    with sessions.begin() as session:
        inv, _ = start_investigation(session, inc, settings=settings)
        report_step(session, inv.id, "collecting")

    async with (
        httpx.AsyncClient(timeout=5.0) as client,
        client.stream("GET", f"{base_url}/api/incidents/{inc}/stream") as resp,
    ):
        stream = _iter_sse(resp)
        first = await asyncio.wait_for(anext(stream), timeout=2.0)
        assert first["data"]["data"]["step"] == "collecting"

        hub: events.EventHub = app.state.event_hub
        old_pid = hub.listener_pid
        assert old_pid is not None

        # Simulate DB advancing while listener drops
        with sessions.begin() as session:
            row = session.get(Investigation, inv.id)
            row.status = "gemini"
            session.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": old_pid})

        # Should reconnect and push a fresh investigation.step snapshot with status gemini
        refreshed = None
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            item = await asyncio.wait_for(anext(stream), timeout=2.0)
            if "comment" in item:
                continue
            if item["data"]["data"]["status"] == "gemini":
                refreshed = item
                break
        assert refreshed is not None
        assert refreshed["event"] == "investigation.step"
        assert hub.listener_pid is not None and hub.listener_pid != old_pid
