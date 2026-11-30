"""Create the ShopLite database on a local Postgres and apply sql/init.sql and sql/seed.sql.

    PGPASSWORD=<superuser password> uv run python scripts/db_apply.py

Connects as PGUSER (default postgres) to DB_HOST:DB_PORT (default localhost:5433).
Service role passwords are generated once into .local/db.env (git-ignored).
"""

import os
import secrets
import sys
from pathlib import Path

import psycopg
from psycopg import sql

from shoplite.db import DB_SERVICES

ROOT = Path(__file__).resolve().parent.parent
PASSWORD_FILE = ROOT / ".local" / "db.env"


def password_key(service: str) -> str:
    return f"{service.upper()}_DB_PASSWORD"


def read_passwords() -> dict[str, str]:
    if not PASSWORD_FILE.exists():
        return {}
    lines = PASSWORD_FILE.read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


def ensure_passwords() -> dict[str, str]:
    passwords = read_passwords()
    for service in sorted(DB_SERVICES):
        passwords.setdefault(password_key(service), secrets.token_urlsafe(24))
    PASSWORD_FILE.parent.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(PASSWORD_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.writelines(f"{key}={value}\n" for key, value in sorted(passwords.items()))
    return passwords


def main() -> None:
    host = os.environ.get("DB_HOST", "localhost")
    port = int(os.environ.get("DB_PORT", "5433"))
    dbname = os.environ.get("DB_NAME", "shoplite")
    server = {"host": host, "port": port, "user": os.environ.get("PGUSER", "postgres")}

    try:
        with psycopg.connect(**server, dbname="postgres", autocommit=True) as conn:
            exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,))
            if exists.fetchone() is None:
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
                print(f"created database {dbname}")
    except psycopg.OperationalError as exc:
        sys.exit(f"cannot connect to Postgres on {host}:{port} (is PGPASSWORD set?)\n{exc}")

    passwords = ensure_passwords()
    # One transaction: either everything below is applied or nothing is.
    with psycopg.connect(**server, dbname=dbname) as conn:
        for name in ("init.sql", "seed.sql"):
            conn.execute((ROOT / "sql" / name).read_text())
            print(f"applied sql/{name}")
        for service in sorted(DB_SERVICES):
            role = f"shoplite_{service}"
            # Hashed on the client, so the password never reaches the server log.
            hashed = conn.pgconn.encrypt_password(
                passwords[password_key(service)].encode(), role.encode(), b"scram-sha-256"
            ).decode()
            conn.execute(
                sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(hashed)
                )
            )
        products = conn.execute("SELECT count(*) FROM products").fetchone()[0]

    print(f"{dbname} ready on {host}:{port}: {products} products")
    print(f"service role passwords: {PASSWORD_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
