"""The console's only way to change the cluster: chaos/inject.py's own functions and handlers.

- A fault is `inject.inject()` / `inject.clear()`, i.e. a dev run without --capture. Its ground
  truth goes to .local/console/runs/<run_id>.json, never to eval/; run IDs there are
  r-YYYYMMDD-9NN so that they never look like an eval run's. inject.py's state file
  (.local/inject_state.json) still allows one open run, shared with the command line.
- Before injecting, the quiet-baseline check runs with capture=False: it only warns (logged),
  exactly as `inject.py run` without --capture does.
- catalog-rollout is C2's first step through inject.py's SetDeploymentImage handler, outside
  inject.py's open-run slot, so it can run next to one fault.
- Baseline restore uses the handlers' restore paths (image, ConfigMap + restart, Chaos Mesh
  delete + PodNetworkChaos cleanup, order's admin DELETE /state).

inject.py prints what it does; while one of these calls runs, its output goes to the console
log (install_output_router, from __main__ only).
"""

from __future__ import annotations

import contextlib
import logging
import re
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CHAOS_DIR = Path(__file__).resolve().parent.parent
if str(CHAOS_DIR) not in sys.path:
    sys.path.insert(0, str(CHAOS_DIR))
import inject

log = logging.getLogger("console")
NETWORK_CHAOS = "networkchaos.chaos-mesh.org"
FIRST_CONSOLE_RUN = 901  # r-YYYYMMDD-9NN: console dev runs

_local = threading.local()


class _ThreadRouter:
    """sys.stdout/sys.stderr stand-in: what a thread inside `captured()` prints goes to the
    console log, everything else to the real stream."""

    def __init__(self, original, level: int):
        self.original = original
        self.level = level

    def write(self, text: str) -> int:
        if getattr(_local, "capture", False):
            for line in text.splitlines():
                if line.strip():
                    log.log(self.level, "inject.py: %s", line)
            return len(text)
        return self.original.write(text)

    def flush(self) -> None:
        self.original.flush()

    def __getattr__(self, name: str) -> Any:
        return getattr(self.original, name)


def install_output_router() -> None:
    if not isinstance(sys.stdout, _ThreadRouter):
        sys.stdout = _ThreadRouter(sys.stdout, logging.INFO)
        sys.stderr = _ThreadRouter(sys.stderr, logging.WARNING)


@contextlib.contextmanager
def captured():
    _local.capture = True
    try:
        yield
    finally:
        _local.capture = False


def version_of(image: str) -> str:
    """shoplite:payment-1.4.0 -> 1.4.0; anything else -> its tag."""
    tag = image.split("@")[0].rpartition(":")[2]
    match = re.fullmatch(r"[a-z]+-(\d+(?:\.\d+)*)", tag)
    return match.group(1) if match else tag


