"""Decisions about faults: one at a time (catalog-rollout may sit next to it), background jobs,
reconciling with the cluster, and the baseline check/restore.

Reconcile (at start-up and on every status poll):
- the console's fault is active but inject.py has no open run: it was cleared outside the
  console (inject.py clear); forget it.
- inject.py has an open run the console does not know: show it (a command-line run is shown,
  never cleared from here: its ground truth may be an eval run's).
- the console's own run is active and everything it changed that an executor can undo is back
  (payment on 1.4.0 after RootTrace's rollback): "cleared by rollback". The run is closed
  without touching the cluster; the console never rolls back again.
- the catalog rollout is active but catalog is no longer on 2.3.1: undone outside; forget it.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from .catalog import BY_ID, BY_SCENARIO, CATALOG_ROLLOUT, lasts_s
from .monitor import (
    COMMIT_KEY,
    HTTP_SERVICES,
    Monitor,
    _container,
    _named_container,
    _pod_ready,
    _revision,
)
from .sources import SourceDown
from .state import StateStore, iso, parse_iso

log = logging.getLogger("console")
BUSY = ("injecting", "clearing")
CHECK_VALID_S = 10 * 60
EMERGENCY = "kubectl -n shop rollout restart deployment/{name}"


class Conflict(Exception):
    """409: not now (a fault is active, a job is running, no check to restore from)."""


class NotFound(Exception):
    """404."""


class BadRequest(Exception):
    """400."""


def thread_runner(job: Callable[[], None]) -> None:
    threading.Thread(target=job, daemon=True).start()


class Controller:
    def __init__(self, store: StateStore, backend: Any, monitor: Monitor,
                 runner: Callable[[Callable[[], None]], None] = thread_runner,
                 clock: Callable[[], float] = time.time):
        self.store = store
        self.backend = backend
        self.monitor = monitor
        self.runner = runner
        self.clock = clock
        self.lock = store.lock

    # ------------------------------------------------------------------ what is active
    def _decorate(self, item: dict | None) -> dict | None:
        if not item:
            return None
        now = self.clock()
        started = parse_iso(item.get("injected_at") or item.get("started_at"))
        if (item["phase"] == "injecting" and item["id"] != CATALOG_ROLLOUT
                and not item.get("injected_at")):
            started = None  # inject.py is still checking the baseline: nothing changed yet
        expires = parse_iso(item.get("expires_at"))
        return {**{k: v for k, v in item.items() if k != "before"},
                "elapsed_s": round(now - started) if started else None,
                "expires_in_s": max(0, round(expires - now)) if expires else None,
                "expired": bool(expires and now >= expires)}

    def active(self) -> dict:
        return {"fault": self._decorate(self.store.get("fault")),
                "catalog_rollout": self._decorate(self.store.get("catalog")),
                "last_cleared": self.store.get("last_cleared"),
                "restore": self.store.get("restore"),
                "baseline_check": self.store.get("baseline_check")}

    def _restoring(self) -> bool:
        return (self.store.get("restore") or {}).get("phase") == "running"

    def _open_run(self) -> dict | None:
        try:
            return self.backend.open_run()
        except Exception as exc:  # noqa: BLE001 -- unreadable state file: show, do not crash
            log.warning("cannot read inject.py's state: %s", exc)
            return None

    # ------------------------------------------------------------------ inject
    def inject(self, fault_id: str, params: dict | None) -> dict:
        fault = BY_ID.get(fault_id)
        if fault is None:
            raise NotFound(f"no fault {fault_id!r}")
        params = {str(k): str(v) for k, v in (params or {}).items()}
        with self.lock:
            if self._restoring():
                raise Conflict("a baseline restore is running")
            if fault_id == CATALOG_ROLLOUT:
                if params:
                    raise BadRequest("catalog-rollout takes no params")
                if self.store.get("catalog"):
                    raise Conflict("the catalog rollout is already active; undo it first")
                self.store.set(catalog={"id": fault_id, "target": fault["target"],
                                        "phase": "injecting", "started_at": iso(self.clock()),
                                        "before": None, "error": None})
                self.runner(self._do_catalog)
                return self.active()
            current = self.store.get("fault")
            open_run = self._open_run()
            if current or open_run:
                what = current["id"] if current else f"run {open_run['run_id']} (inject.py)"
                raise Conflict(f"{what} is active: one fault at a time; clear it first")
            try:
                self.backend.validate(fault["scenario"], fault["target"], params)
            except Exception as exc:  # noqa: BLE001 -- inject.InjectError: bad --set
                raise BadRequest(str(exc)) from None
            self.store.set(fault={"id": fault_id, "scenario": fault["scenario"],
                                  "target": fault["target"], "params": params,
                                  "phase": "injecting", "run_id": None, "source": "console",
                                  "started_at": iso(self.clock()), "injected_at": None,
                                  "expires_at": None, "error": None})
        log.info("inject %s requested (params %s)", fault_id, params or "default")
        self.runner(lambda: self._do_inject(fault, params))
        return self.active()

    def _do_inject(self, fault: dict, params: dict[str, str]) -> None:
        try:
            result = self.backend.inject(fault["scenario"], fault["target"], params or None)
        except BaseException as exc:  # noqa: BLE001 -- recorded, the page shows it
            message = str(exc) or type(exc).__name__
            open_run = self._open_run()
            with self.lock:
                if open_run and self.backend.owns(open_run):  # partly applied: keep, so it can be cleared
                    self.store.set(fault={**self.store.get("fault"), "phase": "active",
                                          "run_id": open_run["run_id"],
                                          "injected_at": open_run.get("injected_at"),
                                          "error": message})
                else:
                    self.store.set(fault=None)
            self.store.event("inject_failed", f"{fault['id']} failed: {message}",
                             service=fault["target"], fault=fault["id"])
            log.error("inject %s failed: %s", fault["id"], message)
            return
        injected = parse_iso(result.get("injected_at")) or self.clock()
        lasting = lasts_s(fault, params)
        with self.lock:
            self.store.set(fault={**self.store.get("fault"), "phase": "active",
                                  "run_id": result["run_id"], "injected_at": iso(injected),
                                  "expires_at": iso(injected + lasting) if lasting else None,
                                  "baseline_quiet": result.get("baseline_quiet")})
        self.store.event("inject", f"{fault['id']} injected: {fault['title']} "
                                   f"(dev run {result['run_id']})",
                         service=fault["target"], at=injected, fault=fault["id"],
                         run_id=result["run_id"])

    def _do_catalog(self) -> None:
        started = parse_iso(self.store.get("catalog")["started_at"])
        try:
            before = self.backend.catalog_rollout()
        except BaseException as exc:  # noqa: BLE001
            self.store.set(catalog=None)
            self.store.event("inject_failed", f"catalog rollout failed: {exc}",
                             service="catalog", fault=CATALOG_ROLLOUT)
            return
        with self.lock:
            self.store.set(catalog={**self.store.get("catalog"), "phase": "active",
                                    "before": before, "injected_at": iso(started)})
        self.store.event("inject", f"catalog rollout to {self.backend.catalog_image}",
                         service="catalog", at=started, fault=CATALOG_ROLLOUT)

    # ------------------------------------------------------------------ clear
    def clear(self, which: str | None) -> dict:
        with self.lock:
            if self._restoring():
                raise Conflict("a baseline restore is running")
            if which == CATALOG_ROLLOUT:
                catalog = self.store.get("catalog")
                if not catalog:
                    raise Conflict("no catalog rollout to undo")
                if catalog["phase"] != "active":
                    raise Conflict(f"catalog rollout is {catalog['phase']}; wait")
                self.store.set(catalog={**catalog, "phase": "clearing"})
                self.runner(lambda: self._do_catalog_restore(catalog["before"]))
                return self.active()
            if which not in (None, "", "fault") and which not in BY_ID:
                raise NotFound(f"no fault {which!r}")
            fault = self.store.get("fault")
            if fault and fault["phase"] in BUSY:
                raise Conflict(f"{fault['id']} is {fault['phase']}; wait")
            open_run = self._open_run()
            if not open_run:
                if fault:  # gone already: reconcile's job, done here
                    self.store.set(fault=None)
                    return self.active()
                raise Conflict("nothing to clear")
            if not self.backend.owns(open_run):
                raise Conflict(f"run {open_run['run_id']} was started from the command line "
                               "(inject.py or batch.py); clear it there")
            fault = fault or self._adopted(open_run)
            self.store.set(fault={**fault, "phase": "clearing", "error": None})
        log.info("clear %s (run %s) requested", fault["id"], open_run["run_id"])
        self.runner(lambda: self._do_clear(fault, open_run["run_id"]))
        return self.active()

    def _do_clear(self, fault: dict, run_id: str) -> None:
        try:
            self.backend.clear(run_id)
        except BaseException as exc:  # noqa: BLE001
            with self.lock:
                self.store.set(fault={**self.store.get("fault"), "phase": "active",
                                      "error": f"clear failed: {exc}"})
            self.store.event("clear_failed", f"{fault['id']} clear failed: {exc}",
                             service=fault["target"], fault=fault["id"], run_id=run_id)
            return
        self._cleared(fault, run_id, "console clear", f"{fault['id']} cleared (run {run_id})")

    def _cleared(self, fault: dict, run_id: str, how: str, text: str) -> None:
        at = self.clock()
        with self.lock:
            self.store.set(fault=None, last_cleared={"id": fault["id"], "run_id": run_id,
                                                     "at": iso(at), "how": how})
        self.store.event("clear", text, service=fault.get("target"), at=at, fault=fault["id"],
                         run_id=run_id, how=how)

    def _do_catalog_restore(self, before: dict) -> None:
        try:
            self.backend.catalog_restore(before)
        except BaseException as exc:  # noqa: BLE001
            with self.lock:
                self.store.set(catalog={**self.store.get("catalog"), "phase": "active",
                                        "error": f"undo failed: {exc}"})
            self.store.event("clear_failed", f"catalog rollout undo failed: {exc}",
                             service="catalog", fault=CATALOG_ROLLOUT)
            return
        self.store.set(catalog=None)
        self.store.event("clear", "catalog rollout undone", service="catalog",
                         fault=CATALOG_ROLLOUT, how="console clear")

    # ------------------------------------------------------------------ reconcile
    def _adopted(self, open_run: dict) -> dict:
        scenario = open_run.get("scenario_id")
        known = BY_SCENARIO.get(scenario, {})
        return {"id": known.get("id", scenario), "scenario": scenario,
                "target": open_run.get("target"), "params": open_run.get("overrides") or {},
                "phase": "active", "run_id": open_run.get("run_id"),
                "source": "console" if self.backend.owns(open_run) else "command line",
                "started_at": open_run.get("injected_at"),
                "injected_at": open_run.get("injected_at"), "expires_at": None, "error": None}

    def reconcile(self) -> None:
        with self.lock:
            fault = self.store.get("fault")
            open_run = self._open_run()
            if fault and fault["phase"] in BUSY or self._restoring():
                # A job owns it. inject.py notes the injection time before it waits for the
                # rollout (up to a minute): show it from then on.
                if (fault and fault["phase"] == "injecting" and not fault.get("injected_at")
                        and open_run and open_run.get("injected_at")
                        and self.backend.owns(open_run)):
                    self.store.set(fault={**fault, "run_id": open_run["run_id"],
                                          "injected_at": open_run["injected_at"]})
            elif fault and open_run is None:
                self._cleared(fault, fault.get("run_id"), "outside the console",
                              f"{fault['id']} cleared outside the console")
            elif fault is None and open_run is not None:
                adopted = self._adopted(open_run)
                self.store.set(fault=adopted)
                log.info("showing open run %s (%s) started by the %s", adopted["run_id"],
                         adopted["scenario"], adopted["source"])
            elif (fault and open_run and fault.get("run_id") == open_run.get("run_id")
                  and self.backend.owns(open_run)):
                try:
                    how = self.backend.reverted_outside(open_run)
                except Exception as exc:  # noqa: BLE001 -- cannot tell: leave it active
                    log.warning("reconcile %s: %s", fault["id"], exc)
                    how = None
                if how:
                    self.backend.close_reverted(open_run, how)
                    self._cleared(fault, open_run["run_id"], "rollback",
                                  f"{fault['id']} cleared by rollback: {how} (the console "
                                  "closed its run and will not roll back again)")
            elif fault and open_run and fault.get("run_id") != open_run.get("run_id"):
                self.store.set(fault=self._adopted(open_run))
            catalog = self.store.get("catalog")
            if catalog and catalog["phase"] == "active":
                image = self.monitor.deployment_image("catalog")
                if image and image != self.backend.catalog_image:
                    self.store.set(catalog=None)
                    self.store.event("clear", f"catalog rollout undone outside the console "
                                              f"(catalog on {image})", service="catalog",
                                     fault=CATALOG_ROLLOUT, how="outside the console")

    # ------------------------------------------------------------------ baseline
    def baseline_check(self, record: bool = True) -> dict:
        """What differs from deploy/shop and from no-fault, each with the fix restore would
        apply (None: nothing to do from here)."""
        diffs: list[dict] = []
        open_run = self._open_run()
        if open_run:
            owned = self.backend.owns(open_run)
            diffs.append({"key": "run", "kind": "run", "service": open_run.get("target"),
                          "text": f"{open_run.get('scenario_id')} run {open_run['run_id']} is "
                                  "open" + ("" if owned else " (command line: clear it there)"),
                          "fix": {"kind": "run", "run_id": open_run["run_id"]} if owned else None})
        self.monitor.sources.clear_cache()
        base = self.monitor.baseline
        try:
            objects = self.monitor.sources.shop_objects()
        except SourceDown as exc:
            objects = []
            diffs.append({"key": "unchecked:kubernetes", "kind": "unchecked", "service": None,
                          "text": f"cannot read shop: {exc}", "fix": None})
        deployments = {o["metadata"]["name"]: o for o in objects if o["kind"] == "Deployment"}
        replicasets = [o for o in objects if o["kind"] == "ReplicaSet"]
        for name, want in base["deployments"].items():
            deployment = deployments.get(name)
            if deployment is None:
                if objects:
                    diffs.append({"key": f"missing:{name}", "kind": "missing", "service": name,
                                  "text": f"deployment {name} not found (make shop-up)",
                                  "fix": None})
                continue
            template = deployment["spec"]["template"]
            container = _named_container(template, want["container"])
            if container is None:
                diffs.append({"key": f"missing:{name}:{want['container']}", "kind": "missing",
                              "service": name,
                              "text": f"deployment {name} has no container {want['container']!r}",
                              "fix": None})
                continue
            image = container["image"]
            if image != want["image"]:
                diffs.append({"key": f"version:{name}", "kind": "version", "service": name,
                              "text": f"{name} on {image}, deploy/shop has {want['image']}",
                              "fix": {"kind": "image", "deployment": name,
                                      "container": want["container"], "image": want["image"],
                                      "commit_annotation": self._commit_for(
                                          name, want, replicasets, template)}})
            if name == "order":
                diffs += self._order_env_diffs(name, want, container)
        try:
            live = {o["metadata"]["name"]: o.get("data") or {} for o in
                    self.monitor.sources.kube_json("get", "configmaps", "-n", "shop")["items"]}
            for name, data in base["configmaps"].items():
                service = name.removesuffix("-config")
                if service not in HTTP_SERVICES or name not in live:
                    continue
                for key in sorted(set(data) | set(live[name])):
                    if data.get(key) != live[name].get(key):
                        diffs.append({
                            "key": f"config:{name}:{key}", "kind": "config", "service": service,
                            "text": f"{name} {key}={live[name].get(key)!r}, deploy/shop has "
                                    f"{data.get(key)!r}",
                            "fix": {"kind": "config", "configmap": name, "key": key,
                                    "value": data.get(key), "deployment": service}})
        except SourceDown as exc:
            diffs.append({"key": "unchecked:config", "kind": "unchecked", "service": None,
                          "text": f"cannot read ConfigMaps: {exc}", "fix": None})
        diffs += self._chaos_diffs()
        pods = [o for o in objects if o["kind"] == "Pod"
                and not o["metadata"].get("deletionTimestamp")]
        order_ready = False
        for name in base["deployments"]:
            mine = [p for p in pods if (p["metadata"].get("labels") or {}).get("app") == name]
            ready = sum(_pod_ready(p) for p in mine)
            desired = (deployments.get(name) or {}).get("spec", {}).get("replicas")
            if name == "order":
                order_ready = ready > 0
            if objects and desired is not None and ready < desired:
                diffs.append({"key": f"pods:{name}", "kind": "pods", "service": name,
                              "text": f"{name} {ready}/{desired} pods ready; an admin switch "
                                      "ends by itself once it expires (emergency: "
                                      f"{EMERGENCY.format(name=name)})", "fix": None})
        if order_ready:
            try:
                flags = self.backend.read_flags()
                if (flags or {}).get("receipt_kb", 0) != 0:
                    diffs.append({"key": "flag:order", "kind": "flag", "service": "order",
                                  "text": f"order keeps order bodies in memory ({flags})",
                                  "fix": {"kind": "flag"}})
            except Exception as exc:  # noqa: BLE001
                diffs.append({"key": "unchecked:flag", "kind": "unchecked", "service": "order",
                              "text": f"cannot read order's admin /state: {exc}", "fix": None})
        result = {"checked_at": iso(self.clock()), "clean": not diffs, "differences": diffs,
                  "used": False}
        if record:
            self.store.set(baseline_check=result)
            log.info("baseline check: %s", "clean" if not diffs else
                     "; ".join(d["text"] for d in diffs))
        return result

    @staticmethod
    def _order_env_diffs(name: str, want: dict, container: dict) -> list[dict]:
        expected = (want.get("env") or {}).get("PAYMENT_TIMEOUT_MS")
        live = next(
            (e for e in container.get("env") or [] if e.get("name") == "PAYMENT_TIMEOUT_MS"),
            None,
        )
        if expected is None and live is None:
            return []
        if (expected is not None and live is not None
                and live.get("valueFrom") == expected.get("valueFrom")
                and live.get("value") == expected.get("value")):
            return []
        if expected is None and live is not None:
            if (live.get("valueFrom") is None and "value" in live
                    and str(live.get("value")) == "40"):
                return [{
                    "key": f"env:{name}:PAYMENT_TIMEOUT_MS",
                    "kind": "env",
                    "service": name,
                    "text": (f"{name} container {want['container']} sets "
                             "PAYMENT_TIMEOUT_MS='40', deploy/shop has none"),
                    "fix": {
                        "kind": "env",
                        "deployment": name,
                        "container": want["container"],
                        "name": "PAYMENT_TIMEOUT_MS",
                        "value": "40",
                    },
                }]
            detail = (
                " via valueFrom"
                if live.get("valueFrom") is not None
                else f"={live.get('value')!r}"
            )
            return [{
                "key": f"env:{name}:PAYMENT_TIMEOUT_MS",
                "kind": "env",
                "service": name,
                "text": (f"{name} container {want['container']} sets PAYMENT_TIMEOUT_MS"
                         f"{detail} (not '40' from S8; deploy/shop has none)"),
                "fix": None,
            }]
        return [{
            "key": f"env:{name}:PAYMENT_TIMEOUT_MS",
            "kind": "env",
            "service": name,
            "text": f"{name} container {want['container']} differs on PAYMENT_TIMEOUT_MS",
            "fix": None,
        }]

    def _commit_for(self, name: str, want: dict, replicasets: list[dict],
                    template: dict) -> str | None:
        """The release note the baseline image last had (newest ReplicaSet with it), else the
        current one."""
        matching = [rs for rs in replicasets
                    if any(ref.get("name") == name for ref in rs["metadata"].get(
                        "ownerReferences") or [])
                    and _container(rs["spec"]["template"], want["container"])["image"]
                    == want["image"]]
        if matching:
            newest = max(matching, key=_revision)
            note = (newest["spec"]["template"]["metadata"].get("annotations") or {}).get(
                COMMIT_KEY)
            if note:
                return note
        return (template["metadata"].get("annotations") or {}).get(COMMIT_KEY)

    def _chaos_diffs(self) -> list[dict]:
        sources = self.monitor.sources
        try:
            network = sources.kube_json("get", "networkchaos.chaos-mesh.org", "-n",
                                        "chaos-testing")["items"]
            leftover = sources.kube_json("get", "podnetworkchaos.chaos-mesh.org", "-n",
                                         "shop")["items"]
        except (SourceDown, KeyError, TypeError) as exc:
            return [{"key": "unchecked:chaos", "kind": "unchecked", "service": None,
                     "text": f"cannot read Chaos Mesh objects: {exc}", "fix": None}]
        if network:
            names = [o["metadata"]["name"] for o in network]
            return [{"key": "network", "kind": "network", "service": "payment",
                     "text": f"networkchaos {', '.join(names)} in chaos-testing",
                     "fix": {"kind": "chaos", "names": names}}]
        if leftover:
            return [{"key": "leftover", "kind": "leftover", "service": None,
                     "text": f"{len(leftover)} podnetworkchaos left in shop",
                     "fix": {"kind": "cleanup"}}]
        return []

    def baseline_restore(self) -> dict:
        with self.lock:
            check = self.store.get("baseline_check")
            at = parse_iso((check or {}).get("checked_at"))
            if not check or not at or self.clock() - at > CHECK_VALID_S:
                raise Conflict("check the baseline first (a check is good for 10 min)")
            if check.get("used"):
                raise Conflict("this check was already used for a restore; check again")
            if self._restoring():
                raise Conflict("a baseline restore is already running")
            fault, catalog = self.store.get("fault"), self.store.get("catalog")
            for item in (fault, catalog):
                if item and item["phase"] in BUSY:
                    raise Conflict(f"{item['id']} is {item['phase']}; wait")
            fixable = [d for d in check["differences"] if d.get("fix")]
            self.store.set(baseline_check={**check, "used": True})
            if not fixable:
                return {"started": False, "fixes": [],
                        "left": [d["text"] for d in check["differences"]]}
            self.store.set(restore={"phase": "running", "started_at": iso(self.clock()),
                                    "planned": [d["text"] for d in fixable], "done": [],
                                    "failed": []})
        self.runner(lambda: self._do_restore(fixable))
        return {"started": True, "fixes": [d["text"] for d in fixable],
                "left": [d["text"] for d in check["differences"] if not d.get("fix")]}

    def _do_restore(self, fixable: list[dict]) -> None:
        done: list[str] = []
        failed: list[str] = []
        keys = {d["key"] for d in fixable}
        runs = [d for d in fixable if d["fix"]["kind"] == "run"]
        rest = [d for d in fixable if d["fix"]["kind"] != "run"]
        for diff in runs:
            try:
                done.append(self.backend.restore(diff["fix"]))
                fault = self.store.get("fault") or {"id": "?", "target": diff.get("service")}
                self._cleared(fault, diff["fix"]["run_id"], "baseline restore",
                              f"{fault['id']} cleared by the baseline restore")
            except BaseException as exc:  # noqa: BLE001
                failed.append(f"{diff['text']}: {exc}")
        if runs:  # the clear put some things back already: only what is still different
            rest = [d for d in self.baseline_check(record=False)["differences"]
                    if d.get("fix") and d["key"] in keys and d["fix"]["kind"] != "run"]
        for diff in rest:
            try:
                done.append(self.backend.restore(diff["fix"]))
                if diff["key"] == "version:catalog":
                    self.store.set(catalog=None)
            except BaseException as exc:  # noqa: BLE001
                failed.append(f"{diff['text']}: {exc}")
        phase = "failed" if failed else "done"
        self.store.set(restore={**(self.store.get("restore") or {}), "phase": phase,
                                "finished_at": iso(self.clock()), "done": done,
                                "failed": failed})
        self.store.event("restore", f"baseline restore {phase}: " + "; ".join(
            done + [f"FAILED {f}" for f in failed]) if done or failed else
            f"baseline restore {phase}: nothing left to do")
