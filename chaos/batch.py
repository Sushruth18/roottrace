#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Run a plan of `inject.py run --capture` runs unattended, one after another.

    uv run chaos/batch.py [--plan chaos/batches/core.yaml] [--dry-run] [--only K1,K2] [--start-at K]

For every plan entry, in order:

1. Preflight (`preflight`; two more checks only when an entry needs them: RootTrace's API
   for a manual alert, catalog on 2.3.0 for a catalog release): the shop is as a fresh deploy leaves it (all Ready, no restart
   since the last run, payment on 1.4.0, order's timeouts 1500, no switch left in order or
   inventory, no NetworkChaos), the load generator has run long enough, Prometheus, Loki and
   Jaeger answer, Prometheus runs the standard alert rules (not the demo profile), the change watcher runs and its database answers, the reader identity works,
   the node has no pressure and the disk has room. Then a 30 s wall-vs-monotonic clock sample
   (recorded, never a failure: the WSL clock drifts). Failing checks are read again every
   minute for up to 15 minutes, then the batch stops. The driver never changes the cluster.
2. `inject.py run ... --capture` with the plan's settings; never --allow-noisy-baseline. When
   the quiet-baseline check refuses ("wait at least N min (until HH:MM:SSZ)"), it sleeps until
   that time + 60 s and tries again (preflight first). After 3 h of refusals the entry is
   recorded as skipped and the batch moves on.
3. After a run: the bundle and the record file exist (existence only: the driver never opens
   eval/ground_truth), capture reported its replay check, and both bundle leak scans
   (scripts/leak_grep_bundles.sh, app.telemetry.leakscan) are clean. A leak moves the bundle to
   .local/quarantine/ and stops the batch.
4. A failed run or a failed clear: recorded; the cluster must pass the preflight checks again
   (with the same 15 min of waiting), else the batch stops. Two failed runs in a row stop it.

Resumable: .local/batch/<plan>.state.json records the run ID each entry got. A new start skips
entries whose bundle and record file exist, and appends to the same log.
Stop after the current run: `touch .local/batch/STOP` (removed at the next start). Ctrl-C or
SIGTERM: inject.py gets one SIGTERM (it clears the open run), then the batch stops.

Writes (all under .local/batch/, none holds record-file content):
  <date>.log            what happened, for a human
  <date>.summary.json   per entry: attempts, guard waits, times, bundle, leak result, clock
                        samples, outcome
  <date>/<key>-<n>.out  inject.py's own output for attempt n
  <plan>.state.json     what a restart resumes from

Exit status: 0 the plan was worked through (some entries may be skipped or failed), 1 a bad
plan or another batch running, 2 stopped (preflight, cluster not back, failures, STOP file),
3 stopped by a leak, 130 interrupted.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import inject  # noqa: E402  (same folder; its helpers are reused, its CLI is what runs)

ROOT = inject.ROOT
DEFAULT_PLAN = HERE / "batches" / "core.yaml"
BATCH_DIR = ROOT / ".local" / "batch"
QUARANTINE_DIR = ROOT / ".local" / "quarantine"
GT_DIR = inject.DEFAULT_GT_DIR  # inject.py run without --gt-dir
BUNDLE_DIR = GT_DIR.parent / "bundles"  # where inject.capture_bundle writes for that folder
STOP_NAME = "STOP"

# ----------------------------------------------------------------------------- policy
PREFLIGHT_WAIT_S = 15 * 60  # failing checks are read again for this long, then stop
RECHECK_S = 60
TIMED_WAIT_MAX_S = 60 * 60  # a check that names its own time (load age) may extend the wait
GUARD_MARGIN_S = 60  # after the guard's "until"
GUARD_GIVE_UP_S = 3 * 3600  # refusals for one entry, from the first one
GUARD_UNTIMED_WAIT_S = 5 * 60  # a refusal without a time (a store did not answer)
CLOCK_SAMPLE_S = 30
MAX_FAILED_IN_A_ROW = 2
SLEEP_SLICE_S = 30  # long waits re-read the wall clock (WSL) and look for STOP this often
HEARTBEAT_S = 5 * 60
LEAK_TIMEOUT_S = 300

# ----------------------------------------------------------------------------- the baseline state
NAMESPACE = "shop"
DEPLOYMENTS = ("gateway", "auth", "catalog", "order", "payment", "inventory", "postgres")
PAYMENT_IMAGE = "shoplite:payment-1.4.0"  # deploy/shop/payment.yaml
CATALOG_IMAGE = "shoplite:catalog-2.3.0"  # deploy/shop/catalog.yaml
ORDER_CONFIGMAP = "order-config"
# deploy/shop/order.yaml
ORDER_CONFIG = {"PAYMENT_TIMEOUT_MS": "1500", "INVENTORY_TIMEOUT_MS": "1500"}
ADMIN_IDLE = {"receipt_kb": 0}  # order's GET /state when no switch is on (S3.yaml `idle`)
MARKER_DIR = "/var/run/shoplite"  # the emptyDir of order and inventory
MARKERS = ("stock-index.json", "receipt-copies.json")  # apps/shoplite/shoplite/runtime_state.py
MARKER_PROBE = ("import json, os\n"
                f"print(json.dumps({{n: os.path.exists(os.path.join({MARKER_DIR!r}, n)) "
                f"for n in {MARKERS!r}}}))\n")
LOADGEN_NAMESPACE = "loadgen"
LOAD_MIN_AGE_S = inject.QUIET_LOOKBACK_S  # baseline traces reach 45 min before the first alert
WATCHER_PATTERN = "app.ingest.change_watcher"
LOKI_URL = os.environ.get("RT_LOKI_URL", "http://localhost:3100").rstrip("/")
STORES = {
    "prometheus": inject.PROMETHEUS_URL + "/-/ready",
    "loki": LOKI_URL + "/ready",
    "jaeger": inject.JAEGER_URL + "/api/v3/services",  # as backend/app/telemetry/jaeger.py
}
# Host and port only; the URL's password (from .env) is never needed or read.
DATABASE_URL = os.environ.get("RT_DATABASE_URL",
                              "postgresql+psycopg://roottrace@localhost:5434/roottrace")
READER_KUBECONFIG = Path(os.environ.get("RT_K8S_KUBECONFIG",
                                        "secrets/roottrace-reader.kubeconfig"))
READER_TOKEN_S = 24 * 3600  # scripts/make_kubeconfigs.sh DURATION
MIN_FREE_BYTES = 10 * 2**30

# ----------------------------------------------------------------------------- estimates (dry run)
EST_PREFLIGHT_S = CLOCK_SAMPLE_S + 20
EST_CAPTURE_S = 45
EST_CLEAR_S = 60
EST_SYMPTOMS_AFTER_CLEAR_S = 120  # README "Back-to-back runs"
EST_AFTER_S = 60  # leak scans and the post-run check
BACKOFF_STARTS_S = (3, 15, 37, 79, 161, 321, 621, 921)  # README S1: starts in CrashLoopBackOff

PLAN_RUN_KEYS = {"key", "scenario", "target", "set", "baseline", "observe", "recover"}
DURATIONS = {"baseline": "3m", "observe": "5m", "recover": "2m"}
FORBIDDEN_PLAN_KEYS = {"truth", "root_cause_service", "root_cause_change", "categories",
                       "expected_symptom_services", "acceptable_actions", "unsafe_actions",
                       "ground_truth", "answer", "expected"}
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