class InjectorBackend:
    def __init__(self, gt_dir: Path):
        self.gt_dir = gt_dir

    # ------------------------------------------------------------------ inject.py's open run
    def open_run(self) -> dict | None:
        return inject.load_state().get("open")

    def owns(self, open_run: dict) -> bool:
        """True for a run this console started (its ground truth is in our runs folder)."""
        try:
            return Path(open_run["gt_path"]).resolve().parent == self.gt_dir.resolve()
        except (KeyError, TypeError, OSError):
            return False

    def allocate_run_id(self, today: datetime | None = None) -> str:
        stamp = (today or datetime.now(UTC)).strftime("%Y%m%d")
        used = [FIRST_CONSOLE_RUN - 1]
        if self.gt_dir.is_dir():
            for path in self.gt_dir.iterdir():
                match = inject.RUN_ID_RE.match(path.name)
                if match and match.group(1) == stamp:
                    used.append(int(match.group(2)))
        number = max(used) + 1
        if number > 999:
            raise inject.InjectError("no console run ID left for today (r-...-999 used)")
        return f"r-{stamp}-{number:03d}"

    def validate(self, scenario_id: str, target: str, params: dict[str, str] | None) -> None:
        """Raises InjectError for an unknown parameter or a bad value; changes nothing."""
        scenario = inject.load_scenario(scenario_id)
        inject.scenario_params(scenario, target, params or None)

    def inject(self, scenario_id: str, target: str, params: dict[str, str] | None) -> dict:
        with captured():
            scenario = inject.load_scenario(scenario_id)
            # Non-capture: check_baseline only warns, never refuses (inject.py's own rule).
            check = inject.check_baseline(scenario, target, capture=False, allow_noisy=False)
            log.info("quiet-baseline check before %s (dev run, no capture, warning only): "
                     "quiet=%s findings=%d unchecked=%d", scenario_id, check["quiet"],
                     len(check["findings"]), len(check["unchecked"]))
            run_id = inject.inject(scenario_id, target, run_id=self.allocate_run_id(),
                                   gt_dir=self.gt_dir, notes="console dev run (no capture)",
                                   overrides=params or None, baseline_check=check)
        open_run = self.open_run() or {}
        return {"run_id": run_id, "injected_at": open_run.get("injected_at"),
                "baseline_quiet": check["quiet"]}

    def clear(self, run_id: str) -> None:
        open_run = self.open_run()
        if open_run and not self.owns(open_run):
            raise inject.InjectError(f"run {run_id} was not started by the console")
        with captured():
            inject.clear(run_id, gt_dir=self.gt_dir)

    def _steps(self, open_run: dict) -> list[tuple[inject.Handler, dict]]:
        scenario = inject.load_scenario(open_run["scenario_id"])
        params = inject.scenario_params(scenario, open_run["target"], open_run.get("overrides"),
                                        open_run["run_id"])
        return inject._handlers(scenario, params)

    def reverted_outside(self, open_run: dict) -> str | None:
        """If every change of the run that RootTrace's executor could undo (an image, a
        ConfigMap value) is back to what it was before, say what; else None. Runs with a
        Chaos Mesh object or an admin switch are only ever ended by a clear."""
        befores = open_run.get("befores") or []
        if not befores:
            return None
        kube = inject.Kube()
        back: list[str] = []
        for (handler, action), before in zip(self._steps(open_run), befores, strict=False):
            if action["type"] == "restart_deployment":
                continue
            if action["type"] == "set_deployment_image":
                now = handler.capture(action, kube)
                if now["image"] != before["image"]:
                    return None
                back.append(f"{action['deployment']} back on {version_of(before['image'])}")
            elif action["type"] == "patch_configmap":
                if handler.capture(action, kube)["value"] != before["value"]:
                    return None
                back.append(f"{action['configmap']} {action['key']} back to {before['value']}")
            elif action["type"] == "patch_deployment_env":
                if before.get("_clear_rollout_pending"):
                    return None
                now = handler.capture(action, kube)
                if handler.record(now) == handler.record(before):
                    detail = (f"back to {before['value']}" if before.get("present")
                              else "removed")
                    back.append(f"{action['deployment']} {action['name']} {detail}")
                elif now["present"] and (now["value"] != action["value"] or now.get("value_from")):
                    found = "valueFrom" if now.get("value_from") else repr(now["value"])
                    raise inject.InjectError(
                        f"deployment/{action['deployment']} container {action['container']} "
                        f"env {action['name']} was modified externally (found {found}, expected "
                        f"{action['value']!r}); cannot classify as rollback"
                    )
                else:
                    return None
            else:
                return None
        return ", ".join(back) or None

    def close_reverted(self, open_run: dict, how: str) -> None:
        """Close the run without touching the cluster (it is already back): note it in the
        dev run's ground truth and free inject.py's open-run slot."""
        if not self.owns(open_run):
            raise inject.InjectError(f"run {open_run.get('run_id')} was not started by the console")
        current = self.open_run()
        if not current or current.get("run_id") != open_run["run_id"]:
            return
        resolved = inject._resolve_gt_dir(open_run["scenario_id"], self.gt_dir)
        path = inject.gt_path(resolved, open_run["run_id"])
        if path.exists():
            inject.update_ground_truth(path, cleared_at=inject.now(),
                                       notes=f"console dev run (no capture); cleared outside "
                                             f"the injector: {how}")
        inject.save_state({"open": None})
        log.info("run %s closed without a clear: %s", open_run["run_id"], how)

    # ------------------------------------------------------------------ catalog rollout (C2 step 1)
    def _catalog_step(self) -> tuple[inject.Handler, dict]:
        scenario = inject.load_scenario("C2")
        handler, action = inject._handlers(scenario, inject.scenario_params(scenario, "payment",
                                                                            None))[0]
        if action.get("deployment") != "catalog" or action["type"] != "set_deployment_image":
            raise inject.InjectError("C2's first step is no longer the catalog rollout")
        return handler, action

    @property
    def catalog_image(self) -> str:
        return self._catalog_step()[1]["image"]

    def catalog_rollout(self) -> dict:
        handler, action = self._catalog_step()
        with captured():
            inject.ensure_context()
            kube = inject.Kube()
            before = handler.capture(action, kube)
            if before["image"] == action["image"]:
                raise inject.InjectError(f"catalog is already on {version_of(action['image'])}")
            handler.apply(action, before, kube)
            handler.wait_applied(action, before, kube)
        return handler.record(before)

    def catalog_restore(self, before: dict) -> None:
        handler, action = self._catalog_step()
        with captured():
            inject.ensure_context()
            kube = inject.Kube()
            handler.restore(action, before, kube)
            handler.wait_restored(action, before, kube)
            if problem := handler.mismatch(action, before, kube):
                raise inject.InjectError(problem)

    # ------------------------------------------------------------------ baseline
    def _s3_action(self) -> tuple[inject.Handler, dict]:
        scenario = inject.load_scenario("S3")
        return inject._handlers(scenario, inject.scenario_params(scenario, "order", None))[0]

    def read_flags(self) -> dict:
        """order's admin GET /state (kubectl exec; reads only)."""
        handler, action = self._s3_action()
        with captured():
            inject.ensure_context()
            return handler.state(action, inject.Kube()).get("admin") or {}

    def restore(self, fix: dict) -> str:
        """One baseline fix through inject.py's restore paths. Returns what was done."""
        kind = fix["kind"]
        if kind == "run":
            self.clear(fix["run_id"])
            return f"run {fix['run_id']} cleared"
        with captured():
            inject.ensure_context()
            kube = inject.Kube()
            if kind == "image":
                handler = inject.ACTIONS["set_deployment_image"]
                action = {"namespace": "shop", "deployment": fix["deployment"],
                          "container": fix["container"], "image": fix["image"]}
                before = {"image": fix["image"], "commit_annotation": fix.get("commit_annotation")}
                handler.restore(action, before, kube)
                handler.wait_restored(action, before, kube)
                return f"{fix['deployment']} back on {version_of(fix['image'])}"
            if kind == "config":
                patch = inject.ACTIONS["patch_configmap"]
                action = {"namespace": "shop", "configmap": fix["configmap"], "key": fix["key"]}
                patch.restore(action, {"key": fix["key"], "value": fix["value"]}, kube)
                restart = inject.ACTIONS["restart_deployment"]
                rollout = {"namespace": "shop", "deployment": fix["deployment"]}
                restart.restore(rollout, None, kube)
                restart.wait_restored(rollout, None, kube)
                return f"{fix['configmap']} {fix['key']}={fix['value']}, {fix['deployment']} restarted"
            if kind == "env":
                handler = inject.ACTIONS["patch_deployment_env"]
                action = {"namespace": "shop", "deployment": fix["deployment"],
                          "container": fix["container"], "name": fix["name"],
                          "value": fix["value"]}
                before = {"deployment": fix["deployment"], "container": fix["container"],
                          "name": fix["name"], "present": False, "value": None, "value_from": None}
                handler.restore(action, before, kube)
                handler.wait_restored(action, before, kube)
                if problem := handler.mismatch(action, before, kube):
                    raise inject.InjectError(problem)
                return f"{fix['deployment']} {fix['name']} removed"
            if kind == "chaos":
                for name in fix["names"]:
                    kube.delete_object(NETWORK_CHAOS, inject.CHAOS_NAMESPACE, name)
                removed = inject.remove_empty_pod_network_chaos(kube, "shop")
                return (f"deleted {', '.join(fix['names'])}; removed {len(removed)} empty "
                        "podnetworkchaos")
            if kind == "cleanup":
                removed = inject.remove_empty_pod_network_chaos(kube, "shop")
                return f"removed {len(removed)} empty podnetworkchaos"
            if kind == "flag":
                handler, action = self._s3_action()
                handler.restore(action, None, kube)
                handler.wait_restored(action, None, kube)
                return "order /state reset"
        raise inject.InjectError(f"unknown fix {kind!r}")
