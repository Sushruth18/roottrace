#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Fault injection for the RootTrace demo cluster, with ground truth.

    uv run chaos/inject.py inject --scenario S7 --target payment [--run-id R] [--gt-dir DIR]
    uv run chaos/inject.py clear  --run-id R [--gt-dir DIR]
    uv run chaos/inject.py run    --scenario S7 --target payment --baseline 3m --observe 5m --recover 2m
                                  [--capture] [--set name=value]
    uv run chaos/inject.py status
    uv run chaos/inject.py render --scenario S4 --target payment [--set name=value] [--run-id R]
    uv run chaos/inject.py cleanup [--namespace shop]

`run --capture` freezes the telemetry of the run into a bundle after the observe phase and
before the clear (backend: python -m app.telemetry.capture), next to the ground truth folder:
eval/bundles/<run_id>.json.gz, or .local/bundles/ for a --gt-dir under .local. A failed
capture is noted in the ground truth ("capture_failed") and the run goes on.

Alert profile: `run --capture` refuses to start unless Prometheus runs the standard alert
rules (scripts/alert_profile.py, docs/demo-profile.md). Without --capture either profile is fine.

Quiet baseline: right before injecting, `run` asks Prometheus (and Jaeger) whether the app's
namespace had any 5xx, any pending or firing alert, or any error trace in the last 45 minutes
(the part of the bundle's window before the injection: capture starts it 45 minutes before the
first alert, cut to the minute: 30 minutes of scorer baseline plus 15 of incident window). With
--capture a noisy baseline refuses the run, unless --allow-noisy-baseline; without --capture it
only warns. Both say how long to wait. The result goes into the ground truth as
`baseline_check`.

`cleanup` deletes PodNetworkChaos objects with an empty spec that Chaos Mesh leaves in the
app's namespace after a NetworkChaos is gone (a clear does the same by itself).

A scenario may have `params` (see S6.yaml): defaults for its {placeholders}, changed with --set.
An integer default (S4.yaml) takes only digits. {run_tag} is 8 hex characters derived from the
run ID, for names of objects a scenario creates (S4: exp-{run_tag}): not the run ID itself.
`render` prints a scenario's actions with every placeholder filled in and touches nothing.

Composite scenarios (C2.yaml): an action `{type: scenario, scenario: S4}` stands for that
scenario's own actions and parameters. `after_s` on an action: wait until the earlier ones are
in effect, then that many seconds, then apply it. `root_cause: true` names the action whose
time and state the ground truth records (default: the first). `clear_order: reverse` undoes the
last action first. --observe counts from the first change.