class BatchError(Exception):
    """A bad plan or a refusal to start; no traceback."""


# ----------------------------------------------------------------------------- time
def fmt(epoch: float | None) -> str | None:
    return None if epoch is None else inject.fmt_ts(epoch)[:19] + "Z"


def hms(epoch: float) -> str:
    return inject.fmt_ts(epoch)[11:19] + "Z"


def local(epoch: float) -> str:
    return datetime.fromtimestamp(epoch).astimezone().strftime("%a %H:%M %Z")


class Clock:
    """Wall clock, monotonic clock and sleep. Tests replace it."""

    def now(self) -> float:
        return time.time()

    def mono(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


# ----------------------------------------------------------------------------- the plan
@dataclass(frozen=True)
class Entry:
    key: str
    scenario: str
    target: str
    settings: tuple[tuple[str, str], ...]
    baseline: str
    observe: str
    recover: str

    def args(self) -> list[str]:
        out = ["run", "--scenario", self.scenario, "--target", self.target,
               "--baseline", self.baseline, "--observe", self.observe,
               "--recover", self.recover, "--capture"]
        for name, value in self.settings:
            out += ["--set", f"{name}={value}"]
        return out

    def fingerprint(self) -> dict:
        """What makes a recorded run count for this entry on resume (not the durations)."""
        return {"scenario": self.scenario, "target": self.target,
                "settings": dict(self.settings)}

    def describe(self) -> str:
        sets = " ".join(f"{n}={v}" for n, v in self.settings)
        return f"{self.scenario} {self.target}" + (f" {sets}" if sets else "")

    def seconds(self, name: str) -> int:
        return inject.parse_duration(getattr(self, name))


def _forbidden(value: Any, where: str = "plan") -> list[str]:
    if isinstance(value, dict):
        found = [f"{where}.{k}" for k in value if str(k).lower() in FORBIDDEN_PLAN_KEYS]
        for k, v in value.items():
            found += _forbidden(v, f"{where}.{k}")
        return found
    if isinstance(value, list):
        return [f for i, v in enumerate(value) for f in _forbidden(v, f"{where}[{i}]")]
    return []


def load_plan(path: Path) -> tuple[str, list[Entry]]:
    """The plan's name and entries, every one checked against its scenario file."""
    if not path.is_file():
        raise BatchError(f"no plan file {path}")
    data = yaml.safe_load(path.read_text()) or {}
    if bad := _forbidden(data):
        raise BatchError(f"{path.name}: a plan holds what to run, not answers: {bad}")
    name = str(data.get("name") or path.stem)
    if not KEY_RE.fullmatch(name):
        raise BatchError(f"{path.name}: bad plan name {name!r}")
    defaults = data.get("defaults") or {}
    if unknown := set(defaults) - set(DURATIONS):
        raise BatchError(f"{path.name}: unknown defaults {sorted(unknown)}")
    entries: list[Entry] = []
    for index, raw in enumerate(data.get("runs") or []):
        if unknown := set(raw) - PLAN_RUN_KEYS:
            raise BatchError(f"{path.name} run {index + 1}: unknown keys {sorted(unknown)}")
        key = str(raw.get("key") or f"{name}-{index + 1:02d}")
        if not KEY_RE.fullmatch(key):
            raise BatchError(f"{path.name}: bad key {key!r}")
        try:
            scenario = inject.load_scenario(str(raw["scenario"]))
            target = str(raw["target"])
            if target not in scenario["targets"]:
                raise BatchError(f"{key}: {raw['scenario']} cannot target {target!r}")
            settings = {str(k): str(v) for k, v in (raw.get("set") or {}).items()}
            inject.scenario_params(scenario, target, settings)  # unknown or non-digit --set
            durations = {d: str(raw.get(d, defaults.get(d, default)))
                         for d, default in DURATIONS.items()}
            for value in durations.values():
                inject.parse_duration(value)
        except KeyError as exc:
            raise BatchError(f"{path.name} {key}: missing {exc}") from None
        except inject.InjectError as exc:
            raise BatchError(f"{path.name} {key}: {exc}") from None
        entries.append(Entry(key, str(raw["scenario"]), target, tuple(sorted(settings.items())),
                             **durations))
    if not entries:
        raise BatchError(f"{path.name}: no runs")
    keys = [e.key for e in entries]
    if len(set(keys)) != len(keys):
        raise BatchError(f"{path.name}: duplicate keys")
    return name, entries


def select(entries: list[Entry], only: str | None, start_at: str | None) -> list[Entry]:
    keys = [e.key for e in entries]
    chosen = list(entries)
    if start_at:
        if start_at not in keys:
            raise BatchError(f"--start-at {start_at}: no such key (have {', '.join(keys)})")
        chosen = chosen[keys.index(start_at):]
    if only:
        wanted = [k.strip() for k in only.split(",") if k.strip()]
        if unknown := [k for k in wanted if k not in keys]:
            raise BatchError(f"--only: no such key {unknown} (have {', '.join(keys)})")
        chosen = [e for e in chosen if e.key in wanted]
    if not chosen:
        raise BatchError("nothing selected")
    return chosen


# ----------------------------------------------------------------------------- cluster (read only)
class Probe:
    """Everything the preflight reads. Read only: kubectl get, one `kubectl exec` that reads
    (order's GET /state through inject.py's admin client, a file-exists test in order and
    inventory), HTTP GETs, a TCP connect, pgrep, statvfs. Tests replace it."""

    def context(self) -> str:
        result = subprocess.run(["kubectl", "config", "current-context"], capture_output=True,
                                text=True, check=False, timeout=30)
        return result.stdout.strip()

    def open_run(self) -> str | None:
        open_run = inject.load_state().get("open")
        return open_run["run_id"] if open_run else None

    def _items(self, *args: str) -> list[dict]:
        return json.loads(inject.kubectl("get", *args, "-o", "json"))["items"]

    def deployments(self) -> list[dict]:
        return self._items("deployments", "-n", NAMESPACE)

    def pods(self, namespace: str) -> list[dict]:
        return self._items("pods", "-n", namespace)

    def configmap(self, name: str) -> dict:
        return json.loads(inject.kubectl("get", "configmap", name, "-n", NAMESPACE,
                                         "-o", "json")).get("data") or {}

    def network_chaos(self) -> list[str]:
        return [f"{o['metadata']['namespace']}/{o['metadata']['name']}"
                for o in self._items("networkchaos.chaos-mesh.org", "-A")]

    def pod_network_chaos(self) -> list[dict]:
        return self._items(inject.POD_NETWORK_CHAOS, "-n", NAMESPACE)

    def nodes(self) -> list[dict]:
        return self._items("nodes")

    def admin_state(self, pod: str, container: str) -> Any:
        status, body = inject.Kube().admin_request(NAMESPACE, pod, container, "GET", "/state")
        if status != 200:
            raise inject.InjectError(f"GET /state answered HTTP {status}")
        return body

    def markers(self, pod: str, container: str) -> dict[str, bool]:
        out = inject.kubectl("exec", "-n", NAMESPACE, pod, "-c", container, "--",
                             "python", "-c", MARKER_PROBE)
        return json.loads(out)

    def http_ready(self, url: str) -> tuple[bool, str]:
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                return response.status == 200, f"HTTP {response.status}"
        except urllib.error.HTTPError as exc:
            return False, f"HTTP {exc.code}"
        except (OSError, ValueError) as exc:
            return False, type(exc).__name__

    def alert_profile_problem(self) -> str | None:
        return inject.alert_profile.standard_problem(inject.kubectl, inject.http_get_json,
                                                     inject.PROMETHEUS_URL)

    def process_alive(self, pattern: str) -> bool:
        result = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True,
                                check=False, timeout=30)
        return result.returncode == 0

    def tcp_open(self, host: str, port: int) -> bool:
        try:
            with socket.create_connection((host, port), timeout=5):
                return True
        except OSError:
            return False

    def reader_can_i(self) -> tuple[bool, str]:
        """The identity capture and the watcher use: kubectl reads the kubeconfig, this does not."""
        path = READER_KUBECONFIG if READER_KUBECONFIG.is_absolute() else ROOT / READER_KUBECONFIG
        if not path.exists():
            return False, f"{READER_KUBECONFIG} missing (make rbac-up)"
        result = subprocess.run(["kubectl", "--kubeconfig", str(path), "auth", "can-i", "list",
                                 "pods", "-n", NAMESPACE], capture_output=True, text=True,
                                check=False, timeout=30)
        if result.returncode == 0 and result.stdout.strip() == "yes":
            return True, "can list pods in shop"
        said = (result.stderr.strip() or result.stdout.strip() or "no answer").splitlines()[-1]
        return False, f"{said[:160]} (expired token? make rbac-tokens)"

    def disk_free(self, path: Path) -> int:
        return shutil.disk_usage(path).free

    def api_health(self, url: str) -> tuple[bool, str]:
        """GET /api/health: 200, and its database is up (an alert cannot be filed without)."""
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=10) as response:
                status, body = response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return False, f"{url}: HTTP {exc.code}"
        except (OSError, ValueError) as exc:
            return False, f"{url}: {type(exc).__name__} (make rt-api)"
        db = body.get("db") if isinstance(body, dict) else None
        return status == 200 and db == "ok", f"{url}: HTTP {status}, db {db}"

    def quiet_baseline(self, end: float) -> dict:
        """inject.py's own quiet-baseline check (Prometheus and Jaeger reads), for the dry run."""
        return inject.quiet_baseline(NAMESPACE, end)


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    wait_until: float | None = None  # failing, but known to pass by then

    def line(self) -> str:
        text = f"{'ok  ' if self.ok else 'FAIL'} {self.name}"
        return f"{text}: {self.detail}" if self.detail else text


