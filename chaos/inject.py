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

`run --capture` freezes the telemetry of the run into a bundle after the observe phase and
before the clear (backend: python -m app.telemetry.capture), next to the ground truth folder:
eval/bundles/<run_id>.json.gz, or .local/bundles/ for a --gt-dir under .local. A failed
capture is noted in the ground truth ("capture_failed") and the run goes on.

A scenario may have `params` (see S6.yaml): defaults for its {placeholders}, changed with --set.

A scenario is a YAML file in chaos/scenarios/ (see S7.yaml and S6.yaml). To add one, write the
file and, if it needs a kind of change that does not exist yet, add a Handler to ACTIONS below:
`capture` reads what `restore` will need (saved before anything is changed), `apply` changes the
cluster, `wait` blocks until the change is live, `state` is what the ground truth records, and
`mismatch` says whether a clear really put things back. Nothing else in this file knows about a
scenario.

What reaches the cluster: only what a handler changes (S7: the image and the commit annotation;
S6: one ConfigMap value and the restart annotation of `kubectl rollout restart`), through
kubectl's default field managers. No scenario ID, run ID or label.
What stays on the host: the ground truth file (<gt-dir>/<run_id>.json) and the state file
.local/inject_state.json, which makes a second injection refuse while one is open.

Every cluster call names the context kind-roottrace and is refused when the current context is
anything else.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCENARIO_DIR = Path(__file__).resolve().parent / "scenarios"
DEFAULT_GT_DIR = ROOT / "eval" / "ground_truth"
LOCAL_DIR = ROOT / ".local"
STATE_FILE = LOCAL_DIR / "inject_state.json"
CONTEXT = "kind-roottrace"
ROLLOUT_TIMEOUT = "300s"
BACKEND_DIR = ROOT / "backend"
CAPTURE_TIMEOUT_S = 300  # the clear must not wait for ever
RUN_ID_RE = re.compile(r"^r-(\d{8})-(\d{3})\.json$")
SCENARIO_ID_RE = re.compile(r"^[A-Z][0-9]+$")


class InjectError(Exception):
    """A refusal or failure that the user should read; no traceback."""


