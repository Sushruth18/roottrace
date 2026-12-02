"""Run every query in deploy/observability/queries.yaml and report PASS / FAIL / SKIP.

    uv run --no-project --with pyyaml python deploy/observability/check_queries.py [--service obs-smoke]
    (or: make obs-queries [SERVICE=obs-smoke])

Exit 0 when nothing failed (skipped queries do not count as failures), 1 otherwise.
Needs traffic for the service in the last 15 minutes (make obs-smoke, or ShopLite's load generator).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from string import Template
from typing import Any

import yaml

HOSTS = {
    "prometheus": "http://localhost:9090",
    "loki": "http://localhost:3100",
    "jaeger": "http://localhost:16686",
}
WINDOW_S = 15 * 60
QUERIES = Path(__file__).with_name("queries.yaml")


def rfc3339(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def dig(data: Any, path: str) -> Any:
    for part in path.split(".") if path else []:
        if isinstance(data, list):
            data = data[int(part)] if part.isdigit() and int(part) < len(data) else None
        elif isinstance(data, dict):
            data = data.get(part)
        else:
            return None
    return data


def fill(value: Any, env: dict[str, str]) -> Any:
    if isinstance(value, str):
        return Template(value).safe_substitute(env)
    if isinstance(value, dict):
        return {k: fill(v, env) for k, v in value.items()}
    return value


def fetch(url: str) -> tuple[int, Any, str]:
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            body = resp.read().decode()
            return resp.status, json.loads(body), ""
    except urllib.error.HTTPError as exc:
        return exc.code, None, exc.read().decode(errors="replace")[:200]
    except (OSError, ValueError) as exc:
        return 0, None, str(exc)[:200]


def run_one(q: dict, env: dict[str, str]) -> tuple[str, str]:
    if q.get("skip"):
        return "SKIP", str(q["skip"])
    path = fill(q["path"], env)
    if "$" in path:
        return "FAIL", f"unfilled variable in path {path}"
    params = {k: str(v) for k, v in fill(q.get("params") or {}, env).items()}
    url = HOSTS[q["api"]] + path + ("?" + urllib.parse.urlencode(params) if params else "")
    status, data, err = fetch(url)
    if status != 200 or data is None:
        return "FAIL", f"HTTP {status} {err}".strip()
    if isinstance(data, dict) and data.get("status") not in (None, "success"):
        return "FAIL", f"status={data.get('status')} {data.get('error', '')}"
    result = dig(data, q.get("result", ""))
    for var, dotted in (q.get("export") or {}).items():
        value = dig(data, dotted)
        if value:
            env[var] = str(value)
    size = len(result) if isinstance(result, (list, dict)) else (0 if result is None else 1)
    expect = fill(q.get("expect", "ok"), env)
    if expect == "ok":
        return "PASS", f"{size} item(s)"
    if expect == "non_empty":
        return ("PASS", f"{size} item(s)") if size else ("FAIL", "empty result")
    if expect.startswith("contains:"):
        needle = expect.split(":", 1)[1]
        found = needle in json.dumps(result)
        return ("PASS", f"contains {needle}") if found else ("FAIL", f"{needle} not in result")
    return "FAIL", f"unknown expect '{expect}'"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--service", default="obs-smoke")
    args = ap.parse_args()

    now = time.time()
    env = {
        "service": args.service,
        "start": rfc3339(now - WINDOW_S),
        "end": rfc3339(now + 60),
        "start_unix": str(int(now - WINDOW_S)),
        "end_unix": str(int(now)),
        "end_ms": str(int(now * 1000)),
        "window_ms": str(WINDOW_S * 1000),
    }
    queries = yaml.safe_load(QUERIES.read_text())["queries"]
    counts = {"PASS": 0, "FAIL": 0, "SKIP": 0}
    print(f"queries.yaml: {len(queries)} queries, service={args.service}, window=15m\n")
    print(f"{'RESULT':6}  {'ID':30}  DETAIL")
    for q in queries:
        verdict, detail = run_one(q, env)
        counts[verdict] += 1
        print(f"{verdict:6}  {q['id']:30}  {detail}")
    print(f"\n{counts['PASS']} passed, {counts['FAIL']} failed, {counts['SKIP']} skipped")
    return 1 if counts["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