def _ready(pod: dict) -> bool:
    statuses = (pod.get("status") or {}).get("containerStatuses") or []
    return (pod.get("status") or {}).get("phase") == "Running" and bool(statuses) and all(
        s.get("ready") for s in statuses)


def _live(pods: list[dict]) -> list[dict]:
    return [p for p in pods if not p["metadata"].get("deletionTimestamp")]


def _app(pod: dict) -> str:
    return (pod["metadata"].get("labels") or {}).get("app", "")


def restart_counts(pods: list[dict]) -> dict[str, int]:
    """pod/container -> restart count, for "no restart since the last run"."""
    return {f"{p['metadata']['name']}/{s['name']}": int(s.get("restartCount") or 0)
            for p in _live(pods) for s in (p.get("status") or {}).get("containerStatuses") or []}


def _short(exc: BaseException) -> str:
    text = str(exc).strip().splitlines()
    return f"{type(exc).__name__}: {text[0][:200] if text else ''}"


def _db_address() -> tuple[str, int]:
    parsed = urllib.parse.urlsplit(DATABASE_URL)
    return parsed.hostname or "localhost", parsed.port or 5432


def _steps(entry: Entry) -> list[tuple[inject.Handler, dict]]:
    scenario = inject.load_scenario(entry.scenario)
    return inject._handlers(
        scenario, inject.scenario_params(scenario, entry.target, dict(entry.settings)))


