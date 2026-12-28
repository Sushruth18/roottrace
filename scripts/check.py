#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""One read-only health table of the demo machine: make check, make check-demo.

    uv run scripts/check.py [--demo]

Exit 0 only if every required row is OK; INFO rows never fail. A required row that cannot be
read is FAIL. --demo also requires the demo alert profile and enough Flash calls left today.

Read only: docker inspect, kubectl get, the two admin-port reads chaos/batch.py's preflight
does (kubectl exec: GET /state and a file-exists test), HTTP GETs, pgrep, the call log
.cache/llm_calls.jsonl, and the modification time (never the content) of the files under
secrets/. .env is not read: export RT_MODEL_INVESTIGATE to name the model, otherwise the model
of the last investigation call is used.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "chaos"))
sys.path.insert(0, str(ROOT / "scripts"))
import alert_profile
import batch  # chaos/: the preflight's read-only probes
import inject

CONTAINERS = ("roottrace-control-plane", "shoplite-pg", "roottrace-pg")
NAMESPACES = ("shop", "observability", "loadgen")  # must have pods
SHOP_DIR = ROOT / "deploy" / "shop"
CHAOS_RESOURCES = ",".join(f"{kind}.chaos-mesh.org"
                           for kind in ("networkchaos", "podchaos", "stresschaos"))
# Every request of the load generator enters through the gateway.
RPS_QUERY = ('sum(rate(http_server_request_duration_seconds_count{k8s_namespace_name="shop",'
             'service_name="gateway"}[2m]))')
MIN_RPS = 5.0
WORKER_PATTERN = r"python[0-9.]* -m app\.workers"
WATCHER_PATTERN = r"python[0-9.]* -m app\.ingest\.change_watcher"
TOKEN_FILES = ("secrets/roottrace-reader.kubeconfig", "secrets/roottrace-executor.kubeconfig")
MAX_TOKEN_AGE_S = 20 * 3600  # the tokens last 24 h (scripts/make_kubeconfigs.sh)
LIMITS_PATH = ROOT / "backend" / "app" / "ai" / "limits.toml"
CALL_LOG = Path(os.environ.get("RT_LLM_CALL_LOG") or ROOT / ".cache" / "llm_calls.jsonl")
# As backend/app/ai/llm_calls.py SENT_STATUSES and llm_policy.py's quota day.
SENT_STATUSES = {"ok", "http_error", "timeout", "transport_error", "invalid_output"}
QUOTA_ZONE = ZoneInfo("America/Los_Angeles")
DEMO_MIN_FLASH_CALLS = 5

OK, FAIL, INFO = "OK", "FAIL", "INFO"


@dataclass(frozen=True)
class Row:
    status: str
    name: str
    detail: str = ""


def verdict(ok: bool, name: str, detail: str = "") -> Row:
    return Row(OK if ok else FAIL, name, detail)