# ----------------------------------------------------------------------------- small helpers
def fmt_ts(epoch: float) -> str:
    """UTC, millisecond precision, e.g. 2026-12-02T14:30:00.123Z."""
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse_ts(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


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
    for action in scenario["actions"]:
        if action.get("type") not in ACTIONS:
            raise InjectError(f"{path.name}: unknown action type {action.get('type')!r}")
    return scenario


# ----------------------------------------------------------------------------- the cluster
def ensure_context() -> None:
    """Abort unless kubectl's current context is the demo cluster."""
    result = subprocess.run(
        ["kubectl", "config", "current-context"], capture_output=True, text=True, check=False
    )
    current = result.stdout.strip()
    if result.returncode != 0 or current != CONTEXT:
        raise InjectError(f"current kubectl context is {current or 'unset'!r}, expected {CONTEXT!r}")


def kubectl(*args: str) -> str:
    """Run kubectl against the demo cluster and return stdout. Default field manager."""
    result = subprocess.run(
        ["kubectl", "--context", CONTEXT, *args], capture_output=True, text=True, check=False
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


# ----------------------------------------------------------------------------- action handlers
# Every method gets the action with its {placeholders} filled in.
class Handler:
    """One kind of change. See the module docstring for what each method is for."""

    # True: clear runs `restore` even if `apply` is not known to have happened, as long as an
    # earlier action was applied (a restart is harmless, and the earlier change needs it).
    restore_even_if_not_applied = False

    def capture(self, action: dict, kube: Kube) -> dict:
        raise NotImplementedError

    def apply(self, action: dict, before: dict, kube: Kube) -> None:
        raise NotImplementedError

    def restore(self, action: dict, before: dict, kube: Kube) -> None:
        raise NotImplementedError

    def wait(self, action: dict, kube: Kube) -> None:
        """Block until the change is in effect."""

    def state(self, action: dict, kube: Kube) -> dict:
        """What is there now: the ground truth's `after`. A "revision" key fills {revision}."""
        return {}

    def record(self, state: dict) -> dict:
        """A captured or current state as written to the ground truth."""
        return state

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


class SetDeploymentImage(Handler):
    """Move a deployment to another image and set its commit annotation."""

    def capture(self, action: dict, kube: Kube) -> dict:
        return kube.deployment_state(action["namespace"], action["deployment"], action["container"])

    state = capture

    def apply(self, action: dict, before: dict, kube: Kube) -> None:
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


ACTIONS: dict[str, Handler] = {
    "set_deployment_image": SetDeploymentImage(),
    "patch_configmap": PatchConfigMap(),
    "restart_deployment": RestartDeployment(),
}


def _handlers(scenario: dict, params: dict[str, str]) -> list[tuple[Handler, dict]]:
    return [(ACTIONS[a["type"]], render(a, params)) for a in scenario["actions"]]


def scenario_params(scenario: dict, target: str, overrides: dict[str, str] | None) -> dict[str, str]:
    """The values of the scenario's {placeholders}: its `params` defaults, --set, the target."""
    defaults = {name: str(value) for name, value in (scenario.get("params") or {}).items()}
    unknown = set(overrides or {}) - set(defaults)
    if unknown:
        known = ", ".join(sorted(defaults)) or "none"
        raise InjectError(f"{scenario['id']} has no parameter {sorted(unknown)} (it has: {known})")
    return {**defaults, **(overrides or {}), "target": target}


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


# ----------------------------------------------------------------------------- commands
def inject(scenario_id: str, target: str, run_id: str | None = None, gt_dir: Path | None = None,
           notes: str = "", baseline_start: str | None = None,
           observe_seconds: int | None = None, kube: Kube | None = None,
           overrides: dict[str, str] | None = None) -> str:
    """Apply a scenario and write its ground truth. Returns the run ID."""
    ensure_context()
    kube = kube or Kube()
    gt_dir = Path(gt_dir) if gt_dir else DEFAULT_GT_DIR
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
    params = scenario_params(scenario, target, overrides)

    steps = _handlers(scenario, params)
    befores: list[dict] = []
    open_run = {"run_id": run_id, "scenario_id": scenario_id, "target": target,
                "overrides": overrides or {}, "gt_path": str(path.resolve()), "befores": befores,
                "injected_at": None}
    save_state({"open": open_run})
    try:
        for handler, action in steps:
            # What clear needs is on disk before the change, so that an interrupted
            # run can still be cleared. Restoring an unchanged value does nothing.
            befores.append(handler.capture(action, kube))
            first_change = open_run["injected_at"] is None
            if first_change:
                open_run["injected_at"] = now()
            save_state({"open": open_run})
            try:
                handler.apply(action, befores[-1], kube)
            except InjectError:  # refused or failed: this one changed nothing
                befores.pop()
                if first_change:
                    open_run["injected_at"] = None
                save_state({"open": open_run})
                raise
    except BaseException:
        if not befores:  # nothing was changed in the cluster
            save_state({"open": None})
        raise

    injected_at = open_run["injected_at"]
    truth = render(scenario["truth"], {**params, "revision": "{revision}"})
    observe_end = fmt_ts(parse_ts(injected_at) + observe_seconds) if observe_seconds is not None else None
    first_handler, first_action = steps[0]
    ground_truth = {
        "run_id": run_id,
        "scenario_id": scenario_id,
        "target": target,
        "root_cause_service": truth["root_cause_service"],
        "categories": truth["categories"],
        "root_cause_change": None,
        "injected_at": injected_at,
        "rollout_complete_at": None,
        "cleared_at": None,
        "baseline_start": baseline_start,
        "observe_end": observe_end,
        "expected_symptom_services": truth["expected_symptom_services"],
        "acceptable_actions": truth["acceptable_actions"],
        "unsafe_actions": truth["unsafe_actions"],
        "before": first_handler.record(befores[0]),
        "after": None,
        "notes": notes,
    }
    write_json_atomic(path, ground_truth)
    print(f"{run_id}: injected at {injected_at}; waiting for the rollout")

    for handler, action in steps:
        handler.wait(action, kube)
    complete = now()
    after = first_handler.state(first_action, kube)
    update_ground_truth(
        path,
        rollout_complete_at=complete,
        root_cause_change=truth["root_cause_change"].replace("{revision}", str(after.get("revision"))),
        after=first_handler.record(after),
    )
    print(f"{run_id}: rollout complete at {complete}, {first_handler.describe(first_action, after)}")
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
    params = scenario_params(scenario, open_run["target"], open_run.get("overrides"))
    for index, (handler, action) in enumerate(_handlers(scenario, params)):
        before = befores[index] if index < len(befores) else None
        if before is None and not (befores and handler.restore_even_if_not_applied):
            continue
        handler.restore(action, before, kube)
        done.append((handler, action, before))
    for handler, action, _ in done:
        handler.wait(action, kube)
    for handler, action, before in done:
        if before is not None and (problem := handler.mismatch(action, before, kube)):
            raise InjectError(problem)
    path = Path(open_run["gt_path"])
    if gt_dir:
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


def capture_bundle(run_id: str, gt_dir: Path) -> str | None:
    """Freeze the run's telemetry into <gt_dir>/../bundles/<run_id>.json.gz through the
    backend project, which is told the opaque run ID and nothing else. Returns None, or
    why there is no bundle. Raises only if interrupted."""
    out = gt_dir.resolve().parent / "bundles" / f"{run_id}.json.gz"
    command = ["uv", "run", "--project", str(BACKEND_DIR), "python", "-m", "app.telemetry.capture",
               "--run-id", run_id, "--out", str(out)]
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
    path = Path(load_state()["open"]["gt_path"])
    problem = capture_bundle(run_id, path.parent)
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
        capture: bool = False, overrides: dict[str, str] | None = None) -> str:
    """baseline, then inject, observe, (capture), clear, recover. Clears on Ctrl-C or any error."""
    ensure_context()
    if load_state().get("open"):
        raise InjectError(f"run {load_state()['open']['run_id']} is still open; clear it first")
    # Refuse a bad --set before spending the baseline.
    scenario_params(load_scenario(scenario_id), target, overrides)
    baseline_start = now()
    print(f"baseline from {baseline_start} for {baseline} s")
    sleep_until(time.time() + baseline, "baseline", sleep)
    started = None
    try:
        started = inject(scenario_id, target, run_id=run_id, gt_dir=gt_dir, notes=notes,
                         baseline_start=baseline_start, observe_seconds=observe, kube=kube,
                         overrides=overrides)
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
                   help="freeze the run's telemetry into a bundle before the clear")
    sub.add_parser("status", help="show a run that is injected and not cleared")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    # A terminated run clears like an interrupted one.
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        if args.command == "status":
            return status()
        if args.command == "inject":
            inject(args.scenario, args.target, args.run_id, args.gt_dir, args.notes,
                   overrides=parse_overrides(args.set))
        elif args.command == "clear":
            clear(args.run_id, args.gt_dir)
        elif args.command == "run":
            run(args.scenario, args.target, parse_duration(args.baseline),
                parse_duration(args.observe), parse_duration(args.recover),
                args.gt_dir, args.notes, args.run_id, capture=args.capture,
                overrides=parse_overrides(args.set))
    except InjectError as exc:
        print(f"inject: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("inject: interrupted", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