def preflight(probe: Probe, reference: dict[str, int] | None, now: float,
              entries: list[Entry] | None = None) -> tuple[list[Check], dict[str, int] | None]:
    """Every check, and the restart counts now (None if the pods could not be read).
    `reference`: restart counts after the last run; None skips that check.
    `entries`: what is still to run; adds the checks only some scenarios need."""
    actions = [action for entry in entries or [] for _, action in _steps(entry)]
    checks: list[Check] = []

    def run(name: str, fn: Callable[[], Check | list[Check]]) -> None:
        try:
            result = fn()
        except Exception as exc:  # a probe that fails is a failed check, not a crash
            checks.append(Check(name, False, f"cannot check: {_short(exc)}"))
            return
        checks.extend(result if isinstance(result, list) else [result])

    def context() -> Check:
        current = probe.context()
        return Check("kubectl context", current == inject.CONTEXT, current or "unset")
    run("kubectl context", context)

    def open_run() -> Check:
        run_id = probe.open_run()
        return Check("no open inject.py run", run_id is None,
                     f"{run_id} is injected and not cleared (inject.py status)" if run_id else "")
    run("no open inject.py run", open_run)

    shop: list[dict] = []
    deployments: dict[str, dict] = {}

    def workloads() -> list[Check]:
        deployments.update({d["metadata"]["name"]: d for d in probe.deployments()})
        problems = []
        for name in DEPLOYMENTS:
            dep = deployments.get(name)
            if dep is None:
                problems.append(f"{name} missing")
                continue
            want = (dep.get("spec") or {}).get("replicas", 1)
            st = dep.get("status") or {}
            have = {k: st.get(k, 0) for k in ("replicas", "updatedReplicas", "readyReplicas")}
            if any(v != want for v in have.values()) or \
                    st.get("observedGeneration") != dep["metadata"].get("generation"):
                problems.append(f"{name} ready {have['readyReplicas']}/{want}, "
                                f"updated {have['updatedReplicas']}, pods {have['replicas']}")
        shop.extend(_live(probe.pods(NAMESPACE)))
        not_ready = [p["metadata"]["name"] for p in shop if not _ready(p)]
        return [Check("shop deployments rolled out", not problems, "; ".join(problems)),
                Check("shop pods Ready", bool(shop) and not not_ready,
                      ", ".join(not_ready) or ("" if shop else "no pods"))]
    run("shop workloads", workloads)

    counts = restart_counts(shop) if shop else None
    if reference is not None and counts is not None:
        more = [f"{k} +{v - reference[k]}" for k, v in sorted(counts.items())
                if k in reference and v > reference[k]]
        new = sorted({k.split("/")[0] for k in counts if k not in reference})
        parts = []
        if more:
            parts.append(f"restarted: {', '.join(more)}")
        if new:
            parts.append(f"pods not there after the last run: {', '.join(new)}")
        checks.append(Check("no restarts since the last run", not parts, "; ".join(parts)))

    def payment() -> Check:
        dep = deployments.get("payment") or next(
            d for d in probe.deployments() if d["metadata"]["name"] == "payment")
        template = next(c["image"] for c in dep["spec"]["template"]["spec"]["containers"]
                        if c["name"] == "payment")
        running = sorted({c["image"] for p in shop if _app(p) == "payment"
                          for c in p["spec"]["containers"] if c["name"] == "payment"})
        ok = template == PAYMENT_IMAGE and running == [PAYMENT_IMAGE]
        return Check("payment on 1.4.0", ok, f"deployment {template}, pods {running}")
    run("payment on 1.4.0", payment)

    def catalog() -> Check:
        dep = deployments.get("catalog") or next(
            d for d in probe.deployments() if d["metadata"]["name"] == "catalog")
        template = next(c["image"] for c in dep["spec"]["template"]["spec"]["containers"]
                        if c["name"] == "catalog")
        running = sorted({c["image"] for p in shop if _app(p) == "catalog"
                          for c in p["spec"]["containers"] if c["name"] == "catalog"})
        ok = template == CATALOG_IMAGE and running == [CATALOG_IMAGE]
        return Check("catalog on 2.3.0", ok, f"deployment {template}, pods {running}")
    if any(a["type"] == "set_deployment_image" and a["deployment"] == "catalog"
           for a in actions):
        run("catalog on 2.3.0", catalog)

    def order_config() -> Check:
        data = probe.configmap(ORDER_CONFIGMAP)
        wrong = {k: data.get(k) for k, v in ORDER_CONFIG.items() if data.get(k) != v}
        return Check("order timeouts 1500", not wrong,
                     ", ".join(f"{k}={v}" for k, v in wrong.items()))
    run("order timeouts 1500", order_config)

    def switches() -> Check:
        problems = []
        for app in ("order", "inventory"):
            pods = [p for p in shop if _app(p) == app]
            if len(pods) != 1 or not _ready(pods[0]):
                problems.append(f"{app}: {len(pods)} pod(s), cannot read")
                continue
            pod = pods[0]["metadata"]["name"]
            if left := [n for n, there in probe.markers(pod, app).items() if there]:
                problems.append(f"{app}: {', '.join(left)} in {MARKER_DIR}")
            if app == "order":
                state = probe.admin_state(pod, app) or {}
                if wrong := {k: state.get(k) for k, v in ADMIN_IDLE.items() if state.get(k) != v}:
                    problems.append(f"order: {wrong}")
        return Check("no switch left in order or inventory", not problems, "; ".join(problems))
    run("no switch left in order or inventory", switches)

    def network() -> Check:
        left = probe.network_chaos()
        busy = [o["metadata"]["name"] for o in probe.pod_network_chaos()
                if any((o.get("spec") or {}).values())]
        parts = [f"NetworkChaos {', '.join(left)}"] if left else []
        if busy:
            parts.append(f"PodNetworkChaos with actions {', '.join(busy)}")
        return Check("no NetworkChaos left", not parts, "; ".join(parts))
    run("no NetworkChaos left", network)

    def nodes() -> Check:
        problems = []
        for node in probe.nodes():
            conditions = {c["type"]: c["status"] for c in node["status"].get("conditions") or []}
            bad = [t for t in ("DiskPressure", "MemoryPressure", "PIDPressure")
                   if conditions.get(t) == "True"]
            if conditions.get("Ready") != "True":
                bad.insert(0, "not Ready")
            if bad:
                problems.append(f"{node['metadata']['name']}: {', '.join(bad)}")
        return Check("node Ready, no pressure", not problems, "; ".join(problems))
    run("node Ready, no pressure", nodes)

    def load() -> Check:
        pods = [p for p in _live(probe.pods(LOADGEN_NAMESPACE)) if _ready(p)]
        started = [inject.parse_ts(s["state"]["running"]["startedAt"]) for p in pods
                   for s in p["status"]["containerStatuses"] if "running" in (s.get("state") or {})]
        if not started:
            return Check("load generator running 45 min", False, "no Ready pod in loadgen")
        age = now - max(started)
        if age < LOAD_MIN_AGE_S:
            ready_at = max(started) + LOAD_MIN_AGE_S + 60
            return Check("load generator running 45 min", False,
                         f"running for {int(age // 60)} min; enough at {hms(ready_at)}", ready_at)
        return Check("load generator running 45 min", True, f"{int(age // 60)} min")
    run("load generator running 45 min", load)

    for store, url in STORES.items():
        run(f"{store} answers", lambda s=store, u=url: Check(f"{s} answers", *probe.http_ready(u)))

    def profile() -> Check:
        problem = probe.alert_profile_problem()
        return Check("alert profile = standard", problem is None, problem or "")
    run("alert profile = standard", profile)

    def watcher() -> list[Check]:
        host, port = _db_address()
        alive = probe.process_alive(WATCHER_PATTERN)
        return [Check("change watcher running", alive,
                      "" if alive else f"no process matches {WATCHER_PATTERN!r} (make rt-watcher)"),
                Check("RootTrace database answers", probe.tcp_open(host, port), f"{host}:{port}")]
    run("change watcher", watcher)
    run("reader identity", lambda: Check("reader identity", *probe.reader_can_i()))
    if any(a["type"] == "manual_alert" for a in actions):
        run("RootTrace API answers",
            lambda: Check("RootTrace API answers", *probe.api_health(inject.API_URL)))

    def disk() -> Check:
        free = probe.disk_free(ROOT)
        return Check("disk space", free >= MIN_FREE_BYTES, f"{free / 2**30:.0f} GiB free")
    run("disk space", disk)
    return checks, counts


# ----------------------------------------------------------------------------- inject.py's output
RUN_RE = re.compile(r"^(r-\d{8}-\d{3}): injected at ([^;\s]+)")  # "...Z; waiting for ..."
CLEARED_RE = re.compile(r"^(r-\d{8}-\d{3}): cleared at ")
DONE_RE = re.compile(r"^(r-\d{8}-\d{3}): done\s*$")
GUARD_MARK = "not injecting: this would be unrelated evidence"
NOT_QUIET_RE = re.compile(r"baseline not quiet in ")
UNTIL_RE = re.compile(r"\(until (\d{2}):(\d{2}):(\d{2})Z\)")
ERROR_RE = re.compile(r"^inject: (.*)")
CAPTURE_FAILED_RE = re.compile(r"capture failed \((.*)\)")
REPLAY_OK = "replay check: collect_raw on the bundle is identical"
CAPTURE_LEAK_OK = "leak scan: clean"
CHANGES_RE = re.compile(r"^changes: (\d+)\s*$")
CHANGE_AT_RE = re.compile(
    r"^  (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) \S+ (rollout|configmap|scale|restart) ")
UNAVAILABLE_RE = re.compile(r"^unavailable: ?(.*)$")
CAPTURE_WARNING_RE = re.compile(r"^\s+WARNING (.*)$")
FIRST_ALERT_RE = re.compile(r"^first alert: (.*)$")
# Scenario actions whose change the watcher records (a capture then lists it).
WATCHED_ACTIONS = {"set_deployment_image", "patch_configmap", "restart_deployment"}


@dataclass
class Outcome:
    """What one `inject.py run` did, read from its exit status and output."""

    exit: int
    lines: list[str]
    started: float
    ended: float
    output: Path
    run_id: str | None = None
    injected_at: float | None = None
    cleared: bool = False
    done: bool = False
    guard_refused: bool = False
    guard_until: tuple[int, int, int] | None = None
    findings: list[str] = field(default_factory=list)
    error: str | None = None
    capture_failed: str | None = None
    replay_ok: bool = False
    capture_leak_clean: bool = False
    changes: int | None = None
    change_times: list[float] = field(default_factory=list)
    unavailable: str | None = None
    warnings: list[str] = field(default_factory=list)
    first_alert: str | None = None


def _ts(text: str) -> float | None:
    try:
        return inject.parse_ts(text)
    except ValueError:  # output that does not look as expected must not end the batch
        return None


