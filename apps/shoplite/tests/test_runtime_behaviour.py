"""How the services behave under the values held in runtime_state, and at start-up."""

import json
import logging
import os
import subprocess
import sys
import time

import httpx
import pytest
import respx
from test_process import environment, free_port, listening

from shoplite import runtime_state
from shoplite.config import DEFAULT_VERSIONS
from shoplite.startup_notices import STARTUP_SECRETS

CHARGE = {"order_id": 9, "amount_cents": 4998, "currency": "USD"}
ORDER = {"user_id": "u-1001", "sku": "ELE-001", "quantity": 1}
STARTUP_ERROR = "failed to load stock index: segment checksum mismatch"


@pytest.mark.parametrize(("rate", "status"), [(1.0, 500), (0.0, 200)])
def test_charge_outcome_follows_error_rate(start, errors, rate, status):
    client, _ = start("payment")
    runtime_state.update(error_rate=rate)
    assert {client.post("/charge", json=CHARGE).status_code for _ in range(10)} == {status}
    failures = errors()
    assert len(failures) == (10 if status == 500 else 0)
    for record in failures:
        assert record.getMessage() == "charge failed: processor returned HTTP 502"
        assert record.order_id == 9 and record.duration_ms > 0


@pytest.mark.parametrize("delay", [0.0, 0.8])
def test_reserve_sleeps_in_the_database_before_updating(start, delay):
    client, pool = start("inventory", lambda sql, params: [(2499,)])
    runtime_state.update(query_delay_s=delay)
    assert client.post("/reserve", json={"sku": "ELE-001", "quantity": 1}).status_code == 200
    statements = [sql for sql, _ in pool.statements]
    if delay:
        assert pool.statements[0] == ("SELECT pg_sleep(%s)", (0.8,))
        assert statements[1].startswith("UPDATE inventory")
    else:
        assert len(statements) == 1 and statements[0].startswith("UPDATE inventory")


@respx.mock
def test_each_successful_order_grows_the_cache(start):
    client, _ = start("order", lambda sql, params: [(1,)])
    respx.post("http://inventory:8000/reserve").respond(200, json={"unit_price_cents": 5})
    charge = respx.post("http://payment:8000/charge").respond(200, json={})
    runtime_state.update(cache_growth_kb_per_request=16)

    for count in (1, 2, 3):
        assert client.post("/orders", json=ORDER).status_code == 201
        assert runtime_state.cached_bytes() == count * 16 * 1024

    charge.respond(500)
    assert client.post("/orders", json=ORDER).status_code == 502
    assert runtime_state.cached_bytes() == 3 * 16 * 1024  # failures add nothing


@pytest.mark.parametrize("service", DEFAULT_VERSIONS)
def test_one_startup_line_for_three_services(start, caplog, service):
    caplog.set_level(logging.INFO)
    start(service)
    found = [
        (record.levelname, index)
        for record in caplog.records
        for index, value in enumerate(STARTUP_SECRETS)
        if value in record.getMessage()
    ]
    expected = {"order": 0, "gateway": 1, "payment": 2}
    assert found == ([("INFO", expected[service])] if service in expected else [])


def test_startup_values_have_the_expected_shapes():
    url, token, key = STARTUP_SECRETS
    assert url.startswith("postgresql://shoplite_order:")
    assert url.endswith("@postgres:5432/shoplite")
    assert len(token.split(".")) == 3 and all(token.split("."))
    assert key.startswith("AIza") and len(key) == 39


def run_inventory(state_dir) -> tuple[dict, list[str]]:
    env = environment(free_port(), free_port())
    env.update(SERVICE_NAME="inventory", STATE_DIR=str(state_dir), DB_PORT="1")
    return env, [sys.executable, "-m", "shoplite.main"]


def test_marker_persists_and_stops_startup_until_it_expires(tmp_path):
    runtime_state.set_marker(str(tmp_path), 60)
    saved = json.loads((tmp_path / runtime_state.MARKER_NAME).read_text())
    assert 55 < saved["expires_at"] - time.time() <= 60

    env, command = run_inventory(tmp_path)
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)

    assert result.returncode == 1
    assert result.stderr == ""
    (line,) = result.stdout.splitlines()  # nothing was served first
    record = json.loads(line)
    assert (record["level"], record["message"]) == ("ERROR", STARTUP_ERROR)


@pytest.mark.parametrize("state", ["expired", "deleted"])
def test_starts_normally_after_expiry_or_removal(tmp_path, state):
    runtime_state.set_marker(str(tmp_path), -1 if state == "expired" else 60)
    if state == "deleted":
        runtime_state.clear_marker(str(tmp_path))

    env, command = run_inventory(tmp_path)
    process = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, text=True)
    try:
        with httpx.Client(transport=httpx.HTTPTransport(retries=8)) as client:
            assert client.get(f"http://127.0.0.1:{env['PORT']}/healthz").status_code == 200
        process.terminate()
        out, _ = process.communicate(timeout=20)
    finally:
        process.kill()

    assert STARTUP_ERROR not in out
    assert not os.path.exists(tmp_path / runtime_state.MARKER_NAME)
    assert not listening(int(env["PORT"]))
