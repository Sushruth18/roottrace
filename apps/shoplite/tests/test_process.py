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
            assert client.get(f"http://127.0.0.1:{admin_port}/state").status_code == 200
            bad = client.post(f"http://127.0.0.1:{admin_port}/state", json={"x": 1})
            assert bad.status_code == 422
        with socket.create_connection(("127.0.0.1", admin_port)) as sock:
            sock.sendall(b"not http at all\r\n\r\n")
            while sock.recv(1024):
                pass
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
    for trace_of_admin in (str(admin_port), "/state", "Invalid HTTP request"):
        assert trace_of_admin not in out
    # One server's worth of life-cycle lines, not two.
    assert [r["message"] for r in records].count("Application startup complete.") == 1


@pytest.mark.parametrize(("taken", "logged"), [("PORT", 1), ("ADMIN_PORT", 0)])
def test_port_in_use_exits_nonzero(taken, logged):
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
    assert len(errors) == logged  # the admin server never logs, even this
    assert all("address already in use" in message for message in errors)