def parse_output(outcome: Outcome) -> Outcome:
    in_findings = False
    for line in outcome.lines:
        if m := RUN_RE.match(line):
            outcome.run_id, outcome.injected_at = m.group(1), _ts(m.group(2))
        elif CLEARED_RE.match(line):
            outcome.cleared = True
        elif DONE_RE.match(line):
            outcome.done = True
        if NOT_QUIET_RE.search(line):
            in_findings = True
            continue
        if in_findings:
            if line.startswith("  "):
                outcome.findings.append(line.strip())
                continue
            in_findings = False
        if GUARD_MARK in line:
            outcome.guard_refused = True
        if m := UNTIL_RE.search(line):
            outcome.guard_until = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if (m := ERROR_RE.match(line)) and outcome.error is None:
            outcome.error = m.group(1)[:300]
        if m := CAPTURE_FAILED_RE.search(line):
            outcome.capture_failed = m.group(1)
        if line.strip() == REPLAY_OK:
            outcome.replay_ok = True
        if line.strip() == CAPTURE_LEAK_OK:
            outcome.capture_leak_clean = True
        if m := CHANGES_RE.match(line):
            outcome.changes = int(m.group(1))
        if (m := CHANGE_AT_RE.match(line)) and (at := _ts(m.group(1))) is not None:
            outcome.change_times.append(at)
        if m := UNAVAILABLE_RE.match(line):
            outcome.unavailable = m.group(1).strip()
        if m := CAPTURE_WARNING_RE.match(line):
            outcome.warnings.append(m.group(1)[:200])
        if m := FIRST_ALERT_RE.match(line):
            outcome.first_alert = "none" if m.group(1).startswith("none") else "yes"
    return outcome


def resolve_until(hms_: tuple[int, int, int], reference: float) -> float:
    """The guard prints only HH:MM:SSZ: the instant with that time nearest to `reference`."""
    ref = datetime.fromtimestamp(reference, UTC)
    hour, minute, second = hms_
    candidate = ref.replace(hour=hour, minute=minute, second=second, microsecond=0)
    if candidate < ref - timedelta(hours=12):
        candidate += timedelta(days=1)
    elif candidate > ref + timedelta(hours=12):
        candidate -= timedelta(days=1)
    return candidate.timestamp()


# ----------------------------------------------------------------------------- leak checks
LeakCheck = Callable[[Path], tuple[str, str]]  # bundle -> ("clean" | "hits" | "error", text)


def _verdict(code: int) -> str:
    return {0: "clean", 1: "hits"}.get(code, "error")


