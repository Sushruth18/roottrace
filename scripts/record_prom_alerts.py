#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx"]
# ///
"""Dev tool: record Prometheus /api/v1/alerts replies over time, for poller tests.

    uv run scripts/record_prom_alerts.py --seconds 660 --out alerts.json

The output is a list with one entry per poll: the reply exactly as Prometheus gave it,
plus "polled_at" (UTC). A failed poll is {"polled_at", "error"}. Read only (GET). The
file is rewritten after every poll, so stopping early keeps what was recorded.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seconds", type=float, required=True, help="how long")
    parser.add_argument("--interval", type=float, default=10.0, help="default 10")
    parser.add_argument("--out", type=Path, required=True, help="JSON file to write")
    parser.add_argument("--url", default="http://localhost:9090/api/v1/alerts")
    args = parser.parse_args()

    polls: list[dict] = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    with httpx.Client(timeout=5.0, trust_env=False) as client:
        while (due := len(polls) * args.interval) <= args.seconds:
            time.sleep(max(0.0, start + due - time.monotonic()))
            polled_at = datetime.now(UTC).isoformat(timespec="milliseconds")
            entry: dict = {"polled_at": polled_at.replace("+00:00", "Z")}
            try:
                response = client.get(args.url)
                response.raise_for_status()
                entry |= response.json()
                alerts = entry.get("data", {}).get("alerts", [])
                seen = ", ".join(
                    f"{a['labels'].get('alertname')}/"
                    f"{a['labels'].get('service_name')}={a.get('state')}"
                    for a in alerts
                )
            except (httpx.HTTPError, ValueError) as exc:
                entry["error"] = type(exc).__name__
                seen = f"ERROR {entry['error']}"
            polls.append(entry)
            args.out.write_text(json.dumps(polls, indent=1) + "\n")
            print(f"{entry['polled_at']}  {seen or '-'}", flush=True)
    print(f"{len(polls)} polls written to {args.out}")


if __name__ == "__main__":
    main()
