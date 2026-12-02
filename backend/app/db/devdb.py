"""Local development database: the `roottrace-pg` container and its `.env` entries.

    python -m app.db.devdb start   # make rt-db
    python -m app.db.devdb stop    # make rt-db-stop

Only ever touches the container named below. `.env` is created from `.env.example`
if missing; otherwise only missing or empty RT_DB_PASSWORD / RT_DATABASE_URL lines
are filled in. Values are never printed.
"""

from __future__ import annotations

import argparse
import os
import secrets
import subprocess
import sys
import time

import psycopg
from sqlalchemy.engine import make_url

from app.config import ENV_FILE, REPO_ROOT

CONTAINER = "roottrace-pg"
VOLUME = "roottrace-pgdata"
IMAGE = "postgres:16"
HOST_PORT = 5434  # 5432 is often taken; shoplite-pg uses 5433
DB_USER = "roottrace"
DB_NAME = "roottrace"


def _read_values(lines: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, _, value = stripped.partition("=")
            values[key.strip()] = value.strip().strip("\"'")
    return values


def _set_value(lines: list[str], key: str, value: str) -> None:
    """Replace the (empty) `key=` line, or append one."""
    for index, line in enumerate(lines):
        if line.strip().partition("=")[0].strip() == key:
            lines[index] = f"{key}={value}"
            return
    lines.append(f"{key}={value}")


def ensure_env() -> tuple[str, str]:
    """Make sure `.env` has the database entries. Returns (password, url)."""
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", ".env"], cwd=REPO_ROOT, check=False
    )
    if ignored.returncode != 0:
        sys.exit("refusing to write secrets: .env is not git-ignored")

    created = not ENV_FILE.exists()
    source = REPO_ROOT / ".env.example" if created else ENV_FILE
    lines = source.read_text(encoding="utf-8").splitlines()
    values = _read_values(lines)

    password = values.get("RT_DB_PASSWORD", "")
    url = values.get("RT_DATABASE_URL", "")
    added: list[str] = []
    if not password:
        # Keep an existing URL and the password in step.
        password = (make_url(url).password if url else None) or secrets.token_hex(24)
        _set_value(lines, "RT_DB_PASSWORD", password)
        added.append("RT_DB_PASSWORD")
    if not url:
        url = (
            f"postgresql+psycopg://{DB_USER}:{password}@localhost:{HOST_PORT}/{DB_NAME}"
        )
        _set_value(lines, "RT_DATABASE_URL", url)
        added.append("RT_DATABASE_URL")

    if created or added:
        if created:
            ENV_FILE.touch(mode=0o600)
        ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
        action = "created" if created else "updated"
        print(f".env {action}; set: {', '.join(added) or 'nothing'}")
    else:
        print(".env already has the database entries")
    return password, url


def _docker(*args: str, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(
        ["docker", *args], env=env, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        sys.exit(f"docker {args[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def _state() -> str | None:
    """'running', 'exited', ... or None if the container does not exist."""
    done = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Status}}", CONTAINER],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout.strip() if done.returncode == 0 else None


def start() -> None:
    password, url = ensure_env()
    state = _state()
    if state is None:
        # Values go through the environment so they stay off the command line.
        env = os.environ | {
            "POSTGRES_USER": DB_USER,
            "POSTGRES_PASSWORD": password,
            "POSTGRES_DB": DB_NAME,
        }
        _docker(
            "run",
            "-d",
            "--name",
            CONTAINER,
            "-p",
            f"127.0.0.1:{HOST_PORT}:5432",
            "-v",
            f"{VOLUME}:/var/lib/postgresql/data",
            "-e",
            "POSTGRES_USER",
            "-e",
            "POSTGRES_PASSWORD",
            "-e",
            "POSTGRES_DB",
            IMAGE,
            env=env,
        )
        print(f"{CONTAINER}: created ({IMAGE}, 127.0.0.1:{HOST_PORT}, volume {VOLUME})")
    elif state != "running":
        _docker("start", CONTAINER)
        print(f"{CONTAINER}: started")
    else:
        print(f"{CONTAINER}: already running")
    _wait_until_ready(url)


def _wait_until_ready(url: str) -> None:
    conninfo = make_url(url).set(drivername="postgresql")
    dsn = conninfo.render_as_string(hide_password=False)
    last_error = "unknown"
    for _ in range(60):
        try:
            with psycopg.connect(dsn, connect_timeout=2):
                print(f"{CONTAINER}: accepting logins")
                return
        except psycopg.OperationalError as err:
            # First line only, and it never contains the password.
            last_error = str(err).strip().splitlines()[0]
            time.sleep(0.5)
    sys.exit(
        f"{CONTAINER} did not accept a login: {last_error}\n"
        f"If the volume {VOLUME} was created with another password, put that password "
        "back into .env (RT_DB_PASSWORD and RT_DATABASE_URL)."
    )


def stop() -> None:
    if _state() == "running":
        _docker("stop", CONTAINER)
        print(f"{CONTAINER}: stopped (data stays in volume {VOLUME})")
    else:
        print(f"{CONTAINER}: not running")


def main() -> None:
    parser = argparse.ArgumentParser(description="RootTrace local database")
    parser.add_argument("command", choices=["start", "stop"])
    args = parser.parse_args()
    start() if args.command == "start" else stop()


if __name__ == "__main__":
    main()
