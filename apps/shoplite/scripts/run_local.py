"""Run all six services as local processes. Ctrl+C stops them.

    uv run python scripts/run_local.py

Service logs go to stdout, and each service's lines are also written to
.local/logs/<service>.log, emptied at every start. Messages from this script go to stderr.
Run scripts/db_apply.py first.
"""

import contextlib
import os
import signal
import socket
import subprocess
import sys
import threading
import time

from db_apply import PASSWORD_FILE, ROOT, password_key, read_passwords

from shoplite.db import DB_SERVICES

SERVICES = ("gateway", "auth", "catalog", "order", "payment", "inventory")
# 8000 and 8080 are commonly taken on dev machines (the kind cluster maps 8080).
PORTS = {name: 8101 + index for index, name in enumerate(SERVICES)}
ADMIN_PORTS = {name: 9101 + index for index, name in enumerate(SERVICES)}
LOG_DIR = ROOT / ".local" / "logs"
_terminal = threading.Lock()


def service_env(service: str, passwords: dict[str, str]) -> dict[str, str]:
    env = dict(os.environ)
    for key in ("SERVICE_VERSION", "POD_NAME", "DB_USER", "DB_PASSWORD"):
        env.pop(key, None)  # these differ per service
    # The image sets the same defaults. They are not in the application code.
    env.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "http")
    env.setdefault("OTEL_METRIC_EXPORT_INTERVAL", "10000")
    env.setdefault("OTEL_EXPORTER_OTLP_PROTOCOL", "grpc")
    env.update(
        SERVICE_NAME=service,
        POD_NAME=f"{service}-local",
        BIND_HOST="127.0.0.1",
        PORT=str(PORTS[service]),
        ADMIN_PORT=str(ADMIN_PORTS[service]),
        STATE_DIR=str(ROOT / ".state" / service),
        DB_HOST=env.get("DB_HOST", "localhost"),
        DB_PORT=env.get("DB_PORT", "5433"),
        PYTHONUNBUFFERED="1",
    )
    env.update({f"{name.upper()}_URL": f"http://127.0.0.1:{PORTS[name]}" for name in SERVICES[1:]})
    if service in DB_SERVICES:
        env["DB_PASSWORD"] = passwords[password_key(service)]
    return env


def say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def ports_in_use() -> list[int]:
    busy = []
    for port in (*PORTS.values(), *ADMIN_PORTS.values()):
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                busy.append(port)
    return busy


def open_log(service: str):
    log = (LOG_DIR / f"{service}.log").open("ab")  # append mode: writers never leave gaps
    log.truncate(0)
    return log


def copy_output(stream, log) -> None:
    """Copy one service's stdout, whole lines at a time, to its log file and the terminal."""
    with log:
        for line in stream:
            log.write(line)
            log.flush()
            # A closed terminal pipe must not stop the draining, or the service would block.
            with _terminal, contextlib.suppress(OSError):
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()


def main() -> None:
    passwords = read_passwords()
    if any(password_key(service) not in passwords for service in DB_SERVICES):
        sys.exit(f"{PASSWORD_FILE} is missing or incomplete: run scripts/db_apply.py first")

    # Checked before the logs are emptied, so a second copy cannot wipe the first one's.
    if busy := ports_in_use():
        sys.exit(f"ports already in use: {busy}. Is ShopLite already running? Nothing started.")

    stopping = False

    def stop(sig, frame) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    # Own session each, so a terminal Ctrl+C reaches only this script, which then
    # sends every service a single SIGTERM.
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    running = {
        service: subprocess.Popen(
            [sys.executable, "-m", "shoplite.main"],
            cwd=ROOT,
            env=service_env(service, passwords),
            stdout=subprocess.PIPE,
            start_new_session=True,
        )
        for service in SERVICES
    }
    copiers = [
        threading.Thread(
            target=copy_output, args=(process.stdout, open_log(service)), daemon=True
        )
        for service, process in running.items()
    ]
    for copier in copiers:
        copier.start()
    for service in SERVICES:
        say(f"{service:<10} http://127.0.0.1:{PORTS[service]}  admin {ADMIN_PORTS[service]}")

    while running and not stopping:
        time.sleep(0.2)
        for service, process in list(running.items()):
            if process.poll() is not None:
                say(f"{service} exited with code {process.returncode}")
                del running[service]

    for process in running.values():
        process.terminate()
    for service, process in running.items():
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            say(f"{service} did not stop in 10 s, killing it")
            process.kill()
            process.wait()
    for copier in copiers:
        copier.join(timeout=5)  # the last lines are still in the pipes

    if not stopping:
        sys.exit(1)


if __name__ == "__main__":
    main()