class Source(batch.Probe):
    """Every read the table needs, on top of the batch preflight's. Tests replace it."""

    def container_running(self, name: str) -> bool:
        result = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", name],
                                capture_output=True, text=True, check=False, timeout=30)
        return result.stdout.strip() == "true"

    def all_pods(self) -> list[dict]:
        return self._items("pods", "-A")

    def chaos_objects(self) -> list[str]:
        return [f"{o['kind']} {o['metadata']['namespace']}/{o['metadata']['name']}"
                for o in self._items(CHAOS_RESOURCES, "-A")]

    def get_json(self, url: str, params: dict | None = None) -> tuple[int, Any]:
        return inject.http_get_json(url, params or {})

    def kubectl(self, *args: str, stdin: str | None = None) -> str:
        return inject.kubectl(*args, stdin=stdin)

    def file_mtime(self, path: str) -> float | None:
        try:
            return (ROOT / path).stat().st_mtime  # stat only: the file is never opened
        except FileNotFoundError:
            return None

    def call_log(self) -> list[dict] | None:
        """Counts, codes and timings only (backend/app/ai/llm_calls.py); None if absent."""
        if not CALL_LOG.is_file():
            return None
        records = []
        for line in CALL_LOG.read_text().splitlines():
            try:
                records.append(json.loads(line))
            except ValueError:
                continue
        return records

    def model_investigate(self) -> str | None:
        return os.environ.get("RT_MODEL_INVESTIGATE") or None

    def windows_offset(self) -> float | None:
        """WSL clock minus Windows clock in seconds; None outside WSL."""
        shell = shutil.which("powershell.exe")
        if not shell:
            return None
        with subprocess.Popen([shell, "-NoProfile", "-NonInteractive", "-Command",
                               "[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL, text=True) as process:
            line = process.stdout.readline()  # PowerShell's start-up is before it reads
            host = time.time()
            process.wait(timeout=30)
        return host - int(line.strip()) / 1000


def _short(exc: BaseException) -> str:
    lines = str(exc).strip().splitlines()
    return f"{type(exc).__name__}: {lines[0][:120] if lines else ''}"


def baseline_images(shop_dir: Path = SHOP_DIR) -> dict[str, str]:
    """deployment -> image, as deploy/shop declares them."""
    images = {}
    for path in sorted(shop_dir.glob("*.yaml")):
        for doc in yaml.safe_load_all(path.read_text()):
            if doc and doc.get("kind") == "Deployment":
                containers = doc["spec"]["template"]["spec"]["containers"]
                images[doc["metadata"]["name"]] = containers[0]["image"]
    return images


def _image_label(image: str) -> str:
    return image.split("@")[0]  # without the digest: it only makes the line long


# ----------------------------------------------------------------------------- the rows
def containers(source: Source) -> list[Row]:
    rows = []
    for name in CONTAINERS:
        running = source.container_running(name)
        rows.append(verdict(running, f"container {name}", "running" if running else "not running"))
    return rows


def pods(source: Source) -> list[Row]:
    by_namespace: dict[str, list[dict]] = {name: [] for name in NAMESPACES}
    for pod in batch._live(source.all_pods()):
        if (pod.get("status") or {}).get("phase") != "Succeeded":
            by_namespace.setdefault(pod["metadata"]["namespace"], []).append(pod)
    rows = []
    for namespace, found in sorted(by_namespace.items()):
        bad = [p["metadata"]["name"] for p in found if not batch._ready(p)]
        detail = f"{len(found) - len(bad)}/{len(found)} Running and Ready"
        if bad:
            detail += f"; not: {', '.join(bad)}"
        rows.append(verdict(bool(found) and not bad, f"pods {namespace}", detail))
    return rows


def images(source: Source) -> list[Row]:
    deployments = {d["metadata"]["name"]: d for d in source.deployments()}
    running = source.pods(batch.NAMESPACE)
    rows = []
    for name, want in sorted(baseline_images().items()):
        deployment = deployments.get(name)
        if deployment is None:
            rows.append(Row(FAIL, f"image shop/{name}", "no such deployment"))
            continue
        template = deployment["spec"]["template"]["spec"]["containers"][0]["image"]
        in_pods = {c["image"] for p in batch._live(running) if batch._app(p) == name
                   for c in p["spec"]["containers"] if c["name"] == name}
        # The runtime may write the same image with its registry in front.
        other = sorted(i for i in {template, *in_pods}
                       if i != want and not i.endswith("/" + want))
        detail = (f"{', '.join(map(_image_label, other))} (baseline {_image_label(want)})"
                  if other else _image_label(want))
        rows.append(verdict(not other, f"image shop/{name}", detail))
    return rows


def chaos_objects(source: Source) -> Row:
    left = source.chaos_objects()
    return verdict(not left, "chaos objects (all namespaces)",
                   ", ".join(left) or "no NetworkChaos, PodChaos or StressChaos")


def switches(source: Source) -> Row:
    """The reads inject.py and batch.py use: order's GET /state, the marker files."""
    shop = batch._live(source.pods(batch.NAMESPACE))
    problems = []
    for app in ("order", "inventory"):
        found = [p for p in shop if batch._app(p) == app]
        if len(found) != 1 or not batch._ready(found[0]):
            problems.append(f"{app}: {len(found)} pod(s), cannot read")
            continue
        pod = found[0]["metadata"]["name"]
        if on := [n for n, there in source.markers(pod, app).items() if there]:
            problems.append(f"{app}: {', '.join(on)}")
        if app == "order":
            state = source.admin_state(pod, app) or {}
            if wrong := {k: state.get(k) for k, v in batch.ADMIN_IDLE.items() if state.get(k) != v}:
                problems.append(f"order: {wrong}")
    return verdict(not problems, "fault switches (admin port)",
                   "; ".join(problems) or "none on in order or inventory")


def prometheus(source: Source) -> list[Row]:
    ready, said = source.http_ready(f"{inject.PROMETHEUS_URL}/-/ready")
    rows = [verdict(ready, "prometheus ready", said)]
    status, body = source.get_json(f"{inject.PROMETHEUS_URL}/api/v1/targets")
    targets = body["data"]["activeTargets"] if status == 200 else []
    down = [t["labels"].get("job", "?") for t in targets if t.get("health") != "up"]
    detail = f"{len(targets) - len(down)}/{len(targets)} up"
    if down:
        detail += f"; down: {', '.join(down)}"
    rows.append(verdict(bool(targets) and not down, "prometheus targets", detail))
    return rows


def answers(source: Source, name: str, url: str) -> Row:
    ok, said = source.http_ready(url)
    return verdict(ok, name, said)


def load(source: Source) -> Row:
    status, body = source.get_json(f"{inject.PROMETHEUS_URL}/api/v1/query", {"query": RPS_QUERY})
    result = body["data"]["result"] if status == 200 else []
    rps = float(result[0]["value"][1]) if result else 0.0
    return verdict(rps > MIN_RPS, "load (gateway, last 2 min)",
                   f"{rps:.1f} requests/s (need > {MIN_RPS:g})")


def api_health(source: Source) -> list[Row]:
    status, body = source.get_json(f"{inject.API_URL}/api/health")
    if status != 200 or not isinstance(body, dict):
        return [Row(FAIL, "roottrace api", f"{inject.API_URL}/api/health: HTTP {status}")]
    source_name = body.get("telemetry_source")
    unchecked = [k for k in ("loki", "jaeger", "k8s") if body.get(k) == "unchecked"]
    detail = (f"db {body.get('db')}, prometheus {body.get('prometheus')} (worker's last poll), "
              f"telemetry {source_name}, gemini circuit {body.get('gemini_circuit')}")
    if unchecked:
        detail += f"; the API does not check {', '.join(unchecked)}"
    ok = (body.get("db") == "ok" and body.get("prometheus") == "ok" and source_name == "live"
          and body.get("gemini_circuit") != "open")
    return [verdict(ok, "roottrace api", detail)]


def processes(source: Source) -> list[Row]:
    rows = []
    for name, pattern, fix in (("worker process", WORKER_PATTERN, "make rt-worker"),
                               ("change watcher process", WATCHER_PATTERN, "make rt-watcher")):
        alive = source.process_alive(pattern)
        rows.append(verdict(alive, name, "alive" if alive else f"not running ({fix})"))
    return rows


def tokens(source: Source, now: float) -> Row:
    parts, ok = [], True
    for path in TOKEN_FILES:
        name = Path(path).name.removeprefix("roottrace-").removesuffix(".kubeconfig")
        written = source.file_mtime(path)
        if written is None:
            parts.append(f"{name} missing")
            ok = False
            continue
        age = now - written
        parts.append(f"{name} {age / 3600:.1f} h")
        ok = ok and age < MAX_TOKEN_AGE_S
    detail = ", ".join(parts) + f" old (need < {MAX_TOKEN_AGE_S // 3600} h"
    return verdict(ok, "rbac token age", detail + ("" if ok else "; make rbac-tokens") + ")")


def profile(source: Source, demo: bool) -> Row:
    state = alert_profile.read_state(source.kubectl, source.get_json, inject.PROMETHEUS_URL)
    waits = ", ".join(f"{n} for={w}s" for n, (w, _) in sorted(state.timings.items()))
    active = state.profile
    ok = active == "demo" if demo else active is not None
    detail = f"{active or 'neither standard nor demo'} ({waits})"
    if not ok:
        detail += "; make demo-profile" if demo else f"; annotation {state.annotation or 'none'}"
    return verdict(ok, "alert profile", detail)


def firing(source: Source) -> Row:
    status, body = source.get_json(f"{inject.PROMETHEUS_URL}/api/v1/alerts")
    if status != 200:
        return Row(FAIL, "alerts firing now", f"HTTP {status}")
    names: dict[str, list[str]] = {"firing": [], "pending": []}
    for alert in body["data"]["alerts"]:
        names.setdefault(alert.get("state"), []).append(
            f"{alert['labels'].get('alertname')}/{alert['labels'].get('service_name')}")
    detail = ", ".join(names["firing"]) or "none"
    if names["pending"]:
        detail += f"; pending: {', '.join(names['pending'])}"
    return verdict(not names["firing"], "alerts firing now", detail)


def incidents(source: Source) -> Row:
    status, body = source.get_json(f"{inject.API_URL}/api/incidents", {"limit": 500})
    if status != 200 or not isinstance(body, list):
        return Row(INFO, "open incidents", f"not checked (HTTP {status})")
    counts: dict[str, int] = {}
    for incident in body:
        if incident["status"] != "resolved":
            counts[incident["status"]] = counts.get(incident["status"], 0) + 1
    by_status = ", ".join(f"{n} {s}" for s, n in sorted(counts.items()))
    return Row(INFO, "open incidents",
               f"{sum(counts.values())}" + (f" ({by_status})" if by_status else ""))


# ----------------------------------------------------------------------------- Gemini calls
def quota_day_start(now: float) -> datetime:
    local = datetime.fromtimestamp(now, QUOTA_ZONE)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def _forced(record: dict) -> bool:
    """A failure forced in a test, as the database stores it (app/ai/llm_db_sink.py)."""
    return all(record.get(k) == 0 for k in ("input_tokens", "output_tokens", "est_cost_usd"))


def _count(records: list[dict], model: str, since: datetime) -> int:
    return sum(1 for r in records
               if r.get("model") == model and r.get("status") in SENT_STATUSES
               and not _forced(r) and datetime.fromisoformat(r["created_at"]) >= since)


def call_records(source: Source) -> tuple[list[list[dict]], list[str]]:
    """The two ledgers the app's daily cap reads (database through the API, and the log
    file), and which of them could be read."""
    ledgers: list[list[dict]] = []
    names: list[str] = []
    try:
        status, body = source.get_json(f"{inject.API_URL}/api/llm-calls")
        if status == 200:
            ledgers.append(body["llm_calls"])
            names.append("database")
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if (logged := source.call_log()) is not None:
        ledgers.append(logged)
        names.append("call log")
    return ledgers, names


def attempts_left(ledgers: list[list[dict]], limits: dict,
                  now: float) -> tuple[dict[str, int], dict[str, int]]:
    """Per model: calls sent this quota day, and how many more the app will send."""
    since = quota_day_start(now)
    # The highest count wins, as in the app's CombinedSink.
    used = {model: max(_count(ledger, model, since) for ledger in ledgers) for model in limits}
    # No caller in the app sets use_demo_reserve, so it stops at rpd - demo_reserve.
    left = {m: max(0, v["rpd"] - v["demo_reserve"] - used[m]) for m, v in limits.items()}
    return used, left


def investigate_model(source: Source, ledgers: list[list[dict]]) -> tuple[str | None, str]:
    """(model, where the name came from): the environment, else the last investigation call."""
    if model := source.model_investigate():
        return model, "RT_MODEL_INVESTIGATE"
    past = [r for ledger in ledgers for r in ledger if r.get("purpose") == "investigate"]
    latest = max(past, key=lambda r: datetime.fromisoformat(r["created_at"]), default=None)
    return (latest["model"], "last investigation call") if latest else (None, "")


def gemini(source: Source, demo: bool, now: float) -> list[Row]:
    limits = tomllib.loads(LIMITS_PATH.read_text())
    ledgers, names = call_records(source)
    if not ledgers:
        rows = [Row(INFO, "gemini calls today", "not checked (no API, no call log)")]
        if demo:
            rows.append(Row(FAIL, "flash calls left for demo", "not checked"))
        return rows
    used, left = attempts_left(ledgers, limits, now)
    rows = [Row(INFO, f"gemini {model}",
                f"{used[model]}/{v['rpd']} used today; the app will send {left[model]} more "
                f"(holds back {v['demo_reserve']}); from {' + '.join(names)}")
            for model, v in limits.items()]
    if not demo:
        return rows
    model, why = investigate_model(source, ledgers)
    if model not in limits:
        rows.append(Row(FAIL, "flash calls left for demo",
                        f"model {model or 'unknown'} has no entry in limits.toml; export "
                        "RT_MODEL_INVESTIGATE"))
        return rows
    rows.append(verdict(left[model] >= DEMO_MIN_FLASH_CALLS, "flash calls left for demo",
                        f"{left[model]} on {model} ({why}); need >= {DEMO_MIN_FLASH_CALLS}"))
    return rows


def clock(source: Source) -> Row:
    offset = source.windows_offset()
    text = ("not checked (no powershell.exe)" if offset is None
            else f"WSL - Windows = {offset:+.2f} s")
    try:
        before = time.time()
        status, body = source.get_json(f"{inject.PROMETHEUS_URL}/api/v1/query", {"query": "time()"})
        if status == 200:
            middle = (before + time.time()) / 2
            text += f"; Prometheus - WSL = {float(body['data']['result'][0]) - middle:+.2f} s"
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        pass
    return Row(INFO, "clock offset", text)


# ----------------------------------------------------------------------------- the table
def collect(source: Source, demo: bool, now: float) -> list[Row]:
    steps: list[tuple[str, str, Callable[[], Row | list[Row]]]] = [
        (FAIL, "containers", lambda: containers(source)),
        (FAIL, "pods", lambda: pods(source)),
        (FAIL, "shop images", lambda: images(source)),
        (FAIL, "chaos objects (all namespaces)", lambda: chaos_objects(source)),
        (FAIL, "fault switches (admin port)", lambda: switches(source)),
        (FAIL, "prometheus", lambda: prometheus(source)),
        (FAIL, "loki ready",
         lambda: answers(source, "loki ready", f"{batch.LOKI_URL}/ready")),
        (FAIL, "jaeger reachable",
         lambda: answers(source, "jaeger reachable", f"{inject.JAEGER_URL}/api/v3/services")),
        (FAIL, "load (gateway, last 2 min)", lambda: load(source)),
        (FAIL, "roottrace api", lambda: api_health(source)),
        (FAIL, "worker and watcher", lambda: processes(source)),
        (FAIL, "rbac token age", lambda: tokens(source, now)),
        (FAIL, "alert profile", lambda: profile(source, demo)),
        (FAIL, "alerts firing now", lambda: firing(source)),
        (INFO, "open incidents", lambda: incidents(source)),
        (FAIL if demo else INFO, "gemini calls today", lambda: gemini(source, demo, now)),
        (INFO, "clock offset", lambda: clock(source)),
    ]
    rows: list[Row] = []
    for on_error, name, step in steps:
        try:
            result = step()
        except Exception as exc:  # noqa: BLE001 -- a failed read is a row, not a crash
            rows.append(Row(on_error, name, f"not checked: {_short(exc)}"))
            continue
        rows.extend(result if isinstance(result, list) else [result])
    return rows


def render(rows: list[Row], demo: bool) -> str:
    width = max(len(r.name) for r in rows)
    lines = [f"{'':4}  {'check':{width}}  detail"]
    lines += [f"{r.status:4}  {r.name:{width}}  {r.detail}" for r in rows]
    failed = [r.name for r in rows if r.status == FAIL]
    required = sum(r.status != INFO for r in rows)
    title = "check-demo" if demo else "check"
    lines.append(f"{title}: " + (f"{len(failed)} of {required} required rows FAIL: "
                                 f"{', '.join(failed)}" if failed
                                 else f"all {required} required rows OK"))
    return "\n".join(lines)


def main(argv: list[str] | None = None, source: Source | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--demo", action="store_true", help="also require demo readiness")
    args = parser.parse_args(argv)
    source = source or Source()
    try:
        context = source.context()
    except (OSError, subprocess.SubprocessError):
        context = ""
    if context != inject.CONTEXT:
        print(f"check: current kubectl context is {context or 'unset'!r}, expected "
              f"{inject.CONTEXT!r}", file=sys.stderr)
        return 1
    rows = collect(source, args.demo, time.time())
    print(render(rows, args.demo))
    return 1 if any(r.status == FAIL for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
