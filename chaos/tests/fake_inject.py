"""Stand-in for inject.py in the batch tests: plays the next step for its --scenario.

Environment (set by the tests):
  FAKE_INJECT_SCRIPT  JSON {scenario: [step, ...]}, one step per call with that scenario
  FAKE_INJECT_CALLS   every call's argv is appended here (one JSON list per line)
  FAKE_CLOCK          the tests' fake wall clock, epoch seconds
  FAKE_BUNDLE_DIR, FAKE_GT_DIR   where a finished run leaves its bundle and record file

Steps ({"do": ...}): "guard" (refused by the quiet-baseline check; wait_s, until_text),
"ok", "leak" (the bundle holds LEAKWORD), "nobundle" (capture failed), "fail" (injected,
then an error; clear_failed: true leaves the run open). The text mimics inject.py and
app.telemetry.capture.
"""

import gzip
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path


def hms(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).strftime("%H:%M:%S") + "Z"


def iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def main() -> int:
    argv = sys.argv[1:]
    scenario = argv[argv.index("--scenario") + 1]
    calls = Path(os.environ["FAKE_INJECT_CALLS"])
    lines = calls.read_text().splitlines() if calls.exists() else []
    earlier = [json.loads(line) for line in lines]
    with calls.open("a") as handle:
        handle.write(json.dumps(argv) + "\n")
    n = sum(1 for a in earlier if a[a.index("--scenario") + 1] == scenario)
    steps = json.loads(Path(os.environ["FAKE_INJECT_SCRIPT"]).read_text()).get(scenario, [])
    if n >= len(steps):
        print(f"inject: fake has no step {n} for {scenario}", file=sys.stderr)
        return 1
    step = steps[n]
    now = float(Path(os.environ["FAKE_CLOCK"]).read_text())
    print(f"baseline from {iso(now - 180)} for 180 s", flush=True)

    if step["do"] == "guard":
        until = step.get("until_text") or hms(now + step.get("wait_s", 46 * 60))
        print(f"inject: baseline not quiet in shop between {iso(now - 2700)} and {iso(now)} "
              "(the bundle's window before the injection):\n"
              f"  gateway: 1 HTTP 504 answer(s) (5xx) at {hms(now - 300)}\n"
              f"  order: 2 error trace(s) in Jaeger at {hms(now - 320)}..{hms(now - 300)}\n"
              "45 minutes of quiet are required before the injection (30 of baseline + 15 of "
              f"incident window); latest finding at {hms(now - 300)}: wait at least 46 min "
              f"(until {until}), longer if anything new happens\n"
              "not injecting: this would be unrelated evidence in the bundle. Wait, or pass "
              "--allow-noisy-baseline", file=sys.stderr)
        return 1

    run_id = step["run_id"]
    print(f"{run_id}: injected at {iso(now)}; waiting for the rollout")
    print(f"{run_id}: rollout complete at {iso(now + 20)}, something")
    if step["do"] == "fail":
        if not step.get("clear_failed"):
            print(f"{run_id}: cleared at {iso(now + 30)}, back to: something")
        print(f"inject: {step.get('error', 'not ready 300 s after the clear')}", file=sys.stderr)
        return 1

    bundle = Path(os.environ["FAKE_BUNDLE_DIR"]) / f"{run_id}.json.gz"
    record = Path(os.environ["FAKE_GT_DIR"]) / f"{run_id}.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"run_id": run_id, "root_cause_service": "SENTINEL-RECORD"}))
    if step["do"] == "nobundle":
        print(f"warning: {run_id}: capture failed (exit status 1); the run goes on",
              file=sys.stderr)
    else:
        bundle.parent.mkdir(parents=True, exist_ok=True)
        body = {"run_id": run_id, "text": "LEAKWORD" if step["do"] == "leak" else "fine"}
        bundle.write_bytes(gzip.compress(json.dumps(body).encode()))
        print(f"{run_id}: capturing telemetry to {bundle}")
        print("\n".join([
            f"bundle: {bundle} (1234 bytes)", f"run_id: {run_id}",
            f"window: {iso(now - 2400)} .. {iso(now + 300)} (45 min)",
            f"first alert: {iso(now + 120)}",
            "health: jaeger=ok, kubernetes=ok, loki=ok, prometheus=ok",
            "changes: 1",
            f"  {iso(now + 1)[:19]}Z payment rollout revision=4 commit=abc",
            "unavailable: " + step.get("unavailable", ""),
            "gaps: 0",
            "log lines with planted fake secrets: 3",
            "leak scan: clean",
            "replay check: collect_raw on the bundle is identical",
            "raw digest: 0123abcd",
        ]))
    print(f"{run_id}: cleared at {iso(now + 330)}, back to: something")
    print("recover: 120 s")
    print(f"{run_id}: done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
