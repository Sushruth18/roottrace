#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Switch Prometheus' alert rules between the standard and the demo profile.

    uv run scripts/alert_profile.py status
    uv run scripts/alert_profile.py demo       # make demo-profile
    uv run scripts/alert_profile.py standard   # make standard-profile

The two profiles have the same alerts; only `for:` and the group's evaluation interval differ
(docs/demo-profile.md). Prometheus has no /-/reload here, so a switch works the way `make
obs-up` does: a new hash-named prometheus-rules ConfigMap, and the Deployment rolls onto it.
Only that ConfigMap and the Deployment's `rules` volume are written, both in `observability`.
A switch that changes nothing writes nothing.

The active profile is what Prometheus has loaded (GET /api/v1/rules), cross-checked with the
annotation roottrace.io/alert-profile on the ConfigMap the Deployment mounts. chaos/inject.py
(--capture) and chaos/batch.py call `standard_problem` from here.

A restart makes Prometheus forget pending and firing alerts (their `for:` is under the 10 min
restore limit), and RootTrace would mark them resolved: a switch is refused while there are any
(--force overrides). `demo` is also refused while a capture run or a batch is running.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
OBS_DIR = ROOT / "deploy" / "observability"
CONTEXT = "kind-roottrace"
NAMESPACE = "observability"
DEPLOYMENT = "prometheus"
VOLUME = "rules"
CONFIGMAP_PREFIX = "prometheus-rules-"
ANNOTATION = "roottrace.io/alert-profile"
PROMETHEUS_URL = os.environ.get("RT_PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
# profile -> (kustomization that renders its ConfigMap, its rules file)
PROFILES = {
    "standard": (OBS_DIR, OBS_DIR / "prometheus" / "rules" / "standard.yaml"),
    "demo": (OBS_DIR / "demo-profile", OBS_DIR / "demo-profile" / "rules.yaml"),
}
LOAD_TIMEOUT_S = 180
LOAD_POLL_S = 3.0

Kubectl = Callable[..., str]  # (*args, stdin=None) -> stdout; raises if kubectl fails
GetJson = Callable[[str, dict], tuple[int, Any]]  # (url, params) -> (status, body)
Timings = dict[str, tuple[int, int]]  # alert name -> (for seconds, evaluation interval seconds)


class ProfileError(Exception):
    """A refusal or failure that the user should read; no traceback."""


def kubectl(*args: str, stdin: str | None = None) -> str:
    result = subprocess.run(["kubectl", "--context", CONTEXT, *args], input=stdin,
                            capture_output=True, text=True, check=False, timeout=240)
    if result.returncode != 0:
        raise ProfileError(f"kubectl {' '.join(args[:3])} failed: {result.stderr.strip()}")
    return result.stdout


def get_json(url: str, params: dict) -> tuple[int, Any]:
    full = f"{url}?{urllib.parse.urlencode(params)}" if params else url
    with urllib.request.urlopen(full, timeout=10) as response:
        return response.status, json.loads(response.read() or b"null")


def _seconds(text: str | int) -> int:
    parts = re.fullmatch(r"(?:(\d+)m)?(?:(\d+)s)?", str(text))
    if not parts or not any(parts.groups()):
        raise ProfileError(f"cannot read the duration {text!r}")
    return int(parts.group(1) or 0) * 60 + int(parts.group(2) or 0)


def expected(profile: str) -> Timings:
    """What Prometheus must report once `profile` is loaded."""
    config = yaml.safe_load((OBS_DIR / "prometheus" / "prometheus.yml").read_text())
    default = config["global"]["evaluation_interval"]
    rules = yaml.safe_load(PROFILES[profile][1].read_text())
    return {rule["alert"]: (_seconds(rule.get("for", "0s")),
                            _seconds(group.get("interval", default)))
            for group in rules["groups"] for rule in group["rules"]}


def loaded(get: GetJson, prometheus_url: str) -> Timings:
    status, body = get(f"{prometheus_url}/api/v1/rules", {})
    if status != 200 or not isinstance(body, dict) or body.get("status") != "success":
        raise ProfileError(f"Prometheus /api/v1/rules answered HTTP {status}")
    return {rule["name"]: (int(rule["duration"]), int(group["interval"]))
            for group in body["data"]["groups"] for rule in group["rules"]
            if rule.get("type", "alerting") == "alerting"}


def describe_timings(timings: Timings) -> str:
    return ", ".join(f"{name} for={wait}s every={every}s"
                     for name, (wait, every) in sorted(timings.items())) or "no alert rules"


@dataclass(frozen=True)
class State:
    configmap: str  # the one the Prometheus Deployment mounts
    annotation: str | None  # its profile annotation
    timings: Timings  # what Prometheus has loaded

    @property
    def profile(self) -> str | None:
        """"standard", "demo", or None when what is loaded is neither, or the annotation
        says something else."""
        for name in PROFILES:
            if self.timings == expected(name):
                return name if self.annotation in (None, name) else None
        return None

    def describe(self) -> str:
        return (f"{self.profile or 'neither standard nor demo'} ({self.configmap}, annotation "
                f"{self.annotation or 'none'}; loaded: {describe_timings(self.timings)})")


def read_state(run: Kubectl, get: GetJson, prometheus_url: str) -> State:
    deployment = json.loads(run("get", "deployment", DEPLOYMENT, "-n", NAMESPACE, "-o", "json"))
    configmap = next((v["configMap"]["name"]
                      for v in deployment["spec"]["template"]["spec"]["volumes"]
                      if v["name"] == VOLUME), None)
    if configmap is None:
        raise ProfileError(f"deployment {DEPLOYMENT} has no `{VOLUME}` volume")
    meta = json.loads(run("get", "configmap", configmap, "-n", NAMESPACE, "-o", "json"))
    annotation = (meta.get("metadata", {}).get("annotations") or {}).get(ANNOTATION)
    return State(configmap, annotation, loaded(get, prometheus_url))


def standard_problem(run: Kubectl, get: GetJson, prometheus_url: str) -> str | None:
    """Why a bundle must not be captured now, or None when the standard rules are active.
    An unreadable profile is a problem too: it must be known."""
    try:
        state = read_state(run, get, prometheus_url)
    except Exception as exc:  # noqa: BLE001 -- any failed read means: not verified
        lines = str(exc).strip().splitlines()
        return (f"cannot read the alert profile ({type(exc).__name__}: "
                f"{lines[0][:160] if lines else ''}); it must be standard for a capture")
    if state.profile == "standard":
        return None
    return (f"alert profile is {state.describe()}: bundles are captured with the standard rules "
            "only (make standard-profile)")


def render_configmap(profile: str) -> dict:
    """The profile's prometheus-rules ConfigMap, as kustomize names it (hash suffix)."""
    result = subprocess.run(["kubectl", "kustomize", str(PROFILES[profile][0])],
                            capture_output=True, text=True, check=False, timeout=60)
    if result.returncode != 0:
        raise ProfileError(f"kubectl kustomize failed: {result.stderr.strip()}")
    for doc in yaml.safe_load_all(result.stdout):
        if doc and doc["kind"] == "ConfigMap" \
                and doc["metadata"]["name"].startswith(CONFIGMAP_PREFIX):
            return doc
    raise ProfileError(f"no {CONFIGMAP_PREFIX}* ConfigMap in {PROFILES[profile][0]}")


def active_alerts(get: GetJson, prometheus_url: str) -> list[str]:
    status, body = get(f"{prometheus_url}/api/v1/alerts", {})
    if status != 200 or not isinstance(body, dict):
        raise ProfileError(f"Prometheus /api/v1/alerts answered HTTP {status}")
    return [f"{a['labels'].get('alertname')}/{a['labels'].get('service_name')} {a.get('state')}"
            for a in body["data"]["alerts"]]


def capture_processes() -> list[str]:
    """Running `inject.py run --capture` or batch.py (not a dry run) processes."""
    result = subprocess.run(["pgrep", "-af", r"(inject|batch)\.py"], capture_output=True,
                            text=True, check=False, timeout=30)
    found = []
    for line in result.stdout.splitlines():
        pid, _, command = line.partition(" ")
        words = command.split()
        if not words or not re.search(r"(^|/)(python[0-9.]*|uv)$", words[0]):
            continue  # a shell or an editor that only mentions them
        capture = "inject.py run " in command and "--capture" in words
        batch = "batch.py" in command and "--dry-run" not in words
        if capture or batch:
            found.append(f"pid {pid}")
    return found


def switch(target: str, run: Kubectl, get: GetJson, prometheus_url: str, *, force: bool = False,
           render: Callable[[str], dict] = render_configmap,
           busy: Callable[[], list[str]] = capture_processes,
           sleep: Callable[[float], None] = time.sleep,
           clock: Callable[[], float] = time.monotonic) -> State:
    """Make `target` the active profile and return the state read back from Prometheus."""
    state = read_state(run, get, prometheus_url)
    desired = render(target)
    name = desired["metadata"]["name"]
    if state.configmap == name and state.annotation == target and state.profile == target:
        print(f"{target} profile already active: nothing to do")
        return state
    if target == "demo" and (running := busy()):
        raise ProfileError(f"a capture run or batch is running ({', '.join(running)}): it needs "
                           "the standard rules. Nothing changed")
    restart = state.configmap != name
    if restart and not force and (alerts := active_alerts(get, prometheus_url)):
        raise ProfileError("alerts are pending or firing (" + ", ".join(alerts) + "): restarting "
                           "Prometheus would forget them and RootTrace would mark them resolved. "
                           "Wait until they clear, or FORCE=1. Nothing changed")
    run("apply", "-n", NAMESPACE, "-f", "-", stdin=json.dumps(desired))
    if restart:
        patch = {"spec": {"template": {"spec": {"volumes": [
            {"name": VOLUME, "configMap": {"name": name}}]}}}}
        run("patch", "deployment", DEPLOYMENT, "-n", NAMESPACE, "--type", "strategic",
            "-p", json.dumps(patch))
        print(f"deployment {DEPLOYMENT}: rules ConfigMap {state.configmap} -> {name}; waiting "
              "for the new pod", flush=True)
    else:
        print(f"{name} is already mounted: annotation set, no restart")
    run("rollout", "status", f"deployment/{DEPLOYMENT}", "-n", NAMESPACE,
        f"--timeout={LOAD_TIMEOUT_S}s")
    deadline = clock() + LOAD_TIMEOUT_S
    last = "no answer"
    while True:
        try:
            now = read_state(run, get, prometheus_url)
            if now.profile == target and now.configmap == name:
                return now
            last = now.describe()
        except (OSError, ValueError, ProfileError) as exc:  # starting up
            last = f"{type(exc).__name__}: {exc}"
        if clock() >= deadline:
            raise ProfileError(f"Prometheus did not load the {target} rules within "
                               f"{LOAD_TIMEOUT_S} s: {last}")
        sleep(LOAD_POLL_S)


def _report(state: State) -> None:
    for name, (wait, every) in sorted(state.timings.items()):
        print(f"  loaded (/api/v1/rules): {name}  for={wait}s  evaluated every {every}s")
    print(f"active alert profile: {state.profile or 'UNKNOWN'}  (ConfigMap {state.configmap}, "
          f"annotation {state.annotation or 'none'})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("profile", choices=[*PROFILES, "status"])
    parser.add_argument("--force", action="store_true",
                        help="switch even while alerts are pending or firing")
    args = parser.parse_args(argv)
    try:
        current = subprocess.run(["kubectl", "config", "current-context"], capture_output=True,
                                 text=True, check=False, timeout=30).stdout.strip()
        if current != CONTEXT:
            raise ProfileError(f"current kubectl context is {current or 'unset'!r}, expected "
                               f"{CONTEXT!r}")
        if args.profile == "status":
            state = read_state(kubectl, get_json, PROMETHEUS_URL)
        else:
            state = switch(args.profile, kubectl, get_json, PROMETHEUS_URL, force=args.force)
        _report(state)
    except (ProfileError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"alert_profile: {exc}", file=sys.stderr)
        return 1
    return 0 if state.profile else 1


if __name__ == "__main__":
    sys.exit(main())
