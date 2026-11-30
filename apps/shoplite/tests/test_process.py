"""Runs the real entry point, which in-process tests do not cover."""

import json
import os
import socket
import subprocess
import sys

import httpx
import pytest


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def environment(port: int, admin_port: int) -> dict[str, str]:
    return dict(
        os.environ,
        SERVICE_NAME="auth",
        BIND_HOST="127.0.0.1",
        PORT=str(port),
        ADMIN_PORT=str(admin_port),
    )


def listening(port: int) -> bool:
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) == 0


def test_serves_both_ports_logs_only_json_and_stops_on_sigterm():
    port, admin_port = free_port(), free_port()
    process = subprocess.Popen(
        [sys.executable, "-m", "shoplite.main"],
        env=environment(port, admin_port),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        transport = httpx.HTTPTransport(retries=8)  # waits out start-up, with backoff
        with httpx.Client(transport=transport) as client:
            assert client.get(f"http://127.0.0.1:{port}/healthz").status_code == 200
            assert client.get(f"http://127.0.0.1:{admin_port}/").status_code == 404
        process.terminate()
        out, err = process.communicate(timeout=15)
    finally:
        process.kill()

    assert process.returncode == 0
    assert err == ""
    records = [json.loads(line) for line in out.splitlines()]
    assert "uvicorn.error" in {record["logger"] for record in records}
    assert [r["path"] for r in records if r["logger"] == "shoplite.access"] == ["/healthz"]
    assert not listening(port) and not listening(admin_port)


@pytest.mark.parametrize("taken", ["PORT", "ADMIN_PORT"])
def test_port_in_use_exits_with_a_json_error(taken):
    env = environment(free_port(), free_port())
    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", int(env[taken])))
        blocker.listen()
        result = subprocess.run(
            [sys.executable, "-m", "shoplite.main"],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    assert result.returncode == 1
    assert result.stderr == ""
    records = [json.loads(line) for line in result.stdout.splitlines()]
    errors = [record["message"] for record in records if record["level"] == "ERROR"]
    assert len(errors) == 1 and "address already in use" in errors[0]
