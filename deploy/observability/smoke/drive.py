"""Traffic driver for obs-smoke. Runs inside the pod (kubectl exec), stdlib only.

    python drive.py --mode ok|error|slow --rps 20 --seconds 60

ok    : all /ok
error : 30 % /error, rest /ok      (5xx ratio well above 5 %)
slow  : 60 % /slow?ms=1200, rest /ok  (p95 well above 800 ms)
"""

from __future__ import annotations

import argparse
import random
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

BASE = "http://127.0.0.1:8000"


def pick(mode: str, rnd: random.Random) -> str:
    if mode == "error" and rnd.random() < 0.30:
        return "/error"
    if mode == "slow" and rnd.random() < 0.60:
        return "/slow?ms=1200"
    return "/ok"


def call(path: str) -> int:
    try:
        with urllib.request.urlopen(BASE + path, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except OSError:
        return 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["ok", "error", "slow"], default="ok")
    ap.add_argument("--rps", type=float, default=20)
    ap.add_argument("--seconds", type=float, default=60)
    args = ap.parse_args()

    rnd = random.Random(42)
    counts: Counter[int] = Counter()
    futures = []
    gap = 1.0 / args.rps
    end = time.monotonic() + args.seconds
    next_at = time.monotonic()
    with ThreadPoolExecutor(max_workers=64) as pool:
        while time.monotonic() < end:
            futures.append(pool.submit(call, pick(args.mode, rnd)))
            next_at += gap
            time.sleep(max(0.0, next_at - time.monotonic()))
        for f in futures:
            counts[f.result()] += 1
    print(f"drive mode={args.mode} requests={sum(counts.values())} by_status={dict(sorted(counts.items()))}", flush=True)


if __name__ == "__main__":
    main()
