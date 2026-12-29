"""Child process, run with the shop's own Python: sends requests to one service of the
copy, in process, with the shop tests' stand-in database.

Reads one JSON job on stdin. Its stdout is what the service logs, as in the container.
"""

import json
import sys
from pathlib import Path


def main() -> None:
    job = json.load(sys.stdin)
    root = Path(job["root"]).resolve()
    sys.path[:0] = [str(root), str(root / "tests")]

    from conftest import FakePool
    from fastapi.testclient import TestClient
    from shoplite import main as shop
    from shoplite.config import Settings
    from shoplite.db import DB_SERVICES
    from shoplite.logging import configure_logging

    if not Path(shop.__file__).resolve().is_relative_to(root):
        raise SystemExit(f"the shop was loaded from {shop.__file__}, not from the copy")

    rows = {sku: tuple(row) for sku, row in job["rows"].items()}

    def respond(sql, params):
        row = rows.get(params[0]) if params else None
        return [] if row is None else [row]

    settings = Settings()
    pool = FakePool(respond) if settings.service_name in DB_SERVICES else None
    shop.create_pool = lambda _settings: pool
    configure_logging(
        settings.service_name,
        settings.service_version,
        settings.pod,
        settings.log_level,
    )
    statuses = []
    with TestClient(shop.create_app(settings), raise_server_exceptions=False) as client:
        for method, path, body in job["calls"]:
            statuses.append(client.request(method, path, json=body).status_code)
    Path(job["out"]).write_text(json.dumps(statuses))


if __name__ == "__main__":
    main()