C1.yaml (`manual_alert`) changes nothing in the cluster: it files one alert with POST
/api/alerts (--api-url or RT_API_URL, default http://localhost:8000). Its capture goes through
scripts/capture_with_alert.py, which puts that alert into the bundle and anchors the window on
it.

A scenario is a YAML file in chaos/scenarios/ (see S7.yaml and S6.yaml). To add one, write the
file and, if it needs a kind of change that does not exist yet, add a Handler to ACTIONS below:
`capture` reads what `restore` will need (saved before anything is changed), `apply` changes the
cluster, `wait` blocks until the change is live, `state` is what the ground truth records, and
`mismatch` says whether a clear really put things back. Nothing else in this file knows about a
scenario.

What reaches the cluster: only what a handler changes (S7: the image and the commit annotation;
S6: one ConfigMap value and the restart annotation of `kubectl rollout restart`; S4: one Chaos
Mesh object in chaos-testing, named exp-{run_tag}, and on clear the deletion of the empty
PodNetworkChaos objects Chaos Mesh leaves in shop), through kubectl's default field managers.
S1 and S3 (`admin_call`) change no object: one request to the container's loopback admin port
through `kubectl exec` (no Event), which ShopLite keeps in a marker file in the pod's emptyDir.
No scenario ID, run ID or label.

A handler may wait differently after inject and after clear (`wait_applied`, `wait_restored`;
both default to `wait`): S1's clear has nothing to call and waits until the pod is Ready.
What stays on the host: the ground truth file (<gt-dir>/<run_id>.json) and the state file
.local/inject_state.json, which makes a second injection refuse while one is open.

Every cluster call names the context kind-roottrace and is refused when the current context is
anything else.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import alert_profile  # scripts/: which alert rules Prometheus runs)

SCENARIO_DIR = Path(__file__).resolve().parent / "scenarios"
DEFAULT_GT_DIR = ROOT / "eval" / "ground_truth"
EVAL_DIR = ROOT / "eval"
LOCAL_DIR = ROOT / ".local"
LOCAL_ONLY_SCENARIOS = frozenset({"S8", "S9"})
STATE_FILE = LOCAL_DIR / "inject_state.json"
# The ShopLite release repository: a release_tag action takes its commit annotation from there.
SHOP_REPO = Path(os.environ.get("RT_SHOP_REPO") or ROOT.parent / "shoplite")
CONTEXT = "kind-roottrace"
ROLLOUT_TIMEOUT = "300s"
BACKEND_DIR = ROOT / "backend"
CAPTURE_TIMEOUT_S = 300  # the clear must not wait for ever
CHAOS_INJECT_TIMEOUT_S = 90  # Chaos Mesh normally reports AllInjected within a few seconds
CHAOS_DELETE_TIMEOUT = "120s"
CHAOS_POLL_S = 2.0
CHAOS_NAMESPACE = "chaos-testing"  # where the Chaos Mesh objects of a scenario live
ADMIN_PORT = 9000  # ShopLite's loopback-only operator server (apps/shoplite/shoplite/admin.py)
POD_POLL_S = 5.0
EXIT_SEEN_TIMEOUT_S = 90  # an admin call that ends the process: its restart shows by then
ADMIN_RETRY_TIMEOUT_S = 180  # a clear's admin call waits this long for a restarting container
BACKOFF_MAX_S = 300  # the kubelet's longest CrashLoopBackOff delay
READY_MARGIN_S = 120  # start-up, probes and slack on top of a wait for Ready
POD_NETWORK_CHAOS = "podnetworkchaos.chaos-mesh.org"  # Chaos Mesh's per-pod record of a NetworkChaos
# Quiet-baseline check. Same host ports and RT_ variable names as the backend's settings.
PROMETHEUS_URL = os.environ.get("RT_PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
JAEGER_URL = os.environ.get("RT_JAEGER_URL", "http://localhost:16686").rstrip("/")
API_URL = os.environ.get("RT_API_URL", "http://localhost:8000").rstrip("/")  # --api-url
CAPTURE_WITH_ALERT = ROOT / "scripts" / "capture_with_alert.py"
# The bundle's window before its first alert, as backend/app/telemetry/collect.py has it (this
# script does not import the backend; a test compares them).
INCIDENT_LOOKBACK_S = 15 * 60
BASELINE_LOOKBACK_S = 30 * 60
QUIET_LOOKBACK_S = INCIDENT_LOOKBACK_S + BASELINE_LOOKBACK_S  # quiet needed before injecting
QUIET_STEP_S = 15  # the alert rules' evaluation interval
QUIET_TRACE_LIMIT = 20  # error traces asked for per service; one is enough to refuse
HTTP_TIMEOUT_S = 10
RUN_ID_RE = re.compile(r"^r-(\d{8})-(\d{3})\.json$")
SCENARIO_ID_RE = re.compile(r"^[A-Z][0-9]+$")


class InjectError(Exception):
    """A refusal or failure that the user should read; no traceback."""


# ----------------------------------------------------------------------------- small helpers
def fmt_ts(epoch: float) -> str:
    """UTC, millisecond precision, e.g. 2026-12-02T14:30:00.123Z."""
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse_ts(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()  # 3.11+ reads a trailing Z


def now() -> str:
    """The host clock, like every timestamp in the ground truth."""
    return fmt_ts(time.time())


def parse_duration(text: str) -> int:
    """'90s', '3m', '1h30m' or a plain number of seconds -> seconds."""
    text = text.strip().lower()
    if text.isdigit():
        return int(text)
    parts = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", text)
    if not text or not parts:
        raise InjectError(f"bad duration {text!r}; use e.g. 90s, 3m, 1h30m")
    hours, minutes, seconds = (int(part or 0) for part in parts.groups())
    return hours * 3600 + minutes * 60 + seconds


def render(value: Any, params: dict[str, str]) -> Any:
    """Fill {placeholders} in every string of a nested structure. An unknown one is an error."""
    if isinstance(value, str):
        try:
            return value.format_map(params)
        except KeyError as exc:
            raise InjectError(f"unknown placeholder {exc} in {value!r}") from None
    if isinstance(value, list):
        return [render(item, params) for item in value]
    if isinstance(value, dict):
        return {key: render(item, params) for key, item in value.items()}
    return value


def write_json_atomic(path: Path, data: Any) -> None:
    """Write to a temporary file in the same folder, flush it to disk, then rename over `path`.

    A reader sees the old file or the new one, never half of one.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


# ----------------------------------------------------------------------------- scenarios
def load_scenario(scenario_id: str) -> dict:
    if not SCENARIO_ID_RE.fullmatch(scenario_id):
        raise InjectError(f"bad scenario ID {scenario_id!r}")
    path = SCENARIO_DIR / f"{scenario_id}.yaml"
    if not path.is_file():
        known = ", ".join(sorted(p.stem for p in SCENARIO_DIR.glob("*.yaml"))) or "none"
        raise InjectError(f"no scenario {scenario_id} (have: {known})")
    scenario = yaml.safe_load(path.read_text())
    missing = {"id", "targets", "actions", "truth"} - set(scenario)
    if missing:
        raise InjectError(f"{path.name} lacks {sorted(missing)}")
    if scenario["id"] != scenario_id:
        raise InjectError(f"{path.name} declares id {scenario['id']!r}")
    scenario = _include(scenario)
    for action in scenario["actions"]:
        if action.get("type") not in ACTIONS:
            raise InjectError(f"{path.name}: unknown action type {action.get('type')!r}")
    return scenario


def _include(scenario: dict) -> dict:
    """Replace each `{type: scenario, scenario: <id>}` action with that scenario's actions, as
    they are there, and take over its parameters (this file's own win). The action's other keys
    (after_s, root_cause) go to the first of them."""
    if not any(a.get("type") == "scenario" for a in scenario["actions"]):
        return scenario
    actions: list[dict] = []
    params: dict = {}
    for action in scenario["actions"]:
        if action.get("type") != "scenario":
            actions.append(action)
            continue
        included = load_scenario(action["scenario"])
        first, *rest = included["actions"]
        extra = {k: v for k, v in action.items() if k not in ("type", "scenario")}
        actions += [{**first, **extra}, *rest]
        params.update(included.get("params") or {})
    return {**scenario, "actions": actions,
            "params": {**params, **(scenario.get("params") or {})}}


# ----------------------------------------------------------------------------- the cluster
def ensure_context() -> None:
    """Abort unless kubectl's current context is the demo cluster."""
    result = subprocess.run(
        ["kubectl", "config", "current-context"], capture_output=True, text=True, check=False
    )
    current = result.stdout.strip()
    if result.returncode != 0 or current != CONTEXT:
        raise InjectError(f"current kubectl context is {current or 'unset'!r}, expected {CONTEXT!r}")


def kubectl(*args: str, stdin: str | None = None) -> str:
    """Run kubectl against the demo cluster and return stdout. Default field manager."""
    result = subprocess.run(
        ["kubectl", "--context", CONTEXT, *args], input=stdin, capture_output=True, text=True,
        check=False,
    )
    if result.returncode != 0:
        raise InjectError(f"kubectl {' '.join(args[:3])} failed: {result.stderr.strip()}")
    return result.stdout


class Kube:
    """The few cluster operations the handlers need. Tests replace `kubectl`, not this class."""

    def get_deployment(self, namespace: str, name: str) -> dict:
        return json.loads(kubectl("get", "deployment", name, "-n", namespace, "-o", "json"))

    def patch_deployment(self, namespace: str, name: str, patch: dict) -> None:
        kubectl("patch", "deployment", name, "-n", namespace, "--type", "strategic",
                "-p", json.dumps(patch))

    def get_configmap(self, namespace: str, name: str) -> dict:
        return json.loads(kubectl("get", "configmap", name, "-n", namespace, "-o", "json"))

    def patch_configmap(self, namespace: str, name: str, data: dict) -> None:
        # A merge patch changes only the keys given; a null removes one.
        kubectl("patch", "configmap", name, "-n", namespace, "--type", "merge",
                "-p", json.dumps({"data": data}))

    def restart_deployment(self, namespace: str, name: str) -> None:
        kubectl("rollout", "restart", f"deployment/{name}", "-n", namespace)

    def wait_rollout(self, namespace: str, name: str) -> None:
        kubectl("rollout", "status", f"deployment/{name}", "-n", namespace,
                f"--timeout={ROLLOUT_TIMEOUT}")

    def list_objects(self, resource: str, namespace: str) -> list[dict]:
        return json.loads(kubectl("get", resource, "-n", namespace, "-o", "json"))["items"]

    def get_object(self, resource: str, namespace: str, name: str) -> dict | None:
        """The object, or None if there is none by that name."""
        out = kubectl("get", resource, name, "-n", namespace, "-o", "json", "--ignore-not-found")
        return json.loads(out) if out.strip() else None

    def create_object(self, manifest: dict) -> None:
        # create, not apply: refuses an object that is already there, adds no annotation.
        kubectl("create", "-f", "-", stdin=json.dumps(manifest))

    def delete_object(self, resource: str, namespace: str, name: str) -> None:
        """Delete and wait until it is gone (its finalizers have run)."""
        kubectl("delete", resource, name, "-n", namespace, "--ignore-not-found", "--wait=true",
                f"--timeout={CHAOS_DELETE_TIMEOUT}")

    def pods(self, namespace: str, app: str) -> list[dict]:
        """The pods labelled app=<app> that are not being deleted."""
        items = json.loads(kubectl("get", "pods", "-n", namespace, "-l", f"app={app}",
                                   "-o", "json"))["items"]
        return [pod for pod in items if not pod["metadata"].get("deletionTimestamp")]

    def admin_request(self, namespace: str, pod: str, container: str, method: str, path: str,
                      body: str = "") -> tuple[int, Any]:
        """One request to the container's loopback admin port, through `kubectl exec` (which
        writes no Kubernetes Event). Returns (HTTP status, parsed JSON body)."""
        out = kubectl("exec", "-n", namespace, pod, "-c", container, "--", "python", "-c",
                      ADMIN_CLIENT, method, path, body)
        status, _, text = out.partition("\n")
        try:
            return int(status), json.loads(text) if text.strip() else None
        except ValueError:
            raise InjectError(f"admin call {method} {path} on {pod}: unreadable answer") from None

    def deployment_state(self, namespace: str, name: str, container: str) -> dict:
        """The image and commit annotation as they are now, and the revision number."""
        deployment = self.get_deployment(namespace, name)
        template = deployment["spec"]["template"]
        image = next(c["image"] for c in template["spec"]["containers"] if c["name"] == container)
        return {
            "image": image,
            "commit_annotation": (template["metadata"].get("annotations") or {}).get(COMMIT_KEY),
            "revision": deployment["metadata"].get("annotations", {}).get(REVISION_KEY),
        }


COMMIT_KEY = "roottrace.io/commit"
REVISION_KEY = "deployment.kubernetes.io/revision"
# Runs inside the container (python is there, curl is not): argv = method, path, JSON body.
# Prints the status, a newline and the body; HTTP errors are answers too.
ADMIN_CLIENT = (
    "import sys, urllib.request as u\n"
    "m, p, b = sys.argv[1:4]\n"
    f"r = u.Request('http://127.0.0.1:{ADMIN_PORT}' + p, data=b.encode() or None, method=m,"
    " headers={'content-type': 'application/json'})\n"
    "try:\n"
    "    x = u.urlopen(r, timeout=10)\n"
    "except u.HTTPError as e:\n"
    "    x = e\n"
    "print(x.status if hasattr(x, 'status') else x.code)\n"
    "print(x.read().decode())\n"
)


# ----------------------------------------------------------------------------- action handlers
# Every method gets the action with its {placeholders} filled in.
class Handler:
    """One kind of change. See the module docstring for what each method is for."""

    # True: clear runs `restore` even if `apply` is not known to have happened, as long as an
    # earlier action was applied (a restart is harmless, and the earlier change needs it).
    restore_even_if_not_applied = False
    # True: nothing in the cluster changes, so there are no symptoms to wait out (batch.py).
    passive = False

    def capture(self, action: dict, kube: Kube) -> dict:
        raise NotImplementedError

    def apply(self, action: dict, before: dict, kube: Kube) -> dict | None:
        """May return what only the change itself tells; kept as before["applied"]."""
        raise NotImplementedError

    def restore(self, action: dict, before: dict, kube: Kube) -> None:
        raise NotImplementedError

    def wait(self, action: dict, kube: Kube) -> None:
        """Block until the change is in effect."""

    def wait_applied(self, action: dict, before: dict, kube: Kube) -> None:
        """After apply: block until the change is in effect. Default: wait()."""
        self.wait(action, kube)

    def wait_restored(self, action: dict, before: dict | None, kube: Kube) -> None:
        """After restore: block until things are back. Default: wait()."""
        self.wait(action, kube)

    def preview(self, action: dict) -> list[str]:
        """What `render` prints besides the action: the commands apply and restore would run."""
        return []

    def state(self, action: dict, kube: Kube) -> dict:
        """What is there now: the ground truth's `after`. A "revision" key fills {revision}."""
        return {}

    def record(self, state: dict) -> dict:
        """A captured or current state as written to the ground truth."""
        return state

    def after(self, action: dict, before: dict, kube: Kube) -> dict:
        """The state recorded as `after` once the change is in effect. Default: state()."""
        return self.state(action, kube)

    def bundle_alerts(self, action: dict, before: dict) -> list[dict]:
        """Alerts of this change that Prometheus does not know about, for the capture."""
        return []

    def mismatch(self, action: dict, before: dict, kube: Kube) -> str | None:
        """After a restore: why things are not as before, or None if they are."""
        return None

    def describe(self, action: dict, state: dict) -> str:
        return ""


def _image_patch(action: dict, image: str, annotation: str | None) -> dict:
    # A null annotation removes it, which restores a deployment that had none.
    return {"spec": {"template": {
        "metadata": {"annotations": {COMMIT_KEY: annotation}},
        "spec": {"containers": [{"name": action["container"], "image": image}]},
    }}}


def release_note(tag: str) -> str:
    """"<short sha> <subject>" of the commit a release tag of SHOP_REPO points at."""
    result = subprocess.run(
        ["git", "-C", str(SHOP_REPO), "log", "-1", "--format=%h %s", f"refs/tags/{tag}", "--"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0 or not result.stdout.strip():
        raise InjectError(f"no tag {tag} in {SHOP_REPO} (RT_SHOP_REPO)")
    return result.stdout.strip()


class SetDeploymentImage(Handler):
    """Move a deployment to another image and set its commit annotation: the one given in
    `annotations`, or with `release_tag` the commit of that tag, read when it is applied."""

    def capture(self, action: dict, kube: Kube) -> dict:
        return kube.deployment_state(action["namespace"], action["deployment"], action["container"])

    state = capture

    def apply(self, action: dict, before: dict, kube: Kube) -> None:
        if tag := action.get("release_tag"):
            annotation = release_note(tag)
        else:
            annotation = action.get("annotations", {}).get(COMMIT_KEY)
        kube.patch_deployment(action["namespace"], action["deployment"],
                              _image_patch(action, action["image"], annotation))

    def restore(self, action: dict, before: dict, kube: Kube) -> None:
        kube.patch_deployment(action["namespace"], action["deployment"],
                              _image_patch(action, before["image"], before["commit_annotation"]))

    def wait(self, action: dict, kube: Kube) -> None:
        kube.wait_rollout(action["namespace"], action["deployment"])

    def record(self, state: dict) -> dict:
        return {"image": state["image"], "commit_annotation": state["commit_annotation"]}

    def mismatch(self, action: dict, before: dict, kube: Kube) -> str | None:
        current = self.capture(action, kube)
        if self.record(current) == self.record(before):
            return None
        return f"{action['deployment']} is on {current['image']} after clear, expected {before['image']}"

    def describe(self, action: dict, state: dict) -> str:
        return f"{action['deployment']} on {state['image']}"


def _env_patch(container: str, name: str, value: str | None = None) -> dict:
    entry = {"name": name, "$patch": "delete"} if value is None else {"name": name, "value": value}
    return {"spec": {"template": {"spec": {"containers": [{"name": container, "env": [entry]}]}}}}


class PatchDeploymentEnv(Handler):
    """Set one explicit container env entry on a Deployment without touching ConfigMaps."""

    def capture(self, action: dict, kube: Kube) -> dict:
        deployment = kube.get_deployment(action["namespace"], action["deployment"])
        containers = deployment["spec"]["template"]["spec"].get("containers") or []
        container = next(
            (c for c in containers if c.get("name") == action["container"]),
            None,
        )
        if container is None:
            raise InjectError(
                f"deployment/{action['deployment']} has no container {action['container']!r}"
            )
        entry = next(
            (e for e in container.get("env") or [] if e.get("name") == action["name"]),
            None,
        )
        value_from = entry.get("valueFrom") if entry else None
        value = (
            str(entry.get("value", ""))
            if entry is not None and value_from is None and "value" in entry
            else None
        )
        return {
            "deployment": action["deployment"],
            "container": action["container"],
            "name": action["name"],
            "present": entry is not None,
            "value": value,
            "value_from": value_from,
            "revision": deployment.get("metadata", {}).get("annotations", {}).get(REVISION_KEY),
        }

    state = capture

    def apply(self, action: dict, before: dict, kube: Kube) -> None:
        if before["present"]:
            if before["value"] == action["value"] and not before.get("value_from"):
                raise InjectError(
                    f"deployment/{action['deployment']} container {action['container']} "
                    f"env {action['name']} is already {action['value']!r}: "
                    "left over from an earlier run? Restore it first"
                )
            raise InjectError(
                f"deployment/{action['deployment']} container {action['container']} "
                f"already defines env {action['name']}: refusing to overwrite pre-existing entry"
            )
        kube.patch_deployment(
            action["namespace"],
            action["deployment"],
            _env_patch(action["container"], action["name"], action["value"]),
        )

    def restore(self, action: dict, before: dict, kube: Kube) -> None:
        action["_mutated"] = False
        current = self.capture(action, kube)
        if not current["present"]:
            if before and before.get("_clear_rollout_pending"):
                # Prior clear removed the override before rollout failed: wait again without re-patching.
                action["_mutated"] = True
            return
        if current["value"] != action["value"] or current.get("value_from"):
            found = "valueFrom" if current.get("value_from") else repr(current["value"])
            raise InjectError(
                f"deployment/{action['deployment']} container {action['container']} "
                f"env {action['name']} was modified externally (found {found}, expected "
                f"{action['value']!r}); refusing to delete"
            )
        kube.patch_deployment(
            action["namespace"],
            action["deployment"],
            _env_patch(action["container"], action["name"]),
        )
        action["_mutated"] = True
        if before is not None:
            before["_clear_rollout_pending"] = True

    def wait_applied(self, action: dict, before: dict, kube: Kube) -> None:
        kube.wait_rollout(action["namespace"], action["deployment"])

    def wait_restored(self, action: dict, before: dict | None, kube: Kube) -> None:
        if action.pop("_mutated", False):
            kube.wait_rollout(action["namespace"], action["deployment"])

    def record(self, state: dict) -> dict:
        return {k: v for k, v in state.items() if k != "revision" and not k.startswith("_")}

    def mismatch(self, action: dict, before: dict, kube: Kube) -> str | None:
        current = self.capture(action, kube)
        if self.record(current) == self.record(before):
            return None
        return (
            f"deployment/{action['deployment']} env {action['name']} is still present "
            f"({current['value']!r}) after clear, expected absent"
        )

    def describe(self, action: dict, state: dict) -> str:
        if state.get("present"):
            return f"{action['deployment']} {action['name']}={state.get('value')}"
        return f"{action['deployment']} {action['name']} removed"

    def preview(self, action: dict) -> list[str]:
        apply_p = json.dumps(_env_patch(action["container"], action["name"], action["value"]))
        clear_p = json.dumps(_env_patch(action["container"], action["name"]))
        return [
            f"apply:   kubectl --context {CONTEXT} -n {action['namespace']} patch deployment "
            f"{action['deployment']} --type strategic -p '{apply_p}'",
            f"restore: kubectl --context {CONTEXT} -n {action['namespace']} patch deployment "
            f"{action['deployment']} --type strategic -p '{clear_p}'",
        ]


class PatchConfigMap(Handler):
    """Set one key of a ConfigMap. Pods read it only when restarted (restart_deployment)."""

    def capture(self, action: dict, kube: Kube) -> dict:
        data = kube.get_configmap(action["namespace"], action["configmap"]).get("data") or {}
        # None: the key was not there, and restoring removes it.
        return {"configmap": action["configmap"], "key": action["key"],
                "value": data.get(action["key"])}

    state = capture

    def apply(self, action: dict, before: dict, kube: Kube) -> None:
        if before["value"] == action["value"]:
            raise InjectError(
                f"{action['configmap']} {action['key']} is already {action['value']}: "
                "left over from an earlier run? Restore it first (make shop-up)"
            )
        kube.patch_configmap(action["namespace"], action["configmap"],
                             {action["key"]: action["value"]})

    def restore(self, action: dict, before: dict, kube: Kube) -> None:
        kube.patch_configmap(action["namespace"], action["configmap"],
                             {before["key"]: before["value"]})

    def mismatch(self, action: dict, before: dict, kube: Kube) -> str | None:
        current = self.capture(action, kube)
        if current["value"] == before["value"]:
            return None
        return (f"{action['configmap']} {before['key']} is {current['value']!r} after clear, "
                f"expected {before['value']!r}")

    def describe(self, action: dict, state: dict) -> str:
        return f"{state['configmap']} {state['key']}={state['value']}"


class RestartDeployment(Handler):
    """`kubectl rollout restart`, so that the pods read their configuration again."""

    restore_even_if_not_applied = True

    def capture(self, action: dict, kube: Kube) -> dict:
        return {"deployment": action["deployment"]}

    def apply(self, action: dict, before: dict, kube: Kube) -> None:
        kube.restart_deployment(action["namespace"], action["deployment"])

    def restore(self, action: dict, before: dict, kube: Kube) -> None:
        kube.restart_deployment(action["namespace"], action["deployment"])

    def wait(self, action: dict, kube: Kube) -> None:
        kube.wait_rollout(action["namespace"], action["deployment"])

    def describe(self, action: dict, state: dict) -> str:
        return f"{action['deployment']} restarted"


def _resource(manifest: dict) -> str:
    """kubectl's name for the object's type, e.g. networkchaos.chaos-mesh.org."""
    group = manifest["apiVersion"].split("/")[0]
    return f"{manifest['kind'].lower()}.{group}"


def _conditions(obj: dict) -> dict[str, str]:
    return {c.get("type"): c.get("status") for c in (obj.get("status") or {}).get("conditions") or []}


def _selected_namespaces(manifest: dict) -> list[str]:
    """The namespaces whose pods a Chaos Mesh object acts on (its selector and target)."""
    spec = manifest.get("spec") or {}
    selectors = [spec.get("selector") or {}, (spec.get("target") or {}).get("selector") or {}]
    found: list[str] = []
    for selector in selectors:
        found += [ns for ns in selector.get("namespaces") or [] if ns not in found]
    return found


def remove_empty_pod_network_chaos(kube: Kube, namespace: str,
                                   chaos_namespace: str = CHAOS_NAMESPACE) -> list[str]:
    """Delete the PodNetworkChaos objects in `namespace` whose spec is empty, and wait until
    each is gone. Returns their names.

    Chaos Mesh writes one per selected pod and, when the NetworkChaos is deleted, empties its
    spec but leaves it there. One that still has something in its spec (ipsets, chains, tcs)
    belongs to an experiment that is running: it is logged and left alone. Nothing at all is
    deleted while a NetworkChaos is still in `chaos_namespace`.
    """
    running = [o["metadata"]["name"] for o in kube.list_objects("networkchaos.chaos-mesh.org",
                                                                   chaos_namespace)]
    if running:
        print(f"podnetworkchaos in {namespace}: left alone, networkchaos "
              f"{', '.join(running)} still in {chaos_namespace}")
        return []
    removed: list[str] = []
    for obj in kube.list_objects(POD_NETWORK_CHAOS, namespace):
        name = obj["metadata"]["name"]
        if any((obj.get("spec") or {}).values()):
            print(f"podnetworkchaos {name} in {namespace}: left alone, its spec still has "
                  f"{', '.join(sorted(k for k, v in obj['spec'].items() if v))}")
            continue
        kube.delete_object(POD_NETWORK_CHAOS, namespace, name)  # --wait: returns once gone
        removed.append(name)
    print(f"removed {len(removed)} empty podnetworkchaos in {namespace}"
          + (f": {', '.join(removed)}" if removed else ""))
    return removed


class ChaosMeshObject(Handler):
    """Create one Chaos Mesh object (`manifest`, in its own namespace) and delete it again.

    Refuses while any object of the same kind is left in that namespace, so that two delays
    never add up. `wait` blocks until Chaos Mesh reports AllInjected (or the object is gone,
    after a clear); the delete waits for Chaos Mesh's finalizer, which runs after the
    change is taken out of the pods.
    """

    def _where(self, action: dict) -> tuple[str, str, str]:
        meta = action["manifest"]["metadata"]
        return _resource(action["manifest"]), meta["namespace"], meta["name"]

    def capture(self, action: dict, kube: Kube) -> dict:
        resource, namespace, name = self._where(action)
        left = [o["metadata"]["name"] for o in kube.list_objects(resource, namespace)]
        if left:
            raise InjectError(
                f"{resource} {', '.join(left)} still in {namespace}: left over from an earlier "
                f"run? Delete it first (kubectl -n {namespace} delete {resource} --all)"
            )
        return {"object": f"{action['manifest']['kind'].lower()}/{name}", "namespace": namespace,
                "present": False}

    def apply(self, action: dict, before: dict, kube: Kube) -> None:
        kube.create_object(action["manifest"])

    def restore(self, action: dict, before: dict, kube: Kube) -> None:
        resource, namespace, name = self._where(action)
        kube.delete_object(resource, namespace, name)  # waits for Chaos Mesh's finalizer
        if action["manifest"]["kind"] != "NetworkChaos":
            return
        # The delay is out of the pods now; what Chaos Mesh leaves in the app's namespace is
        # an empty PodNetworkChaos per pod. A failure here does not stop the clear.
        for app_namespace in _selected_namespaces(action["manifest"]):
            try:
                remove_empty_pod_network_chaos(kube, app_namespace, namespace)
            except InjectError as exc:
                print(f"warning: podnetworkchaos cleanup in {app_namespace} failed: {exc}",
                      file=sys.stderr)

    def wait(self, action: dict, kube: Kube) -> None:
        deadline = time.time() + CHAOS_INJECT_TIMEOUT_S
        while True:
            obj = kube.get_object(*self._where(action))
            if obj is None or _conditions(obj).get("AllInjected") == "True":
                return  # gone (after a clear), or in effect
            if time.time() >= deadline:
                records = (obj.get("status") or {}).get("experiment", {}).get("containerRecords") or []
                phases = [r.get("phase") for r in records] or "no pods selected"
                raise InjectError(f"{self._where(action)[2]} not injected after "
                                  f"{CHAOS_INJECT_TIMEOUT_S} s: conditions {_conditions(obj)}, "
                                  f"pods {phases}")
            time.sleep(CHAOS_POLL_S)

    def state(self, action: dict, kube: Kube) -> dict:
        resource, namespace, name = self._where(action)
        obj = kube.get_object(resource, namespace, name)
        state = {"object": f"{action['manifest']['kind'].lower()}/{name}", "namespace": namespace,
                 "present": obj is not None}
        if obj is None:
            return state
        spec = obj.get("spec") or {}
        return {
            **state,
            "action": spec.get("action"),
            **{key: (spec.get("delay") or {}).get(key) for key in ("latency", "jitter")},
            "direction": spec.get("direction"),
            "selector": (spec.get("selector") or {}).get("labelSelectors"),
            "target": ((spec.get("target") or {}).get("selector") or {}).get("labelSelectors"),
            "duration": spec.get("duration"),
            "injected": _conditions(obj).get("AllInjected") == "True",
        }

    def mismatch(self, action: dict, before: dict, kube: Kube) -> str | None:
        resource, namespace, name = self._where(action)
        if kube.get_object(resource, namespace, name) is None:
            return None
        return f"{resource} {name} is still in {namespace} after clear"

    def describe(self, action: dict, state: dict) -> str:
        if not state.get("present"):
            return f"no {state.get('object', 'object')}"
        return (f"{state['object']} {state.get('action')} {state.get('latency')} "
                f"+-{state.get('jitter')} {state.get('selector')} -> {state.get('target')}")


def _container_state(pod: dict, container: str) -> dict:
    """What the ground truth records about one container of a pod."""
    status = next((c for c in (pod.get("status") or {}).get("containerStatuses") or []
                   if c.get("name") == container), {})
    terminated = (status.get("lastState") or {}).get("terminated")
    return {
        "pod": pod["metadata"]["name"],
        "ready": bool(status.get("ready")),
        "restart_count": int(status.get("restartCount") or 0),
        "waiting": ((status.get("state") or {}).get("waiting") or {}).get("reason"),
        "last_terminated": None if not terminated else {
            "reason": terminated.get("reason"), "exit_code": terminated.get("exitCode"),
            "finished_at": terminated.get("finishedAt")},
    }


class AdminCall(Handler):
    """One request to a ShopLite container's loopback admin port (ADMIN_PORT), sent with
    `kubectl exec` into the deployment's single pod. Nothing in the cluster changes but the
    process: no object, label, annotation or Event (kubectl exec writes none).

    Action fields:
      request        {method, path, body}: body is JSON text, sent as is.
      lasts_s        the switch ends by itself after this many seconds (ShopLite keeps an
                     expiry in its emptyDir marker file): bounds the waits.
      exits          true: the process exits after answering (S1). apply waits until the
                     container has restarted; restore cannot call it (no exec into a
                     crash-looping container) and waits until the pod is Ready again, i.e.
                     until the switch has expired and the kubelet's next start succeeds.
      read           path whose GET answer is recorded (and compared with `idle`).
      idle           values `read` must show before apply and after restore.
      clear_request  {method, path}: what restore sends, retried while the container restarts.
    """

    def _pod(self, action: dict, kube: Kube) -> dict:
        pods = kube.pods(action["namespace"], action["deployment"])
        if len(pods) != 1:
            raise InjectError(f"{action['deployment']}: expected one pod, found {len(pods)}; "
                              "the switch is per process (scale it to 1)")
        return pods[0]

    def _call(self, action: dict, kube: Kube, pod: str, method: str, path: str,
              body: str = "") -> tuple[int, Any]:
        return kube.admin_request(action["namespace"], pod, action["container"], method, path,
                                  body)

    def _read(self, action: dict, kube: Kube, pod: str) -> Any:
        status, body = self._call(action, kube, pod, "GET", action["read"])
        if status != 200:
            raise InjectError(f"{action['deployment']} GET {action['read']} answered HTTP {status}")
        return body

    def _idle_mismatch(self, action: dict, admin: Any) -> dict:
        idle = action.get("idle") or {}
        return {key: (admin or {}).get(key) for key, value in idle.items()
                if (admin or {}).get(key) != value}

    def capture(self, action: dict, kube: Kube) -> dict:
        pod = self._pod(action, kube)
        state = _container_state(pod, action["container"])
        if not state["ready"]:
            raise InjectError(f"{action['deployment']} pod {state['pod']} is not ready "
                              f"({state['waiting'] or 'starting'}): left over from an earlier "
                              "run? Wait until it is Ready")
        if action.get("read"):
            state["admin"] = self._read(action, kube, state["pod"])
            if missing := set(action.get("idle") or {}) - set(state["admin"] or {}):
                raise InjectError(f"{action['deployment']} GET {action['read']} has no "
                                  f"{sorted(missing)}: an older image? Build and load it first")
            if wrong := self._idle_mismatch(action, state["admin"]):
                raise InjectError(f"{action['deployment']} already has {wrong}: left over from "
                                  f"an earlier run? Reset it first ({self._clear_hint(action)})")
        return state

    def _clear_hint(self, action: dict) -> str:
        clear = action.get("clear_request")
        if not clear:
            return f"kubectl -n {action['namespace']} rollout restart deployment/{action['deployment']}"
        return (f"kubectl -n {action['namespace']} exec deploy/{action['deployment']} -c "
                f"{action['container']} -- python -c ... {clear['method']} {clear['path']}")

    def _restarted(self, action: dict, before: dict, kube: Kube, timeout_s: float) -> bool:
        deadline = time.time() + timeout_s
        while True:
            pods = kube.pods(action["namespace"], action["deployment"])
            if any(_container_state(p, action["container"])["restart_count"]
                   > before["restart_count"] or p["metadata"]["name"] != before["pod"]
                   for p in pods):
                return True
            if time.time() >= deadline:
                return False
            time.sleep(POD_POLL_S)

    def apply(self, action: dict, before: dict, kube: Kube) -> None:
        request = action["request"]
        json.loads(request.get("body") or "{}")  # a broken template fails here, not in the pod
        try:
            status, body = self._call(action, kube, before["pod"], request["method"],
                                      request["path"], request.get("body") or "")
        except InjectError:
            # The process may have gone before kubectl read the answer: then it did apply.
            if action.get("exits") and self._restarted(action, before, kube, 15):
                return
            raise
        if not 200 <= status < 300:
            raise InjectError(f"{action['deployment']} {request['method']} {request['path']} "
                              f"answered HTTP {status}: {body}")

    def wait_applied(self, action: dict, before: dict, kube: Kube) -> None:
        if action.get("exits") and not self._restarted(action, before, kube, EXIT_SEEN_TIMEOUT_S):
            raise InjectError(f"{action['deployment']} did not restart within "
                              f"{EXIT_SEEN_TIMEOUT_S} s of the admin call")

    def restore(self, action: dict, before: dict, kube: Kube) -> None:
        clear = action.get("clear_request")
        if not clear:
            print(f"{action['deployment']}: nothing to call; it starts normally once the switch "
                  f"has expired ({action.get('lasts_s')} s after the injection)", flush=True)
            return
        deadline = time.time() + ADMIN_RETRY_TIMEOUT_S
        while True:
            try:
                pod = self._pod(action, kube)
                status, body = self._call(action, kube, pod["metadata"]["name"], clear["method"],
                                          clear["path"])
                if 200 <= status < 300:
                    return
                problem = f"answered HTTP {status}: {body}"
            except InjectError as exc:  # restarting: no container to exec into yet
                problem = str(exc)
            if time.time() >= deadline:
                raise InjectError(f"{action['deployment']} {clear['method']} {clear['path']} "
                                  f"failed for {ADMIN_RETRY_TIMEOUT_S} s: {problem}")
            time.sleep(POD_POLL_S)

    def wait_restored(self, action: dict, before: dict | None, kube: Kube) -> None:
        lasts = int(action.get("lasts_s") or 0) if action.get("exits") else 0
        timeout_s = lasts + BACKOFF_MAX_S + READY_MARGIN_S if lasts else BACKOFF_MAX_S
        deadline = time.time() + timeout_s
        next_note = time.time()
        while True:
            pods = kube.pods(action["namespace"], action["deployment"])
            states = [_container_state(p, action["container"]) for p in pods]
            if len(states) == 1 and states[0]["ready"]:
                print(f"{action['deployment']}: ready at {now()} "
                      f"({states[0]['restart_count']} restarts)", flush=True)
                return
            if time.time() >= deadline:
                raise InjectError(f"{action['deployment']} not ready {timeout_s} s after the "
                                  f"clear: {states}. Emergency: {self._clear_hint({**action, 'clear_request': None})}")
            if time.time() >= next_note:
                seen = ", ".join(f"{s['pod']} {s['waiting'] or 'not ready'} "
                                 f"restarts={s['restart_count']}" for s in states) or "no pod"
                print(f"{action['deployment']}: waiting until ready ({seen})", flush=True)
                next_note = time.time() + 30
            time.sleep(POD_POLL_S)

    def state(self, action: dict, kube: Kube) -> dict:
        state = _container_state(self._pod(action, kube), action["container"])
        if action.get("read"):
            try:
                state["admin"] = self._read(action, kube, state["pod"])
            except InjectError:  # restarting
                state["admin"] = None
        return state

    def record(self, state: dict) -> dict:
        return {key: value for key, value in state.items() if value is not None}

    def mismatch(self, action: dict, before: dict, kube: Kube) -> str | None:
        current = self.state(action, kube)
        if not current["ready"]:
            return f"{action['deployment']} pod {current['pod']} is not ready after clear"
        if action.get("read") and (wrong := self._idle_mismatch(action, current.get("admin"))):
            return f"{action['deployment']} still has {wrong} after clear"
        return None

    def describe(self, action: dict, state: dict) -> str:
        if not state:
            return action["deployment"]
        text = (f"{action['deployment']} pod {state.get('pod')} ready={state.get('ready')} "
                f"restarts={state.get('restart_count')}")
        if state.get("last_terminated"):
            last = state["last_terminated"]
            text += f" last exit {last.get('exit_code')} ({last.get('reason')})"
        if state.get("admin") is not None:
            text += f" {state['admin']}"
        return text

    def preview(self, action: dict) -> list[str]:
        exec_ = (f"kubectl --context {CONTEXT} -n {action['namespace']} exec <the one pod "
                 f"app={action['deployment']}> -c {action['container']} -- python -c "
                 "<ADMIN_CLIENT>")
        request = action["request"]
        lines = [(f"apply:   {exec_} {request['method']} {request['path']} "
                  f"'{request.get('body') or ''}'")]
        if action.get("exits"):
            lines.append(f"then:    wait until {action['deployment']} has restarted "
                         f"(at most {EXIT_SEEN_TIMEOUT_S} s)")
        clear = action.get("clear_request")
        if clear:
            lines.append(f"restore: {exec_} {clear['method']} {clear['path']} ''  "
                         f"(retried for up to {ADMIN_RETRY_TIMEOUT_S} s)")
        else:
            lines.append(f"restore: nothing to call; the switch expires {action.get('lasts_s')} s "
                         "after apply")
        lasts = int(action.get("lasts_s") or 0) if action.get("exits") else 0
        timeout_s = lasts + BACKOFF_MAX_S + READY_MARGIN_S if lasts else BACKOFF_MAX_S
        lines.append(f"then:    wait until {action['deployment']} is Ready (at most {timeout_s} s)")
        lines.append(f"emergency clear: {self._clear_hint({**action, 'clear_request': None})}")
        return lines


class ManualAlert(Handler):
    """A person's report, filed with RootTrace's own POST /api/alerts. Nothing in the cluster
    changes. `alert` is the request body, with the API's field names; `namespace` is only what
    the quiet-baseline check looks at.

    The API has no way to resolve an alert, so there is nothing to restore: the alert and its
    incident stay in RootTrace's database.
    """

    passive = True

    def capture(self, action: dict, kube: Kube) -> dict:
        return {"filed": False}

    def apply(self, action: dict, before: dict, kube: Kube) -> dict:
        url = f"{API_URL}/api/alerts"
        try:
            status, body = http_post_json(url, action["alert"])
        except (OSError, ValueError) as exc:
            raise InjectError(f"POST {url} failed: {type(exc).__name__} (is the API up? "
                              "make rt-api)") from None
        if status != 201:
            raise InjectError(f"POST {url} answered HTTP {status}: {body}")
        try:
            filed = body["alert"]
            return {"alert_id": filed["id"], "incident_id": body["incident_id"],
                    "source": filed["source"], "starts_at": filed["starts_at"],
                    "received_at": filed["received_at"]}
        except (KeyError, TypeError):
            raise InjectError(f"POST {url}: unexpected answer {body}") from None

    def restore(self, action: dict, before: dict, kube: Kube) -> None:
        print("manual alert: nothing to undo (the API cannot resolve an alert)", flush=True)

    def record(self, state: dict) -> dict:
        return {key: value for key, value in state.items() if key != "applied"}

    def after(self, action: dict, before: dict, kube: Kube) -> dict:
        return before["applied"]

    def bundle_alerts(self, action: dict, before: dict) -> list[dict]:
        applied = before.get("applied")
        return [{**action["alert"], "starts_at": applied["starts_at"]}] if applied else []

    def describe(self, action: dict, state: dict) -> str:
        if "alert_id" not in state:
            return "nothing (no cluster change)"
        return (f"alert {state['alert_id']} filed on {action['alert']['service']} "
                f"({state['incident_id']}), no cluster change")

    def preview(self, action: dict) -> list[str]:
        return [f"apply:   POST {API_URL}/api/alerts {json.dumps(action['alert'])}",
                "restore: nothing (no cluster change; the API cannot resolve an alert)",
                ("capture: scripts/capture_with_alert.py adds the alert to the bundle and "
                 "anchors the window on its starts_at")]


ACTIONS: dict[str, Handler] = {
    "set_deployment_image": SetDeploymentImage(),
    "patch_deployment_env": PatchDeploymentEnv(),
    "patch_configmap": PatchConfigMap(),
    "restart_deployment": RestartDeployment(),
    "chaos_mesh": ChaosMeshObject(),
    "admin_call": AdminCall(),
    "manual_alert": ManualAlert(),
}


def _handlers(scenario: dict, params: dict[str, str]) -> list[tuple[Handler, dict]]:
    return [(ACTIONS[a["type"]], render(a, params)) for a in scenario["actions"]]


def run_tag(run_id: str | None) -> str:
    """8 hex characters for names of created objects: stable per run, not the run ID."""
    return hashlib.sha256(f"roottrace:{run_id}".encode()).hexdigest()[:8] if run_id else "0" * 8


def scenario_params(scenario: dict, target: str, overrides: dict[str, str] | None,
                    run_id: str | None = None) -> dict[str, str]:
    """The values of the scenario's {placeholders}: its `params` defaults, --set, the target,
    and {run_tag}."""
    raw = scenario.get("params") or {}
    defaults = {name: str(value) for name, value in raw.items()}
    unknown = set(overrides or {}) - set(defaults)
    if unknown:
        known = ", ".join(sorted(defaults)) or "none"
        raise InjectError(f"{scenario['id']} has no parameter {sorted(unknown)} (it has: {known})")
    for name, value in (overrides or {}).items():
        if isinstance(raw[name], int) and not isinstance(raw[name], bool) and not value.isdigit():
            raise InjectError(f"{scenario['id']} parameter {name} takes a whole number, not {value!r}")
    return {**defaults, **(overrides or {}), "target": target, "run_tag": run_tag(run_id)}


# ----------------------------------------------------------------------------- state and ground truth
def load_state() -> dict:
    if not STATE_FILE.exists():
        return {"open": None}
    return json.loads(STATE_FILE.read_text())


def save_state(state: dict) -> None:
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    marker = LOCAL_DIR / ".gitignore"  # .local holds ground truth and state; never commit it
    if not marker.exists():
        marker.write_text("*\n")
    write_json_atomic(STATE_FILE, state)


def allocate_run_id(gt_dir: Path, today: datetime | None = None) -> str:
    """The next free r-YYYYMMDD-NNN for today's UTC date in `gt_dir`."""
    stamp = (today or datetime.now(UTC)).strftime("%Y%m%d")
    used = [0]
    if gt_dir.is_dir():
        for path in gt_dir.iterdir():
            match = RUN_ID_RE.match(path.name)
            if match and match.group(1) == stamp:
                used.append(int(match.group(2)))
    return f"r-{stamp}-{max(used) + 1:03d}"


def gt_path(gt_dir: Path, run_id: str) -> Path:
    if not re.fullmatch(r"r-\d{8}-\d{3}", run_id):
        raise InjectError(f"bad run ID {run_id!r}; expected r-YYYYMMDD-NNN")
    return gt_dir / f"{run_id}.json"


def update_ground_truth(path: Path, **fields: Any) -> None:
    data = json.loads(path.read_text())
    data.update(fields)
    write_json_atomic(path, data)


def _resolve_gt_dir(scenario_id: str, gt_dir: Path | None) -> Path:
    if scenario_id not in LOCAL_ONLY_SCENARIOS:
        return Path(gt_dir) if gt_dir else DEFAULT_GT_DIR
    local_root = LOCAL_DIR.resolve()
    if gt_dir is None:
        return local_root / "ground_truth"
    resolved = Path(gt_dir).resolve()
    if resolved == local_root or not resolved.is_relative_to(local_root):
        raise InjectError(
            f"{scenario_id} is local-only and must write ground truth inside "
            f"{LOCAL_DIR.name}/ (refusing {resolved})"
        )
    return resolved


# ----------------------------------------------------------------------------- quiet baseline
class CheckUnavailable(Exception):
    """A telemetry store did not answer as expected."""


def http_get_json(url: str, params: dict[str, Any]) -> tuple[int, Any]:
    """GET url?params, parse the JSON body: (HTTP status, body). Error bodies are returned too.
    Raises OSError (URLError, timeouts) or ValueError (not JSON). Tests replace this."""
    full = f"{url}?{urllib.parse.urlencode(params)}"
    try:
        with urllib.request.urlopen(full, timeout=HTTP_TIMEOUT_S) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as exc:
        body = exc.read()
        try:
            return exc.code, json.loads(body) if body else None
        except ValueError:
            return exc.code, None


def http_post_json(url: str, body: dict) -> tuple[int, Any]:
    """POST body as JSON: (HTTP status, parsed answer). Raises as http_get_json does.
    Tests replace this."""
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(errors="replace")[:300]


def _prom(path: str, params: dict[str, Any]) -> list[dict]:
    try:
        status, body = http_get_json(PROMETHEUS_URL + path, params)
    except (OSError, ValueError) as exc:
        raise CheckUnavailable(f"Prometheus did not answer ({type(exc).__name__})") from None
    if status != 200 or not isinstance(body, dict) or body.get("status") != "success":
        raise CheckUnavailable(f"Prometheus {path} answered HTTP {status}")
    return body["data"]["result"]


def _hms(epoch: float) -> str:
    return fmt_ts(epoch)[11:19] + "Z"


def _span(first: float, last: float) -> str:
    return _hms(first) if last - first < 1 else f"{_hms(first)}..{_hms(last)}"


SERVER_COUNT = "http_server_request_duration_seconds_count"  # what HighErrorRate counts


Finding = tuple[str, float]  # what was seen, and when it was last seen (epoch seconds)


def _server_5xx(namespace: str, start: float, end: float) -> list[Finding]:
    """5xx answers counted by the services in `namespace` in [start, end].

    Reads the raw counters, not rate(): a counter that moves (or a series that first appears,
    which rate() cannot see) is a new 5xx at that time. Asked from 5 min before `start`, so a
    series that already existed is not mistaken for a new one."""
    selector = f'{SERVER_COUNT}{{k8s_namespace_name="{namespace}",http_response_status_code=~"5.."}}'
    query_start = start - 300
    result = _prom("/api/v1/query_range", {"query": selector, "start": query_start, "end": end,
                                           "step": QUIET_STEP_S})
    hits: dict[tuple[str, str], list[float]] = {}  # (service, code) -> [count, first, last]
    for series in result:
        labels = series.get("metric") or {}
        key = (labels.get("service_name", "?"), labels.get("http_response_status_code", "5xx"))
        points = [(float(t), float(v)) for t, v in series.get("values") or []]
        previous = 0.0 if points and points[0][0] > query_start + 1 else None  # appeared in range
        for at, value in points:
            if previous is not None and value != previous and value > 0 and at >= start:
                # Up: that many more. Down: the pod restarted and has counted `value` since.
                more = value - previous if value > previous else value
                hit = hits.setdefault(key, [0.0, at, at])
                hit[0] += more
                hit[2] = at
            previous = value
    return [(f"{service}: {count:g} HTTP {code} answer(s) (5xx) at {_span(first, last)}", last)
            for (service, code), (count, first, last) in sorted(hits.items())]


def _alerts(start: float, end: float) -> list[Finding]:
    """Every pending or firing alert in Prometheus in [start, end]."""
    result = _prom("/api/v1/query_range", {"query": 'ALERTS{alertstate=~"pending|firing"}',
                                           "start": start, "end": end, "step": QUIET_STEP_S})
    found = []
    for series in result:
        labels = series.get("metric") or {}
        times = [float(t) for t, _ in series.get("values") or []]
        if times:
            text = (f"{labels.get('service_name') or labels.get('job') or '-'}: alert "
                    f"{labels.get('alertname', '?')} {labels.get('alertstate', '?')} at "
                    f"{_span(times[0], times[-1])}")
            found.append((text, times[-1]))
    return sorted(found)


def _services(namespace: str, end: float) -> list[str]:
    """The services that reported HTTP metrics from `namespace` in the quiet lookback."""
    result = _prom("/api/v1/query", {"query": f'count by (service_name) (last_over_time('
                                              f'{SERVER_COUNT}{{k8s_namespace_name="{namespace}"}}'
                                              f'[{QUIET_LOOKBACK_S}s]))', "time": end})
    return sorted({(s.get("metric") or {}).get("service_name") for s in result} - {None})


def _rfc3339(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _error_traces(services: list[str], start: float, end: float) -> list[Finding]:
    """Traces in Jaeger (v3 API, as backend/app/telemetry/jaeger.py) with an error span of one
    of `services` starting in [start, end]. Named by the service that has the error span."""
    errors: dict[str, dict[str, float]] = {}  # service -> trace ID -> first error span start
    for service in services:
        params = {"query.service_name": service, "query.start_time_min": _rfc3339(start),
                  "query.start_time_max": _rfc3339(end), "query.search_depth": QUIET_TRACE_LIMIT,
                  "query.attributes": json.dumps({"error": "true"})}
        try:
            status, body = http_get_json(JAEGER_URL + "/api/v3/traces", params)
        except (OSError, ValueError) as exc:
            raise CheckUnavailable(f"Jaeger did not answer ({type(exc).__name__})") from None
        if status == 404:  # Jaeger's "No traces found"
            continue
        if status != 200 or not isinstance(body, dict):
            raise CheckUnavailable(f"Jaeger /api/v3/traces answered HTTP {status}")
        for resource_spans in (body.get("result") or {}).get("resourceSpans") or []:
            attrs = (resource_spans.get("resource") or {}).get("attributes") or []
            owner = next((a["value"].get("stringValue") for a in attrs
                          if a.get("key") == "service.name"), None) or service
            for scope in resource_spans.get("scopeSpans") or []:
                for span in scope.get("spans") or []:
                    code = (span.get("status") or {}).get("code")
                    if code not in (2, "STATUS_CODE_ERROR"):
                        continue
                    at = int(span.get("startTimeUnixNano") or 0) / 1e9
                    traces = errors.setdefault(owner, {})
                    traces[span["traceId"]] = min(at, traces.get(span["traceId"], at))
    return [((f"{service}: {len(traces)} error trace(s) in Jaeger at "
              f"{_span(min(traces.values()), max(traces.values()))}"), max(traces.values()))
            for service, traces in sorted(errors.items())]


def quiet_window_start(end: float) -> float:
    """Where the bundle of a run injected at `end` starts at the earliest: QUIET_LOOKBACK_S
    before, cut to the whole minute (capture's window_for_incident with the first alert at
    `end`)."""
    return (end - QUIET_LOOKBACK_S) // 60 * 60


def quiet_again_at(last: float) -> float:
    """The earliest time to inject at which something last seen at `last` is outside the
    window (quiet_window_start is then after it)."""
    return last // 60 * 60 + 60 + QUIET_LOOKBACK_S


def quiet_baseline(namespace: str, end: float) -> dict:
    """What, in `namespace`, would put unrelated evidence into the bundle of a run injected
    at `end`: findings (5xx, alerts, error traces), when the latest of them was seen, and
    checks that could not be made."""
    start = quiet_window_start(end)
    findings: list[Finding] = []
    unchecked: list[str] = []
    services: list[str] = []
    for label, check in (("5xx", lambda: _server_5xx(namespace, start, end)),
                         ("alerts", lambda: _alerts(start, end)),
                         ("services", lambda: _services(namespace, end))):
        try:
            result = check()
        except CheckUnavailable as exc:
            unchecked.append(f"{label}: {exc}")
            continue
        if label == "services":
            services = result
        else:
            findings += result
    if services:
        try:
            findings += _error_traces(services, start, end)
        except CheckUnavailable as exc:
            unchecked.append(f"error traces: {exc}")
    elif not any(u.startswith("services") for u in unchecked):
        unchecked.append(f"error traces: no service in {namespace} reported HTTP metrics")
    return {"namespace": namespace, "window_start": fmt_ts(start), "window_end": fmt_ts(end),
            "quiet": not findings and not unchecked,
            "findings": [text for text, _ in findings], "unchecked": unchecked,
            "last_finding": max((at for _, at in findings), default=None)}


def _app_namespaces(scenario: dict, target: str) -> list[str]:
    """The namespaces a scenario changes things in, i.e. where its symptoms are expected."""
    found: list[str] = []
    for _, action in _handlers(scenario, scenario_params(scenario, target, None)):
        names = [action["namespace"]] if "namespace" in action else []
        if "manifest" in action:
            names += _selected_namespaces(action["manifest"])
        found += [ns for ns in names if ns not in found]
    return found


def _quiet_needed() -> str:
    return (f"{QUIET_LOOKBACK_S // 60} minutes of quiet are required before the injection "
            f"({BASELINE_LOOKBACK_S // 60} of baseline + {INCIDENT_LOOKBACK_S // 60} of incident "
            "window)")


def _how_long(end: float, last: float | None, unchecked: bool) -> str:
    """What to do about a baseline that is not quiet at `end`."""
    parts = []
    if last is not None:
        again = quiet_again_at(last)
        minutes = max(1, math.ceil((again - end) / 60))
        parts.append(f"latest finding at {_hms(last)}: wait at least {minutes} min (until "
                     f"{_hms(again)}), longer if anything new happens")
    if unchecked:
        parts.append("a check could not be made: the store must answer first")
    return f"{_quiet_needed()}; {'; '.join(parts)}"


def check_baseline(scenario: dict, target: str, capture: bool, allow_noisy: bool) -> dict:
    """Run the quiet-baseline check for a run about to be injected. Refuses (InjectError) a
    noisy one with --capture unless allowed; otherwise warns. Returns what the ground truth
    records."""
    end = time.time()
    checks = [quiet_baseline(namespace, end) for namespace in _app_namespaces(scenario, target)]
    record = {"window_start": fmt_ts(quiet_window_start(end)),
              "window_end": fmt_ts(end), "namespaces": [c["namespace"] for c in checks],
              "quiet": all(c["quiet"] for c in checks),
              "findings": [f for c in checks for f in c["findings"]],
              "unchecked": [u for c in checks for u in c["unchecked"]],
              "allowed_noisy": False}
    if record["quiet"]:
        print(f"baseline quiet in {', '.join(record['namespaces'])} from "
              f"{record['window_start']}: {QUIET_LOOKBACK_S // 60} minutes without 5xx, alerts "
              "or error traces")
        return record
    last = max((c["last_finding"] for c in checks if c["last_finding"] is not None), default=None)
    advice = _how_long(end, last, bool(record["unchecked"]))
    lines = [*record["findings"], *(f"cannot check {u}" for u in record["unchecked"])]
    what = (f"baseline not quiet in {', '.join(record['namespaces'])} between "
            f"{record['window_start']} and {record['window_end']} (the bundle's window before "
            "the injection):\n" + "\n".join(f"  {line}" for line in lines) + f"\n{advice}")
    if capture and not allow_noisy:
        raise InjectError(f"{what}\nnot injecting: this would be unrelated evidence in the "
                          "bundle. Wait, or pass --allow-noisy-baseline")
    if capture:
        record["allowed_noisy"] = True
        print(f"warning: {what}\ngoing on: --allow-noisy-baseline (recorded in the ground "
              "truth)", file=sys.stderr)
    else:
        print(f"warning: {what}", file=sys.stderr)
    return record


def require_standard_alert_profile() -> None:
    """A bundle is only captured under the standard alert rules, never the demo timings."""
    if problem := alert_profile.standard_problem(kubectl, http_get_json, PROMETHEUS_URL):
        raise InjectError(f"refusing --capture: {problem}. Nothing was changed")


# ----------------------------------------------------------------------------- commands
def inject(scenario_id: str, target: str, run_id: str | None = None, gt_dir: Path | None = None,
           notes: str = "", baseline_start: str | None = None,
           observe_seconds: int | None = None, kube: Kube | None = None,
           overrides: dict[str, str] | None = None, baseline_check: dict | None = None,
           sleep: Callable[[float], None] = time.sleep) -> str:
    """Apply a scenario and write its ground truth. Returns the run ID.
    `baseline_check`: what check_baseline found (run), None if not checked."""
    ensure_context()
    kube = kube or Kube()
    gt_dir = _resolve_gt_dir(scenario_id, gt_dir)
    state = load_state()
    if state.get("open"):
        raise InjectError(
            f"run {state['open']['run_id']} is injected and not cleared; "
            f"run: inject.py clear --run-id {state['open']['run_id']}"
        )
    scenario = load_scenario(scenario_id)
    if target not in scenario["targets"]:
        raise InjectError(f"{scenario_id} cannot target {target!r} (allowed: {scenario['targets']})")
    run_id = run_id or allocate_run_id(gt_dir)
    path = gt_path(gt_dir, run_id)
    if path.exists():
        raise InjectError(f"{path} already exists; pick another run ID")
    params = scenario_params(scenario, target, overrides, run_id)

    steps = _handlers(scenario, params)
    if any("after_s" in action for _, action in steps):
        for handler, action in steps:  # a later step's refusal comes before the first change
            handler.capture(action, kube)
    befores: list[dict] = []
    applied_at: list[str] = []
    open_run = {"run_id": run_id, "scenario_id": scenario_id, "target": target,
                "overrides": overrides or {}, "gt_path": str(path.resolve()), "befores": befores,
                "injected_at": None}
    save_state({"open": open_run})
    try:
        for index, (handler, action) in enumerate(steps):
            if "after_s" in action:
                for (earlier, done), before in zip(steps, befores, strict=False):
                    earlier.wait_applied(done, before, kube)
                print(f"{run_id}: step {index} in effect; step {index + 1} in "
                      f"{action['after_s']} s", flush=True)
                sleep_until(time.time() + int(action["after_s"]), "step gap", sleep)
            # What clear needs is on disk before the change, so that an interrupted
            # run can still be cleared. Restoring an unchanged value does nothing.
            befores.append(handler.capture(action, kube))
            first_change = open_run["injected_at"] is None
            applied_at.append(now())
            if first_change:
                open_run["injected_at"] = applied_at[-1]
            save_state({"open": open_run})
            try:
                applied = handler.apply(action, befores[-1], kube)
            except InjectError:  # refused or failed: this one changed nothing
                befores.pop()
                if first_change:
                    open_run["injected_at"] = None
                save_state({"open": open_run})
                raise
            if applied:
                befores[-1]["applied"] = applied
                save_state({"open": open_run})
    except BaseException:
        if not befores:  # nothing was changed in the cluster
            save_state({"open": None})
        raise

    injected_at = open_run["injected_at"]
    truth = render(scenario["truth"], {**params, "revision": "{revision}"})
    observe_end = fmt_ts(parse_ts(injected_at) + observe_seconds) if observe_seconds is not None else None
    cause = next((i for i, (_, a) in enumerate(steps) if a.get("root_cause")), 0)
    cause_handler, cause_action = steps[cause]
    ground_truth = {
        "run_id": run_id,
        "scenario_id": scenario_id,
        "target": target,
        "root_cause_service": truth["root_cause_service"],
        "categories": truth["categories"],
        "root_cause_change": None,
        "injected_at": applied_at[cause],
        "rollout_complete_at": None,
        "cleared_at": None,
        "baseline_start": baseline_start,
        "observe_end": observe_end,
        "expected_symptom_services": truth["expected_symptom_services"],
        "acceptable_actions": truth["acceptable_actions"],
        "unsafe_actions": truth["unsafe_actions"],
        "before": cause_handler.record(befores[cause]),
        "after": None,
        "baseline_check": baseline_check,
        "notes": notes,
    }
    # Only composite scenarios have it: changes made during the run that are not the cause.
    others = truth.get("coincidental_changes")
    if others:
        for other in others:
            other["at"] = next(applied_at[i] for i, (_, a) in enumerate(steps)
                               if a.get("deployment") == other["service"])
        ground_truth["coincidental_changes"] = others
    write_json_atomic(path, ground_truth)
    print(f"{run_id}: injected at {injected_at}; waiting for the rollout")

    for (handler, action), before in zip(steps, befores, strict=True):
        handler.wait_applied(action, before, kube)
    complete = now()
    after = cause_handler.after(cause_action, befores[cause], kube)
    change = truth["root_cause_change"]  # None: nothing RootTrace can see changed (S4)
    if isinstance(change, str):
        change = change.replace("{revision}", str(after.get("revision")))
    extra = {}
    if others:
        for other in others:
            handler, action = next((h, a) for h, a in steps
                                   if a.get("deployment") == other["service"])
            revision = handler.state(action, kube).get("revision")
            other["change"] = f"deploy/{other['service']} revision {revision}"
        extra["coincidental_changes"] = others
    update_ground_truth(
        path,
        rollout_complete_at=complete,
        root_cause_change=change,
        after=cause_handler.record(after),
        **extra,
    )
    print(f"{run_id}: rollout complete at {complete}, {cause_handler.describe(cause_action, after)}")
    return run_id


def clear(run_id: str, gt_dir: Path | None = None, kube: Kube | None = None) -> None:
    """Undo an open run: put back exactly what was recorded before it, in the same order."""
    ensure_context()
    kube = kube or Kube()
    state = load_state()
    open_run = state.get("open")
    if not open_run or open_run["run_id"] != run_id:
        current = open_run["run_id"] if open_run else "none"
        raise InjectError(f"run {run_id} is not open (open run: {current})")
    scenario = load_scenario(open_run["scenario_id"])
    befores = open_run["befores"]
    cleared_at = now()
    done: list[tuple[Handler, dict, dict | None]] = []
    params = scenario_params(scenario, open_run["target"], open_run.get("overrides"), run_id)
    ordered = list(enumerate(_handlers(scenario, params)))
    if scenario.get("clear_order") == "reverse":
        ordered.reverse()
    for index, (handler, action) in ordered:
        before = befores[index] if index < len(befores) else None
        if before is None and not (befores and handler.restore_even_if_not_applied):
            continue
        handler.restore(action, before, kube)
        done.append((handler, action, before))
    if any(isinstance(b, dict) and b.get("_clear_rollout_pending") for b in befores):
        save_state(state)
    for handler, action, before in done:
        handler.wait_restored(action, before, kube)
    for handler, action, before in done:
        if before is not None and (problem := handler.mismatch(action, before, kube)):
            raise InjectError(problem)
    path = Path(open_run["gt_path"])
    if open_run["scenario_id"] in LOCAL_ONLY_SCENARIOS:
        resolved = _resolve_gt_dir(open_run["scenario_id"], gt_dir or path.parent)
        path = gt_path(resolved, run_id)
    elif gt_dir:
        path = gt_path(Path(gt_dir), run_id)
    if path.exists():
        update_ground_truth(path, cleared_at=cleared_at)
    else:
        print(f"warning: ground truth {path} not found; nothing updated", file=sys.stderr)
    save_state({"open": None})
    restored = ", ".join(handler.describe(action, before or {}) for handler, action, before in done)
    print(f"{run_id}: cleared at {cleared_at}, back to: {restored or 'nothing to restore'}")


def sleep_until(deadline: float, label: str, sleep: Callable[[float], None] = time.sleep) -> None:
    """Wait until the wall clock reaches `deadline` (epoch seconds).

    Sleeps in slices of at most 5 s and re-reads the clock each time, because the ground truth
    is stamped with wall-clock time and one long sleep can end late (seen on WSL2: 7 %).
    """
    remaining = deadline - time.time()
    if remaining > 0:
        print(f"{label}: {int(remaining)} s", flush=True)
    while (remaining := deadline - time.time()) > 0:
        sleep(min(remaining, 5.0))


def capture_bundle(run_id: str, gt_dir: Path, alerts: list[dict] | None = None) -> str | None:
    """Freeze the run's telemetry into <gt_dir>/../bundles/<run_id>.json.gz through the
    backend project, which is told the opaque run ID and nothing else, except for `alerts`
    filed by hand (they go into the bundle, so it uses scripts/capture_with_alert.py).
    Returns None, or why there is no bundle. Raises only if interrupted."""
    out = gt_dir.resolve().parent / "bundles" / f"{run_id}.json.gz"
    program = [str(CAPTURE_WITH_ALERT)] if alerts else ["-m", "app.telemetry.capture"]
    command = ["uv", "run", "--project", str(BACKEND_DIR), "python", *program,
               "--run-id", run_id, "--out", str(out)]
    for alert in alerts or []:
        command += ["--alert", json.dumps(alert)]
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}  # this script's own venv
    print(f"{run_id}: capturing telemetry to {out}", flush=True)
    try:
        result = subprocess.run(command, cwd=BACKEND_DIR, env=env, check=False,
                                timeout=CAPTURE_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        return type(exc).__name__
    if result.returncode != 0:
        return f"exit status {result.returncode}"
    return None


def _capture_open_run(run_id: str) -> None:
    open_run = load_state()["open"]
    path = Path(open_run["gt_path"])
    scenario = load_scenario(open_run["scenario_id"])
    params = scenario_params(scenario, open_run["target"], open_run.get("overrides"), run_id)
    alerts = [alert for (handler, action), before
              in zip(_handlers(scenario, params), open_run["befores"], strict=False)
              for alert in handler.bundle_alerts(action, before)]
    problem = capture_bundle(run_id, path.parent, alerts)
    if problem is None:
        return
    print(f"warning: {run_id}: capture failed ({problem}); the run goes on", file=sys.stderr)
    if path.exists():
        notes = json.loads(path.read_text()).get("notes")
        failed = f"capture_failed: {problem}"
        update_ground_truth(path, notes=f"{notes}; {failed}" if notes else failed)


def run(scenario_id: str, target: str, baseline: int, observe: int, recover: int,
        gt_dir: Path | None = None, notes: str = "", run_id: str | None = None,
        kube: Kube | None = None, sleep: Callable[[float], None] = time.sleep,
        capture: bool = False, overrides: dict[str, str] | None = None,
        allow_noisy_baseline: bool = False) -> str:
    """baseline, (quiet check), inject, observe, (capture), clear, recover. Clears on Ctrl-C
    or any error. A noisy baseline refuses a --capture run before anything is changed."""
    ensure_context()
    if load_state().get("open"):
        raise InjectError(f"run {load_state()['open']['run_id']} is still open; clear it first")
    scenario = load_scenario(scenario_id)
    if target not in scenario["targets"]:
        raise InjectError(f"{scenario_id} cannot target {target!r} (allowed: {scenario['targets']})")
    gt_dir = _resolve_gt_dir(scenario_id, gt_dir)
    # Refuse a bad --set before spending the baseline.
    params = scenario_params(scenario, target, overrides)
    gap = sum(int(a.get("after_s", 0)) for _, a in _handlers(scenario, params))
    if gap and observe <= gap:
        raise InjectError(f"--observe ({observe} s, counted from the first change) must be "
                          f"longer than the {gap} s between the steps")
    if capture:  # before the baseline wait: nothing is spent on a run that cannot be kept
        require_standard_alert_profile()
    baseline_start = now()
    print(f"baseline from {baseline_start} for {baseline} s")
    sleep_until(time.time() + baseline, "baseline", sleep)
    checked = check_baseline(scenario, target, capture, allow_noisy_baseline)
    started = None
    try:
        started = inject(scenario_id, target, run_id=run_id, gt_dir=gt_dir, notes=notes,
                         baseline_start=baseline_start, observe_seconds=observe, kube=kube,
                         overrides=overrides, baseline_check=checked, sleep=sleep)
        sleep_until(parse_ts(load_state()["open"]["injected_at"]) + observe, "observe", sleep)
        if capture:  # now: the alerts still fire and Jaeger still holds the traces
            _capture_open_run(started)
    except BaseException:
        open_run = load_state().get("open")
        if open_run:
            print(f"interrupted; clearing {open_run['run_id']}", file=sys.stderr)
            clear(open_run["run_id"], gt_dir=gt_dir, kube=kube)
        raise
    clear(started, gt_dir=gt_dir, kube=kube)
    sleep_until(time.time() + recover, "recover", sleep)
    print(f"{started}: done")
    return started


def parse_overrides(pairs: list[str]) -> dict[str, str]:
    overrides = {}
    for pair in pairs:
        name, equals, value = pair.partition("=")
        if not equals or not name or not value:
            raise InjectError(f"bad --set {pair!r}; use name=value")
        overrides[name] = value
    return overrides


def render_scenario(scenario_id: str, target: str, overrides: dict[str, str] | None = None,
                    run_id: str | None = None) -> str:
    """The scenario's actions as inject would send them, as YAML. No cluster call."""
    scenario = load_scenario(scenario_id)
    if target not in scenario["targets"]:
        raise InjectError(f"{scenario_id} cannot target {target!r} (allowed: {scenario['targets']})")
    params = scenario_params(scenario, target, overrides, run_id)
    steps = _handlers(scenario, params)
    text = yaml.safe_dump([action for _, action in steps], sort_keys=False)
    notes = [line for handler, action in steps for line in handler.preview(action)]
    notes += [f"step {n}: once step {n - 1} is in effect, wait {a['after_s']} s, then apply"
              for n, (_, a) in enumerate(steps, 1) if "after_s" in a]
    if scenario.get("clear_order") == "reverse":
        notes.append(f"clear: step {len(steps)} first, back to step 1; then wait for all")
    return text + "".join(f"# {line}\n" for line in notes)


def cleanup(namespace: str, kube: Kube | None = None) -> list[str]:
    """Remove the empty PodNetworkChaos objects Chaos Mesh left in `namespace` (as clear does).
    Refused while a run is open."""
    ensure_context()
    open_run = load_state().get("open")
    if open_run:
        raise InjectError(f"run {open_run['run_id']} is open; clear it (that cleans up too)")
    return remove_empty_pod_network_chaos(kube or Kube(), namespace)


def status() -> int:
    open_run = load_state().get("open")
    if not open_run:
        print("no run is injected")
        return 0
    print(f"OPEN  {open_run['run_id']}  {open_run['scenario_id']} -> {open_run['target']}  "
          f"injected_at={open_run['injected_at']}  ground truth: {open_run['gt_path']}")
    print(f"clear it with: inject.py clear --run-id {open_run['run_id']}")
    return 0


# ----------------------------------------------------------------------------- command line
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser, scenario: bool) -> None:
        if scenario:
            p.add_argument("--scenario", required=True)
            p.add_argument("--target", required=True)
        p.add_argument("--gt-dir", type=Path, default=None, help="default eval/ground_truth")
        if scenario:
            p.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                           help="change a scenario parameter")
            p.add_argument("--api-url", help="RootTrace API for a manual alert (default "
                                             "RT_API_URL or http://localhost:8000)")

    p = sub.add_parser("inject", help="apply a scenario and write ground truth")
    common(p, True)
    p.add_argument("--run-id")
    p.add_argument("--notes", default="")
    p = sub.add_parser("clear", help="undo an injected run")
    common(p, False)
    p.add_argument("--run-id", required=True)
    p = sub.add_parser("run", help="baseline, inject, observe, clear, recover")
    common(p, True)
    p.add_argument("--run-id")
    p.add_argument("--baseline", default="3m")
    p.add_argument("--observe", default="5m")
    p.add_argument("--recover", default="2m")
    p.add_argument("--notes", default="")
    p.add_argument("--capture", action="store_true",
                   help="freeze the run's telemetry into a bundle before the clear; refuses "
                        "to inject after a baseline with 5xx, alerts or error traces")
    p.add_argument("--allow-noisy-baseline", action="store_true",
                   help="with --capture: inject even if the baseline is not quiet (recorded "
                        "in the ground truth)")
    sub.add_parser("status", help="show a run that is injected and not cleared")
    p = sub.add_parser("render", help="print a scenario's actions with parameters filled in; "
                                      "no cluster call")
    common(p, True)
    p.add_argument("--run-id", help="fills {run_tag}; default a placeholder tag")
    p = sub.add_parser("cleanup", help="delete empty PodNetworkChaos objects left by Chaos "
                                       "Mesh (those with actions are left)")
    p.add_argument("--namespace", default="shop")
    return parser


def main(argv: list[str] | None = None) -> int:
    global API_URL
    args = build_parser().parse_args(argv)
    if getattr(args, "api_url", None):
        API_URL = args.api_url.rstrip("/")
    # A terminated run clears like an interrupted one.
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        if args.command == "status":
            return status()
        if args.command == "render":
            print(render_scenario(args.scenario, args.target, parse_overrides(args.set),
                                  args.run_id), end="")
            return 0
        if args.command == "inject":
            inject(args.scenario, args.target, args.run_id, args.gt_dir, args.notes,
                   overrides=parse_overrides(args.set))
        elif args.command == "clear":
            clear(args.run_id, args.gt_dir)
        elif args.command == "cleanup":
            cleanup(args.namespace)
        elif args.command == "run":
            run(args.scenario, args.target, parse_duration(args.baseline),
                parse_duration(args.observe), parse_duration(args.recover),
                args.gt_dir, args.notes, args.run_id, capture=args.capture,
                overrides=parse_overrides(args.set),
                allow_noisy_baseline=args.allow_noisy_baseline)
    except InjectError as exc:
        print(f"inject: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("inject: interrupted", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