def leak_grep(bundle: Path) -> tuple[str, str]:
    try:
        result = subprocess.run(["bash", str(ROOT / "scripts" / "leak_grep_bundles.sh"),
                                 str(bundle)], capture_output=True, text=True, check=False,
                                timeout=LEAK_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        return "error", _short(exc)
    return _verdict(result.returncode), (result.stdout + result.stderr).strip()


def leakscan(bundle: Path) -> tuple[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    try:
        result = subprocess.run(["uv", "run", "--project", str(inject.BACKEND_DIR), "python",
                                 "-m", "app.telemetry.leakscan", str(bundle)],
                                cwd=inject.BACKEND_DIR, env=env, capture_output=True, text=True,
                                check=False, timeout=LEAK_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        return "error", _short(exc)
    return _verdict(result.returncode), (result.stdout + result.stderr).strip()


LEAK_CHECKS: dict[str, LeakCheck] = {"leak_grep": leak_grep, "leakscan": leakscan}


# ----------------------------------------------------------------------------- log and state
class Log:
    """UTC-stamped lines to the log file and to stdout (which may be gone: a closed terminal)."""

    def __init__(self, path: Path | None, clock: Clock) -> None:
        self.path, self.clock = path, clock

    def __call__(self, message: str) -> None:
        stamp = fmt(self.clock.now())
        text = "".join(f"{stamp} {line}\n" for line in message.splitlines() or [""])
        try:
            sys.stdout.write(text)
            sys.stdout.flush()
        except (OSError, ValueError):
            pass
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as handle:
                handle.write(text)


def _rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def bundle_path(run_id: str) -> Path:
    return BUNDLE_DIR / f"{run_id}.json.gz"


def record_path(run_id: str) -> Path:
    return GT_DIR / f"{run_id}.json"  # existence only; never opened here


def is_done(record: dict | None, entry: Entry) -> bool:
    return bool(record and record.get("run_id")
                and record.get("entry") == entry.fingerprint()
                and bundle_path(record["run_id"]).exists()
                and record_path(record["run_id"]).exists())


# ----------------------------------------------------------------------------- the batch
class Batch:
    def __init__(self, plan_path: Path, name: str, entries: list[Entry], *,
                 probe: Probe | None = None, clock: Clock | None = None,
                 inject_cmd: list[str] | None = None,
                 leak_checks: dict[str, LeakCheck] | None = None,
                 batch_dir: Path = BATCH_DIR, quarantine_dir: Path = QUARANTINE_DIR) -> None:
        self.plan_path, self.name, self.entries = plan_path, name, entries
        self.probe = probe or Probe()
        self.clock = clock or Clock()
        self.inject_cmd = inject_cmd or [sys.executable, str(HERE / "inject.py")]
        self.leak_checks = leak_checks if leak_checks is not None else LEAK_CHECKS
        self.batch_dir, self.quarantine_dir = batch_dir, quarantine_dir
        self.state_path = batch_dir / f"{name}.state.json"
        self.state: dict = {}
        self.log = Log(None, self.clock)
        self.reference: dict[str, int] | None = None  # restart counts after the last run
        self.todo: list[Entry] = []  # what this session runs: decides the optional checks
        self.child: subprocess.Popen | None = None
        self.forwarded = False
        self.stopping: str | None = None  # why the batch is stopping

    # ------------------------------------------------------------------ state
    def load_state(self) -> dict:
        if self.state_path.exists():
            return json.loads(self.state_path.read_text())
        return {}

    def save(self) -> None:
        inject.write_json_atomic(self.state_path, self.state)
        inject.write_json_atomic(Path(self.state["summary"]), self.summary())

    def summary(self) -> dict:
        records = self.state["runs"]
        runs = []
        for entry in self.entries:
            record = records.get(entry.key) or {"key": entry.key, "outcome": "pending"}
            runs.append({k: v for k, v in record.items() if k != "entry"})
        failed_ids = []
        for record in records.values():
            for one in [record, *record.get("previous", [])]:
                if one.get("run_id") and one.get("outcome") not in ("ok", "unverified"):
                    failed_ids.append(one["run_id"])
        totals: dict[str, int] = {}
        for run in runs:
            totals[run["outcome"]] = totals.get(run["outcome"], 0) + 1
        return {
            "plan": self.name, "plan_file": _rel(self.plan_path), "log": self.state["log"],
            "sessions": self.state["sessions"], "totals": totals, "runs": runs,
            # Runs that wrote a record file but have no kept bundle: decide what to do with
            # them before scoring (existence checked, contents never read).
            "record_without_bundle": sorted(
                rid for rid in set(failed_ids)
                if record_path(rid).exists() and not bundle_path(rid).exists()),
        }

    # ------------------------------------------------------------------ stopping and sleeping
    def _on_signal(self, signum: int, _frame: Any) -> None:
        name = signal.Signals(signum).name
        if not self.stopping:
            self.stopping = f"interrupted ({name})"
            self.log(f"{name}: stopping" + (" once inject.py has cleared its run"
                                            if self.child else ""))
        if self.child and self.child.poll() is None and not self.forwarded:
            self.forwarded = True
            self.child.send_signal(signal.SIGTERM)  # once: a second one would cut its clear short

    def should_stop(self) -> bool:
        if not self.stopping and (self.batch_dir / STOP_NAME).exists():
            self.stopping = f"{STOP_NAME} file"
            self.log(f"{_rel(self.batch_dir / STOP_NAME)} found: stopping")
        return bool(self.stopping)

    def sleep_until(self, deadline: float) -> bool:
        """Sleep in slices, re-reading the wall clock; False if the batch is to stop."""
        while (remaining := deadline - self.clock.now()) > 0:
            if self.should_stop():
                return False
            self.clock.sleep(min(remaining, SLEEP_SLICE_S))
        return not self.should_stop()

    # ------------------------------------------------------------------ steps
    def clock_sample(self) -> dict:
        wall0, mono0 = self.clock.now(), self.clock.mono()
        self.clock.sleep(CLOCK_SAMPLE_S)
        wall, mono = self.clock.now() - wall0, self.clock.mono() - mono0
        sample = {"at": fmt(wall0), "wall_s": round(wall, 3), "mono_s": round(mono, 3),
                  "drift_ms": round((wall - mono) * 1000, 1)}
        self.log(f"clock: wall {sample['wall_s']} s vs monotonic {sample['mono_s']} s over "
                 f"{CLOCK_SAMPLE_S} s (drift {sample['drift_ms']} ms)")
        return sample

    def wait_for_baseline(self, reference: dict[str, int] | None, why: str) -> bool:
        """Preflight checks until they pass; False after PREFLIGHT_WAIT_S (or a timed check's
        own time, at most TIMED_WAIT_MAX_S) or when stopping. Sets self.reference."""
        start = self.clock.now()
        deadline = start + PREFLIGHT_WAIT_S
        shown: list[str] | None = None
        next_beat = start
        while True:
            checks, counts = preflight(self.probe, reference, self.clock.now(), self.todo)
            failed = [c for c in checks if not c.ok]
            if not failed:
                self.log(f"{why}: {len(checks)} checks ok")
                if reference is None:  # the counts the next preflight compares with
                    self.reference = counts
                return True
            timed = [c.wait_until for c in failed if c.wait_until]
            if len(timed) == len(failed):
                deadline = max(deadline, min(max(timed), start + TIMED_WAIT_MAX_S))
            lines = [c.line() for c in failed]
            names = [c.name for c in failed]  # details such as "running for 31 min" move
            now = self.clock.now()
            if names != shown or now >= next_beat:
                self.log(f"{why}: {len(failed)} of {len(checks)} checks fail "
                         f"(waiting until {hms(deadline)} at most):\n"
                         + "\n".join(f"  {line}" for line in lines))
                shown, next_beat = names, now + HEARTBEAT_S
            if now >= deadline:
                self.log(f"{why}: still failing after {int((now - start) // 60)} min; the "
                         "batch does not change the cluster, so it stops here")
                return False
            if not self.sleep_until(min(deadline, now + RECHECK_S)):
                return False

    def spawn(self, entry: Entry, attempt: int) -> Outcome:
        out_dir = Path(self.state["out_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        output = out_dir / f"{entry.key}-{attempt}.out"
        command = [*self.inject_cmd, *entry.args()]
        self.log(f"{entry.key}: attempt {attempt}: inject.py {' '.join(entry.args())} "
                 f"(output: {_rel(output)})")
        started = self.clock.now()
        lines: list[str] = []
        env = {**os.environ, "PYTHONUNBUFFERED": "1"}
        # Own session: a Ctrl-C in the terminal reaches only this driver, which passes one
        # SIGTERM on (inject.py clears on SIGTERM; a second signal would cut the clear short).
        self.forwarded = False
        self.child = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      text=True, bufsize=1, env=env, start_new_session=True)
        if self.stopping:  # a signal came while starting it
            self._on_signal(signal.SIGTERM, None)
        with output.open("a") as handle:
            assert self.child.stdout is not None
            for line in self.child.stdout:
                handle.write(f"{fmt(self.clock.now())} {line}")
                handle.flush()
                lines.append(line.rstrip("\n"))
        code = self.child.wait()
        self.child = None
        return parse_output(Outcome(code, lines, started, self.clock.now(), output))

    def quarantine(self, bundle: Path) -> Path:
        self.quarantine_dir.mkdir(parents=True, exist_ok=True)
        target = self.quarantine_dir / bundle.name
        if target.exists():
            target = self.quarantine_dir / f"{bundle.name}.{int(self.clock.now())}"
        shutil.move(str(bundle), target)
        return target

    # ------------------------------------------------------------------ one entry
    def run_entry(self, entry: Entry) -> str:
        """'ok' | 'skipped' | 'failed' | 'leak' | 'stop'."""
        records = self.state["runs"]
        old = records.get(entry.key)
        record: dict = {"key": entry.key, "entry": entry.fingerprint(),
                        "plan_entry": entry.describe(), "outcome": "running", "run_id": None,
                        "attempts": 0, "guard_waits": [], "started_at": fmt(self.clock.now()),
                        "ended_at": None, "clock": [], "outputs": []}
        if old:
            record["previous"] = [*old.pop("previous", []), old]
        records[entry.key] = record
        self.save()
        first_refusal: float | None = None
        while True:
            if self.should_stop():
                return self.finish(record, "not started", self.stopping, "stop")
            if not self.wait_for_baseline(self.reference, f"{entry.key} preflight"):
                return self.finish(record, "not started",
                                   self.stopping or "preflight failed for 15 min", "stop")
            record["clock"].append(self.clock_sample())
            record["attempts"] += 1
            self.save()
            result = self.spawn(entry, record["attempts"])
            record["outputs"].append(_rel(result.output))
            if result.guard_refused and not result.run_id and not self.stopping:
                first_refusal = first_refusal or result.ended
                until = (resolve_until(result.guard_until, result.ended)
                         if result.guard_until else None)
                wake = (until + GUARD_MARGIN_S if until is not None
                        else result.ended + GUARD_UNTIMED_WAIT_S)
                wake = max(wake, self.clock.now() + 1)
                wait = {"refused_at": fmt(result.ended), "until": fmt(until),
                        "wake_at": fmt(wake), "findings": len(result.findings)}
                record["guard_waits"].append(wait)
                shown = "\n".join(f"  {f}" for f in result.findings[:6])
                if wake - first_refusal > GUARD_GIVE_UP_S:
                    self.log(f"{entry.key}: baseline not quiet; next try at {hms(wake)} would "
                             f"be more than {GUARD_GIVE_UP_S // 3600} h after the first "
                             f"refusal ({hms(first_refusal)}): skipped\n{shown}")
                    return self.finish(record, "skipped",
                                       f"baseline not quiet for {GUARD_GIVE_UP_S // 3600} h",
                                       "skipped")
                self.log(f"{entry.key}: baseline not quiet ({len(result.findings)} finding(s)"
                         f"{', no time given' if until is None else ''}); sleeping until "
                         f"{hms(wake)} ({local(wake)})\n{shown}")
                self.save()
                slept_from = self.clock.now()
                if not self.sleep_until(wake):
                    return self.finish(record, "not started", self.stopping, "stop")
                wait["slept_s"] = int(self.clock.now() - slept_from)
                continue
            return self.after_run(entry, record, result)

    def finish(self, record: dict, outcome: str, reason: str | None, result: str) -> str:
        record.update(outcome=outcome, reason=reason, ended_at=fmt(self.clock.now()))
        self.save()
        return result

    def after_run(self, entry: Entry, record: dict, result: Outcome) -> str:
        record["run_id"] = result.run_id
        record["inject_exit"] = result.exit
        record["capture"] = {
            "replay_ok": result.replay_ok, "capture_leak_scan_clean": result.capture_leak_clean,
            "first_alert": result.first_alert, "changes": result.changes,
            "unavailable": result.unavailable, "warnings": result.warnings,
            "failed": result.capture_failed}
        rid = result.run_id
        if result.exit == 0 and rid and result.done:
            bundle = bundle_path(rid)
            record["bundle"] = _rel(bundle)
            if not bundle.exists():
                return self.failed(record, f"no bundle ({result.capture_failed or 'capture '
                                                       'output not found'})")
            if not record_path(rid).exists():
                return self.failed(record, "no record file for the run")
            leaks = {}
            for name, check in self.leak_checks.items():
                verdict, text = check(bundle)
                leaks[name] = verdict
                with result.output.open("a") as handle:
                    handle.write(f"--- {name}: {verdict}\n{text}\n")
            record["leak"] = leaks
            if any(v != "clean" for v in leaks.values()):
                moved = self.quarantine(bundle)
                record["bundle"] = _rel(moved)
                self.log(f"{entry.key}: {rid}: LEAK CHECK {leaks}; bundle moved to "
                         f"{_rel(moved)} (details in {_rel(result.output)}); stopping")
                self.stopping = "leak"
                return self.finish(record, "leak", f"leak checks {leaks}", "leak")
            self.note_capture(entry, record, result)
            outcome = "ok" if result.replay_ok and result.capture_leak_clean else "unverified"
            self.log(f"{entry.key}: {rid}: {outcome}; bundle {_rel(bundle)}, leak checks clean, "
                     f"replay check {'passed' if result.replay_ok else 'NOT REPORTED'}")
            self.finish(record, outcome, None if outcome == "ok"
                        else "capture output lacks the replay or leak scan line", outcome)
            if not self.settle(f"{entry.key} after the run"):
                return "stop"
            return "ok"
        if self.stopping or result.exit == 130:
            record["clear_failed"] = self.clear_failed(result)
            self.log(f"{entry.key}: interrupted (exit {result.exit}, run {rid or 'not started'}"
                     f", cleared: {not record['clear_failed']})")
            return self.finish(record, "interrupted", self.stopping or "inject.py interrupted",
                               "stop")
        reason = result.error or f"exit status {result.exit}"
        if result.exit == 0:
            reason = "inject.py ended without reporting a finished run"
        return self.failed(record, reason, result)

    def clear_failed(self, result: Outcome) -> bool:
        try:
            still_open = self.probe.open_run() is not None
        except Exception:
            still_open = True
        return bool(result.run_id and not result.cleared) or still_open

    def failed(self, record: dict, reason: str, result: Outcome | None = None) -> str:
        if result is not None:
            record["clear_failed"] = self.clear_failed(result)
        self.log(f"{record['key']}: FAILED ({record.get('run_id') or 'nothing injected'}): "
                 f"{reason}" + ("; its clear failed too" if record.get("clear_failed") else ""))
        self.finish(record, "failed", reason, "failed")
        if not self.settle(f"{record['key']} after the failure"):
            return "stop"
        return "failed"

    def settle(self, why: str) -> bool:
        """After a run: back to the preflight state (restarts during the run do not count),
        then remember the restart counts the next preflight compares with."""
        self.reference = None
        if not self.wait_for_baseline(None, why):
            self.stopping = self.stopping or "cluster not back to its baseline state"
            return False
        return True

    def note_capture(self, entry: Entry, record: dict, result: Outcome) -> None:
        """Warnings only: what the capture said about missing sources and the watcher."""
        notes = []
        if result.unavailable:
            notes.append(f"capture: unavailable {result.unavailable}")
        notes += [f"capture: WARNING {w}" for w in result.warnings]
        if result.first_alert == "none":
            notes.append("capture: no alert had fired at capture time")
        scenario = inject.load_scenario(entry.scenario)
        if result.injected_at and any(a["type"] in WATCHED_ACTIONS for a in scenario["actions"]):
            seen = any(at >= result.injected_at - 5 for at in result.change_times)
            record["capture"]["watcher_saw_change"] = seen
            if not seen:
                notes.append("capture: no change recorded since the injection: is the change "
                             "watcher running and writing?")
        if notes:
            self.log(f"{entry.key}: " + "\n".join(f"  {n}" for n in notes).lstrip())

    # ------------------------------------------------------------------ the whole batch
    def start_session(self, selected: list[Entry]) -> None:
        folder = self.batch_dir
        folder.mkdir(parents=True, exist_ok=True)
        self.state = self.load_state()
        if not self.state:
            day = datetime.fromtimestamp(self.clock.now(), UTC).strftime("%Y-%m-%d")
            self.state = {"plan": self.name, "log": str(folder / f"{day}.log"),
                          "summary": str(folder / f"{day}.summary.json"),
                          "out_dir": str(folder / day), "sessions": [], "runs": {}}
        self.log = Log(Path(self.state["log"]), self.clock)
        self.state["sessions"].append({"started_at": fmt(self.clock.now()), "pid": os.getpid(),
                                       "selected": [e.key for e in selected], "ended_at": None,
                                       "exit": None})
        (folder / STOP_NAME).unlink(missing_ok=True)

    def run(self, selected: list[Entry]) -> int:
        self.start_session(selected)
        records = self.state["runs"]
        todo = [e for e in selected if not is_done(records.get(e.key), e)]
        self.todo = todo
        self.log(f"batch {self.name} ({_rel(self.plan_path)}), pid {os.getpid()}: "
                 f"{len(selected)} selected, {len(selected) - len(todo)} already have a bundle "
                 f"and record file, {len(todo)} to run; log {_rel(Path(self.state['log']))}")
        for entry in selected:
            if entry not in todo:
                self.log(f"{entry.key}: done earlier ({records[entry.key]['run_id']}), skipped")
            elif (old := records.get(entry.key)) and old.get("outcome") == "leak":
                self.log(f"{entry.key}: its last run stopped the batch on a leak "
                         f"({old.get('bundle')}); running it again")
        self.save()
        code = 0
        failed_in_a_row = 0
        for entry in todo:
            self.log(f"{entry.key}: {entry.describe()}")
            result = self.run_entry(entry)
            if result == "failed":
                failed_in_a_row += 1
                if failed_in_a_row >= MAX_FAILED_IN_A_ROW:
                    self.log(f"{failed_in_a_row} failed runs in a row: stopping")
                    code = 2
                    break
            elif result in ("ok", "unverified", "skipped"):
                failed_in_a_row = 0
            if result == "leak":
                code = 3
                break
            if result == "stop" or self.stopping:
                code = 130 if (self.stopping or "").startswith("interrupted") else 2
                break
        return self.end_session(code)

    def end_session(self, code: int) -> int:
        session = self.state["sessions"][-1]
        session.update(ended_at=fmt(self.clock.now()), exit=code)
        self.save()
        summary = self.summary()
        self.log(f"batch {self.name} ended (exit {code}): "
                 + ", ".join(f"{k} {v}" for k, v in sorted(summary["totals"].items()))
                 + f"; summary {_rel(Path(self.state['summary']))}")
        if summary["record_without_bundle"]:
            self.log("runs with a record file and no kept bundle (decide before scoring): "
                     + ", ".join(summary["record_without_bundle"]))
        return code


# ----------------------------------------------------------------------------- dry run
def ready_after(action: dict) -> float:
    """S1-like actions (the process exits, the switch expires): when the pod is Ready again."""
    lasts = float(action.get("lasts_s") or 0)
    start = next((s for s in BACKOFF_STARTS_S if s >= lasts), BACKOFF_STARTS_S[-1])
    return start + 10


def estimate(entries: list[Entry], start: float, quiet_at: float | None = None,
             not_before: float | None = None) -> list[tuple[str, float, float]]:
    """(key, injection, end) per entry, with the guard's arithmetic of inject.py and the
    README's "symptoms last about 2 minutes after the clear"."""
    rows = []
    t = max(start, not_before or start)
    last_clear: float | None = None
    for entry in entries:
        baseline = entry.seconds("baseline")
        injection = t + EST_PREFLIGHT_S + baseline
        quiet = quiet_at
        if last_clear is not None:
            quiet = inject.quiet_again_at(last_clear + EST_SYMPTOMS_AFTER_CLEAR_S)
        if quiet is not None and injection < quiet:  # refused once, then after the wait
            injection = quiet + GUARD_MARGIN_S + EST_PREFLIGHT_S + baseline
        steps = _steps(entry)
        clear_end = injection + entry.seconds("observe") + EST_CAPTURE_S + EST_CLEAR_S
        for _, action in steps:
            if action.get("exits"):
                clear_end = max(clear_end, injection + ready_after(action) + 10)
        end = clear_end + entry.seconds("recover") + EST_AFTER_S
        rows.append((entry.key, injection, end))
        t = end
        if not all(handler.passive for handler, _ in steps):  # else nothing to wait out
            last_clear, quiet_at = clear_end, None
    return rows


def dry_run(batch: Batch, selected: list[Entry]) -> int:
    clock, probe = batch.clock, batch.probe
    state = batch.load_state()
    records = state.get("runs", {})
    print(f"plan {batch.name} ({_rel(batch.plan_path)}); state "
          f"{_rel(batch.state_path)}{'' if state else ' (none yet)'}")
    print(f"\n{'key':9} {'run':38} {'base':>5} {'obs':>4} {'rec':>4}  status")
    todo = []
    for entry in selected:
        record = records.get(entry.key)
        if is_done(record, entry):
            status = f"done ({record['run_id']}): skipped"
        else:
            todo.append(entry)
            status = "to run" + (f" (last: {record['outcome']})" if record else "")
        print(f"{entry.key:9} {entry.describe():38} {entry.baseline:>5} {entry.observe:>4} "
              f"{entry.recover:>4}  {status}")
    print("\ncommand per run: inject.py " + (" ".join(todo[0].args()) if todo else "-")
          + "  (scenario, target and --set from the plan)")

    now = clock.now()
    print("\npreflight (one pass, no waiting):")
    checks, _ = preflight(probe, None, now, todo)
    for check in checks:
        print(f"  {check.line()}")
    not_before = max((c.wait_until for c in checks if c.wait_until), default=None)
    batch.clock_sample()  # 30 s; batch.log has no file yet, so this goes to stdout only

    quiet_at = None
    try:
        quiet = probe.quiet_baseline(now)
        if quiet.get("last_finding"):
            quiet_at = inject.quiet_again_at(quiet["last_finding"])
            print(f"  baseline now: not quiet ({len(quiet['findings'])} finding(s)); the first "
                  f"run is refused until {hms(quiet_at)} at the earliest")
        else:
            print("  baseline now: quiet" + (f" (unchecked: {quiet['unchecked']})"
                                             if quiet.get("unchecked") else ""))
    except Exception as exc:
        print(f"  baseline now: cannot check ({_short(exc)})")

    if todo:
        rows = estimate(todo, now, quiet_at, not_before)
        print(f"\nexpected timeline if started now ({local(now)}; estimates: guard refuses each "
              f"run until about {inject.QUIET_LOOKBACK_S // 60 + 1} min after the last one's "
              f"symptoms end, + {GUARD_MARGIN_S} s margin, preflight, baseline):")
        for key, injection, end in rows:
            print(f"  {key:9} injection ~{local(injection)}   done ~{local(end)}")
        total = rows[-1][2] - now
        print(f"  end ~{local(rows[-1][2])} ({fmt(rows[-1][2])}), "
              f"{int(total // 3600)} h {int(total % 3600 // 60)} min from now")
        reader = READER_KUBECONFIG if READER_KUBECONFIG.is_absolute() else ROOT / READER_KUBECONFIG
        if reader.exists():  # its age from the file's time; the file is not opened
            expires = reader.stat().st_mtime + READER_TOKEN_S
            verdict = ("OK" if expires > rows[-1][2] + 3600
                       else "EXPIRES BEFORE THE END: run make rbac-tokens just before starting")
            print(f"  reader token (capture, watcher): file written {local(reader.stat().st_mtime)}"
                  f", a {READER_TOKEN_S // 3600} h token ends ~{local(expires)}: {verdict}")
    failed = [c for c in checks if not c.ok and not c.wait_until]
    print(f"\npreflight: {'OK' if not failed else f'{len(failed)} check(s) FAIL'}"
          + (" (the load generator check only waits)" if not failed and not_before else ""))
    return 0 if not failed else 1


# ----------------------------------------------------------------------------- command line
def main(argv: list[str] | None = None, **batch_kwargs: Any) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--plan", type=Path, default=DEFAULT_PLAN)
    parser.add_argument("--dry-run", action="store_true",
                        help="print the plan, the expected timeline and one preflight pass; "
                             "changes nothing")
    parser.add_argument("--only", help="comma-separated keys")
    parser.add_argument("--start-at", help="key to start from (plan order)")
    args = parser.parse_args(argv)
    try:
        name, entries = load_plan(args.plan)
        selected = select(entries, args.only, args.start_at)
    except BatchError as exc:
        print(f"batch: {exc}", file=sys.stderr)
        return 1
    batch = Batch(args.plan, name, entries, **batch_kwargs)
    if args.dry_run:
        return dry_run(batch, selected)
    batch.batch_dir.mkdir(parents=True, exist_ok=True)
    lock = (batch.batch_dir / f".{name}.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(f"batch: another batch {name} is running (lock {batch.batch_dir}/.{name}.lock)",
              file=sys.stderr)
        return 1
    previous = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    for sig in previous:
        signal.signal(sig, batch._on_signal)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)  # a closed terminal does not end the batch
    try:
        return batch.run(selected)
    except Exception:  # unattended: the reason belongs in the log, not only on a terminal
        batch.log("batch crashed:\n" + traceback.format_exc())
        if batch.child and batch.child.poll() is None:
            batch.log(f"inject.py (pid {batch.child.pid}) is still running and clears its own "
                      "run; check `inject.py status` after it ends")
        return 2
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        lock.close()


if __name__ == "__main__":
    sys.exit(main())
