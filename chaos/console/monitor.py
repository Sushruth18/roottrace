"""What the page shows, from reads only: per-service health, sparkline series, events and the
demo timeline.

The 5xx ratio and p95 are the alert rules' own expressions (deploy/observability/prometheus/
rules/standard.yaml) without their `> threshold`, and the thresholds are read from there too.
Health per service:
  bad   over an alert threshold, an alert firing, no ready pod, or a container waiting in
        CrashLoopBackOff / ImagePullBackOff / ErrImagePull
  warn  over half a threshold, an alert pending, fewer pods ready than desired, or a restart
        in the last 15 minutes
  ok    none of those, with metrics
  unknown  no metrics (Prometheus down, or no traffic) and nothing else wrong
"""

from __future__ import annotations

import logging
import math
import re
import sys
import time
from pathlib import Path
from typing import Any

import yaml

from .backend import version_of
from .catalog import CATALOG_ROLLOUT
from .sources import SourceDown, Sources
from .state import StateStore, iso, parse_iso

ROOT = Path(__file__).resolve().parents[2]
RULES_FILE = ROOT / "deploy" / "observability" / "prometheus" / "rules" / "standard.yaml"
SHOP_DIR = ROOT / "deploy" / "shop"
sys.path.insert(0, str(ROOT / "scripts"))
import alert_profile

log = logging.getLogger("console")

HTTP_SERVICES = ["gateway", "auth", "catalog", "order", "payment", "inventory"]
SERVICES = [*HTTP_SERVICES, "postgres"]
RPS_EXPR = ('sum by (service_name) (rate(http_server_request_duration_seconds_count'
            '{k8s_namespace_name="shop"}[1m]))')
BAD_WAITING = {"CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull"}
RESTART_WINDOW_S = 15 * 60
WATCH_GAP_S = 90  # polls further apart than this (page closed): what happened between is unknown
SERIES_WINDOW_S = 10 * 60
SERIES_STEP_S = 15
ALERT_LOOKBACK_S = 30 * 60
ALERT_LOOKBACK_MAX_S = 6 * 3600  # for a run that is still open; Prometheus caps the points
ALERT_STEP_S = 5
TIMELINE_KEEP_S = 10 * 60  # a cleared run stays on the timeline this long
HELD_ALERT = ("k8s", "warning")  # (source, severity) that never opens an incident
VERSION_LOOKBACK_S = 2 * 3600  # a rollout older than this is not an event at start-up
INCIDENT_LOOKBACK_S = 2 * 3600
PROFILE_TTL_S = 30
MAX_EVENTS = 30
REVISION_KEY = "deployment.kubernetes.io/revision"
COMMIT_KEY = "roottrace.io/commit"
INCIDENT_ID = re.compile(r"INC-\d{1,12}")


def load_rules(path: Path = RULES_FILE) -> dict[str, dict]:
    """alert name -> {expr (without the comparison), threshold, for}."""
    out = {}
    for group in yaml.safe_load(path.read_text())["groups"]:
        for rule in group["rules"]:
            match = re.fullmatch(r"\s*(.*?)\s*>\s*([0-9.]+)\s*", rule["expr"], re.DOTALL)
            if not match:
                raise ValueError(f"cannot read the threshold of {rule['alert']}")
            out[rule["alert"]] = {"expr": match.group(1), "threshold": float(match.group(2)),
                                  "for": rule.get("for")}
    return out


def load_baseline(shop_dir: Path = SHOP_DIR) -> dict:
    """What deploy/shop says: each Deployment's container image, replicas, and expected
    PAYMENT_TIMEOUT_MS entry, plus the data of each <service>-config ConfigMap."""
    deployments, configmaps = {}, {}
    for path in sorted(shop_dir.glob("*.yaml")):
        for doc in yaml.safe_load_all(path.read_text()):
            if not isinstance(doc, dict):
                continue
            name = (doc.get("metadata") or {}).get("name")
            if doc.get("kind") == "Deployment":
                containers = doc["spec"]["template"]["spec"]["containers"]
                container = next((c for c in containers if c.get("name") == name), containers[0])
                timeout_env = next(
                    (e for e in container.get("env") or []
                     if e.get("name") == "PAYMENT_TIMEOUT_MS"),
                    None,
                )
                deployments[name] = {
                    "container": container["name"],
                    "image": container["image"],
                    "replicas": doc["spec"].get("replicas", 1),
                    "env": ({"PAYMENT_TIMEOUT_MS": {
                        "value": timeout_env.get("value"),
                        "valueFrom": timeout_env.get("valueFrom"),
                    }} if timeout_env is not None else {}),
                }
            elif doc.get("kind") == "ConfigMap" and name.endswith("-config"):
                configmaps[name] = {k: str(v) for k, v in (doc.get("data") or {}).items()}
    return {"deployments": deployments, "configmaps": configmaps}


def _by_service(result: list[dict]) -> dict[str, float]:
    out = {}
    for series in result:
        name = (series.get("metric") or {}).get("service_name")
        try:
            value = float(series["value"][1])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if name and math.isfinite(value):
            out[name] = value
    return out


def _owner(obj: dict) -> str | None:
    return next((ref.get("name") for ref in obj["metadata"].get("ownerReferences") or []
                 if ref.get("kind") == "Deployment"), None)


def _revision(obj: dict) -> int:
    try:
        return int((obj["metadata"].get("annotations") or {}).get(REVISION_KEY) or 0)
    except ValueError:
        return 0


def _named_container(template: dict, name: str) -> dict | None:
    containers = (template.get("spec") or {}).get("containers") or []
    return next((c for c in containers if c.get("name") == name), None)


def _container(template: dict, name: str) -> dict:
    containers = template["spec"]["containers"]
    return _named_container(template, name) or containers[0]


def _pod_ready(pod: dict) -> bool:
    statuses = (pod.get("status") or {}).get("containerStatuses") or []
    return bool(statuses) and all(s.get("ready") for s in statuses)


def _starts(status: dict) -> list[float]:
    """When the container's latest restarts happened, newest first (at most two are known):
    the running instance's start, then the one before it. The very first start is left out."""
    state, last = status.get("state") or {}, status.get("lastState") or {}
    times = [parse_iso((instance or {}).get("startedAt")) for instance in (
        state.get("running") or state.get("terminated"), last.get("terminated"))]
    return [t for t in times if t][:int(status.get("restartCount") or 0)]


def recent_restarts(samples: list[tuple[float, int]], starts: list[float],
                    now: float) -> tuple[int | None, bool]:
    """(restarts in the last 15 min or None if it cannot be told, whether there was one).
    `samples`: (time, restart count) as watched, oldest first, the last one taken now."""
    since = now - RESTART_WINDOW_S
    count = samples[-1][1]
    recent = sum(t > since for t in starts)
    if recent < len(starts):  # the pod names a restart before the window: exact
        return recent, recent > 0
    before = [s for s in samples if s[0] <= since]
    inside = [s for s in samples if s[0] > since]
    at_least = max(0, count - inside[0][1], recent)
    at_most = max(0, count - (before[-1][1] if before else 0))
    watched = bool(before) and inside[0][0] - before[-1][0] <= WATCH_GAP_S
    if watched or at_least >= at_most:
        return at_least, at_least > 0
    return None, at_least > 0


def health(svc: dict, thresholds: dict, http: bool, metrics_ok: bool) -> tuple[str, list[str]]:
    bad: list[str] = []
    warn: list[str] = []
    desired = svc.get("pods_desired") or 0
    if svc["pods_total"] == 0 or svc["pods_ready"] == 0:
        if desired or svc["pods_total"]:
            bad.append("no ready pod")
    elif desired and svc["pods_ready"] < desired:
        warn.append(f"{svc['pods_ready']}/{desired} pods ready")
    for reason in svc.get("waiting") or []:
        (bad if reason in BAD_WAITING else warn).append(reason)
    for alert in svc.get("alerts") or []:
        (bad if alert["state"] == "firing" else warn).append(f"{alert['name']} {alert['state']}")
    have_metrics = False
    if http:
        for key, label, unit in (("error_ratio", "5xx", "ratio"), ("p95_ms", "p95", "ms")):
            value, limit = svc.get(key), thresholds[key]
            if value is None:
                continue
            have_metrics = True
            shown = f"{value * 100:.1f} %" if unit == "ratio" else f"{value:.0f} ms"
            if value > limit:
                bad.append(f"{label} {shown} over the alert threshold")
            elif value > limit / 2:
                warn.append(f"{label} {shown} over half the alert threshold")
    if svc.get("restarts_15m"):
        warn.append(f"{svc['restarts_15m']} restart(s) in 15 min")
    elif svc.get("restarted_15m"):  # there was one, how many is not known
        warn.append("restarted in the last 15 min")
    if bad:
        return "bad", bad + warn
    if warn:
        return "warn", warn
    if http and (not metrics_ok or not have_metrics):
        return "unknown", ["no metrics" if metrics_ok else "Prometheus did not answer"]
    return "ok", []


class Monitor:
    def __init__(self, sources: Sources, store: StateStore, rules: dict | None = None,
                 baseline: dict | None = None, clock=time.time):
        self.sources = sources
        self.store = store
        self.rules = rules or load_rules()
        self.baseline = baseline or load_baseline()
        self.clock = clock
        self._restarts: dict[tuple[str, str], list[tuple[float, int]]] = {}
        self._profile: tuple[float, dict | None] = (-1e18, None)
        self._incident_opened: dict[str, float] = {}
        self._incident_seen: dict[str, float | None] = {}  # None: there before we looked
        self._incidents_read_at = -1e18

    @property
    def thresholds(self) -> dict:
        return {"error_ratio": self.rules["HighErrorRate"]["threshold"],
                "p95_ms": self.rules["LatencyP95High"]["threshold"] * 1000}

    # ------------------------------------------------------------------ status
    def _metrics(self) -> tuple[dict | None, str | None]:
        try:
            query = lambda expr: _by_service(
                self.sources.prom("/api/v1/query", {"query": expr})["result"])
            rps = query(RPS_EXPR)
            errors = query(self.rules["HighErrorRate"]["expr"])
            p95 = {k: v * 1000 for k, v in query(self.rules["LatencyP95High"]["expr"]).items()}
        except SourceDown as exc:
            return None, str(exc)
        return {"rps": rps, "error_ratio": errors, "p95_ms": p95}, None

    def _alerts(self) -> tuple[list[dict], str | None]:
        try:
            data = self.sources.prom("/api/v1/alerts", {})
        except SourceDown as exc:
            return [], str(exc)
        alerts = []
        for alert in data.get("alerts") or []:
            labels = alert.get("labels") or {}
            alerts.append({"name": labels.get("alertname"), "service": labels.get("service_name"),
                           "state": alert.get("state"), "severity": labels.get("severity"),
                           "active_at": alert.get("activeAt")})
        return alerts, None

    def alert_profile(self) -> dict | None:
        at, value = self._profile
        if self.clock() - at < PROFILE_TTL_S:
            return value
        try:
            state = alert_profile.read_state(self.sources.kubectl, self.sources.prom_raw_get,
                                             self.sources.prometheus_url)
            value = {"annotation": state.annotation, "loaded": state.profile}
        except Exception as exc:  # noqa: BLE001 -- shown as unknown, never fatal
            value = {"annotation": None, "loaded": None, "error": str(exc)[:160]}
        self._profile = (self.clock(), value)
        return value

    def _restarts_15m(self, pods: list[dict], now: float) -> tuple[int | None, bool]:
        """Restarts of these pods in the last 15 min: (number, or None if a pod's cannot be
        told; whether there was one)."""
        counts, any_recent = [], False
        for pod in pods:
            created = parse_iso(pod["metadata"].get("creationTimestamp"))
            for status in (pod.get("status") or {}).get("containerStatuses") or []:
                samples = self._restarts.setdefault((pod["metadata"]["name"], status["name"]),
                                                    [(created, 0)] if created else [])
                samples.append((now, int(status.get("restartCount") or 0)))
                while len(samples) > 1 and samples[1][0] <= now - RESTART_WINDOW_S:
                    samples.pop(0)
                count, recent = recent_restarts(samples, _starts(status), now)
                counts.append(count)
                any_recent = any_recent or recent
        return (None if None in counts else sum(counts)), any_recent

    def _forget_pods(self, names: set[str]) -> None:
        for key in [k for k in self._restarts if k[0] not in names]:
            del self._restarts[key]

    def status(self) -> dict:
        now = self.clock()
        sources: dict[str, str] = {}
        try:
            objects = self.sources.shop_objects()
            sources["kubernetes"] = "ok"
        except SourceDown as exc:
            objects, sources["kubernetes"] = [], f"down: {exc}"
        metrics, problem = self._metrics()
        sources["prometheus"] = "ok" if metrics else f"down: {problem}"
        alerts, _ = self._alerts() if metrics else ([], None)
        if objects:
            self.track_versions(objects)
        deployments = {o["metadata"]["name"]: o for o in objects if o["kind"] == "Deployment"}
        pods = [o for o in objects if o["kind"] == "Pod"
                and not o["metadata"].get("deletionTimestamp")]
        self._forget_pods({p["metadata"]["name"] for p in pods})
        services = []
        for name in SERVICES:
            http = name in HTTP_SERVICES
            deployment = deployments.get(name)
            mine = [p for p in pods if (p["metadata"].get("labels") or {}).get("app") == name]
            svc: dict[str, Any] = {"name": name, "version": None, "image": None, "commit": None,
                                   "revision": None, "pods_desired": None}
            if deployment:
                template = deployment["spec"]["template"]
                image = _container(template, name)["image"]
                svc.update(version=version_of(image), image=image, revision=_revision(deployment),
                           commit=(template["metadata"].get("annotations") or {}).get(COMMIT_KEY),
                           pods_desired=deployment["spec"].get("replicas", 1))
            waiting = sorted({((s.get("state") or {}).get("waiting") or {}).get("reason")
                              for p in mine for s in (p.get("status") or {}).get(
                                  "containerStatuses") or []} - {None})
            restarts, restarted = self._restarts_15m(mine, now)
            svc.update(pods_ready=sum(_pod_ready(p) for p in mine), pods_total=len(mine),
                       waiting=waiting, restarts_15m=restarts, restarted_15m=restarted,
                       alerts=[{"name": a["name"], "state": a["state"]}
                               for a in alerts if a["service"] == name])
            if http:
                rps = (metrics or {}).get("rps", {}).get(name)
                errors = (metrics or {}).get("error_ratio", {}).get(name)
                if errors is None and rps:
                    errors = 0.0  # no 5xx series at all
                svc.update(rps=rps, error_ratio=errors,
                           p95_ms=(metrics or {}).get("p95_ms", {}).get(name))
            svc["health"], svc["reasons"] = health(svc, self.thresholds, http, bool(metrics))
            services.append(svc)
        try:
            loadgen = self.sources.kube_json("get", "deployment", "loadgen", "-n", "loadgen")
            loadgen_info = {"replicas": loadgen["spec"].get("replicas", 0),
                            "ready": (loadgen.get("status") or {}).get("readyReplicas", 0)}
        except (SourceDown, KeyError, TypeError):
            loadgen_info = {"replicas": None, "ready": None}
        loadgen_info["rps"] = (metrics or {}).get("rps", {}).get("gateway")
        return {"at": iso(now), "services": services, "loadgen": loadgen_info,
                "alerts": alerts, "firing_alerts": sum(a["state"] == "firing" for a in alerts),
                "alert_profile": self.alert_profile(), "thresholds": self.thresholds,
                "sources": sources}

    def deployment_image(self, name: str) -> str | None:
        try:
            objects = self.sources.shop_objects()
        except SourceDown:
            return None
        for obj in objects:
            if obj["kind"] == "Deployment" and obj["metadata"]["name"] == name:
                return _container(obj["spec"]["template"], name)["image"]
        return None

    # ------------------------------------------------------------------ versions
    def track_versions(self, objects: list[dict]) -> None:
        """A version event when a deployment's revision changes (ReplicaSets are reused by a
        rollback, so their creation time cannot tell). At first sight, the latest rollout is
        an event at the time its Progressing condition was last updated, if recent."""
        now = self.clock()
        seen = self.store.get("versions") or {}
        replicasets = [o for o in objects if o["kind"] == "ReplicaSet"]
        changed = False
        for deployment in (o for o in objects if o["kind"] == "Deployment"):
            name = deployment["metadata"]["name"]
            revision = _revision(deployment)
            version = version_of(_container(deployment["spec"]["template"], name)["image"])
            previous = seen.get(name)
            if previous and previous["revision"] == revision:
                continue
            owned = {_revision(rs): rs for rs in replicasets if _owner(rs) == name}
            if previous is None:
                earlier = [r for r in owned if r < revision]
                progressing = next((c for c in (deployment.get("status") or {}).get(
                    "conditions") or [] if c.get("type") == "Progressing"), {})
                at = parse_iso(progressing.get("lastUpdateTime"))
                if earlier and at and now - at <= VERSION_LOOKBACK_S:
                    before = owned[max(earlier)]
                    old = version_of(_container(before["spec"]["template"], name)["image"])
                    self._version_event(name, old, version, revision, at, rollback=False)
            else:
                # A ReplicaSet older than our first sight of the previous revision was there
                # before it: an earlier one came back (a rollback reuses its ReplicaSet).
                current = owned.get(revision)
                created = parse_iso((current or {}).get("metadata", {}).get("creationTimestamp"))
                reused = bool(created and previous.get("seen_at") and created < previous["seen_at"])
                self._version_event(name, previous["version"], version, revision, now,
                                    rollback=reused and previous["version"] != version)
            seen[name] = {"revision": revision, "version": version, "seen_at": now}
            changed = True
        if changed:
            self.store.set(versions=seen)

    def _version_event(self, name: str, old: str, new: str, revision: int, at: float,
                       rollback: bool) -> None:
        if old == new:
            text = f"{name} rolled out again on {new} (revision {revision})"
        else:
            text = f"{name} {old} → {new} (revision {revision})"
            if rollback:
                text += ": an earlier ReplicaSet came back (rollback)"
        self.store.event("version", text, service=name, at=at, revision=revision,
                         version_from=old, version_to=new, rollback=rollback)

    # ------------------------------------------------------------------ series
    def series(self, service: str | None) -> dict:
        end = int(self.clock()) // SERIES_STEP_S * SERIES_STEP_S
        start = end - SERIES_WINDOW_S
        stamps = list(range(start, end + 1, SERIES_STEP_S))
        wanted = [service] if service else HTTP_SERVICES
        out = {name: {"rps": [None] * len(stamps), "error_ratio": [None] * len(stamps),
                      "p95_ms": [None] * len(stamps)} for name in wanted}
        index = {t: i for i, t in enumerate(stamps)}
        for key, expr, scale in (("rps", RPS_EXPR, 1),
                                 ("error_ratio", self.rules["HighErrorRate"]["expr"], 1),
                                 ("p95_ms", self.rules["LatencyP95High"]["expr"], 1000)):
            result = self.sources.prom("/api/v1/query_range", {
                "query": expr, "start": start, "end": end, "step": SERIES_STEP_S})["result"]
            for series in result:
                name = (series.get("metric") or {}).get("service_name")
                if name not in out:
                    continue
                for t, value in series.get("values") or []:
                    i = index.get(int(float(t)))
                    v = float(value)
                    if i is not None and math.isfinite(v):
                        out[name][key][i] = round(v * scale, 4)
        for values in out.values():  # traffic but no 5xx series: 0 %
            values["error_ratio"] = [0.0 if e is None and r else e
                                     for e, r in zip(values["error_ratio"], values["rps"],
                                                     strict=True)]
        return {"start": iso(start), "end": iso(end), "step_s": SERIES_STEP_S,
                "t": [iso(t) for t in stamps], "services": out}

    # ------------------------------------------------------------------ events
    def alert_events(self, run_start: float | None = None) -> tuple[list[dict], bool]:
        """Alerts of the last 30 min, or since shortly before `run_start` if that is longer."""
        end = int(self.clock()) // ALERT_STEP_S * ALERT_STEP_S
        start = end - ALERT_LOOKBACK_S
        if run_start:
            early = int(run_start - 60) // ALERT_STEP_S * ALERT_STEP_S
            start = max(min(start, early), end - ALERT_LOOKBACK_MAX_S)
        try:
            result = self.sources.prom("/api/v1/query_range", {
                "query": 'ALERTS{alertstate="firing"}', "start": start, "end": end,
                "step": ALERT_STEP_S})["result"]
        except SourceDown:
            return [], False
        gap = 3 * ALERT_STEP_S
        events = []
        for series in result:
            labels = series.get("metric") or {}
            name, service = labels.get("alertname", "?"), labels.get("service_name")
            times = sorted(float(t) for t, _ in series.get("values") or [])
            if not times:
                continue
            first = previous = times[0]
            for t in [*times[1:], None]:
                if t is not None and t - previous <= gap:
                    previous = t
                    continue
                if first > start + gap:  # began inside the window, not before it
                    events.append({"at": iso(first), "kind": "alert_firing", "service": service,
                                   "text": f"{name} firing on {service or '-'}", "alert": name})
                if previous < end - gap:
                    events.append({"at": iso(previous + ALERT_STEP_S), "kind": "alert_resolved",
                                   "service": service, "alert": name,
                                   "text": f"{name} resolved on {service or '-'}"})
                if t is not None:
                    first = previous = t
        return events, True

    def _opened_at(self, ident: str) -> float | None:
        """When Hypocenter created the incident. The API has no such field (and the audit log
        no such entry), but an incident is created on receiving its first alert that can open
        one. A k8s warning cannot: it is held, and joins an incident that opens later, so it
        may have been received long before."""
        if ident not in self._incident_opened:
            try:
                alerts = self.sources.roottrace(f"/api/incidents/{ident}", ttl=60)["alerts"]
                received = [parse_iso(a.get("received_at")) for a in alerts
                            if (a.get("source"), a.get("severity")) != HELD_ALERT]
                self._incident_opened[ident] = min(r for r in received if r)
            except (SourceDown, AttributeError, KeyError, TypeError, ValueError):
                return None  # try again next time
        return self._incident_opened[ident]

    def incident_events(self) -> tuple[list[dict], bool]:
        """Hypocenter's incidents (GET /api/incidents; read only). `time` says what `at` is:
        opened, first_seen (by this console, when the API does not tell) or first_alert."""
        now = self.clock()
        try:
            items = self.sources.roottrace("/api/incidents", {"limit": 20}, ttl=4)
        except SourceDown:
            return [], False
        if not isinstance(items, list):
            return [], False
        watching = now - self._incidents_read_at <= WATCH_GAP_S
        self._incidents_read_at = now
        # Look up recent incidents, and any that may belong to the run on the timeline.
        injections = [parse_iso(e["at"]) for e in self.store.get("events") or []
                      if e["kind"] == "inject"]
        oldest = max(injections, default=now) - INCIDENT_LOOKBACK_S
        events = []
        for incident in items:
            if not isinstance(incident, dict) or not INCIDENT_ID.fullmatch(
                    str(incident.get("id"))):
                continue
            ident = incident["id"]
            seen = self._incident_seen.setdefault(ident, now if watching else None)
            first_alert = parse_iso(incident.get("first_alert_at"))
            opened = (self._opened_at(ident) if first_alert is None or first_alert >= oldest
                      else None)
            what = (f"{incident.get('title') or ''} "
                    f"({incident.get('alert_count', 0)} alert(s))")
            if opened:
                at, time_is, text = opened, "opened", f"Hypocenter opened {ident}: {what}"
            elif seen:
                at, time_is = seen, "first_seen"
                text = f"{ident} first seen by the console: {what}"
            elif first_alert:
                at, time_is = first_alert, "first_alert"
                text = f"first alert of Hypocenter's {ident}: {what}"
            else:
                continue
            services = incident.get("services") or []
            events.append({
                "at": iso(at), "time": time_is, "kind": "incident", "text": text,
                "service": services[0] if services else None,
                "incident_id": ident, "status": incident.get("status")})
        return events, True

    def events(self) -> dict:
        try:
            self.track_versions(self.sources.shop_objects())
        except SourceDown:
            pass
        own = self.store.get("events") or []
        fault, now = self.store.get("fault"), self.clock()
        shown = timeline(own, fault, now) or {}
        alerts, prometheus_ok = self.alert_events(parse_iso(shown.get("injected_at")))
        incidents, roottrace_ok = self.incident_events()
        everything = sorted([*own, *alerts, *incidents], key=lambda e: e["at"], reverse=True)
        return {"events": everything[:MAX_EVENTS],
                "timeline": timeline(everything, fault, now),
                "sources": {"prometheus": "ok" if prometheus_ok else "down",
                            "roottrace": "ok" if roottrace_ok else "unreachable"}}


def timeline(events: list[dict], fault: dict | None, now: float) -> dict | None:
    """The demo strip: (catalog rollout ->) injected -> first alert firing -> RootTrace
    incident opened (-> cleared), from the active `fault`, else the latest injection. An
    injection becomes an event only once its rollout is complete; `fault` is there from the
    click, with injected_at None until the change is made. None (the page's "Inject a fault
    to start") without a run, or once no fault is active and the last one was cleared more
    than TIMELINE_KEEP_S ago."""
    def at(event: dict | None) -> float | None:
        return parse_iso(event["at"]) if event else None

    injections = [e for e in events if e["kind"] == "inject" and e.get("fault") != CATALOG_ROLLOUT]
    start = max(injections, key=lambda e: e["at"], default=None)
    if fault and (start is None or start.get("run_id") != fault.get("run_id")):
        start = {"at": fault.get("injected_at"), "fault": fault["id"],
                 "run_id": fault.get("run_id")}
    if start is None:
        return None
    t0 = at(start)
    catalog_by = t0 or parse_iso((fault or {}).get("started_at"))

    def first(kind: str, **match: Any) -> dict | None:
        found = [e for e in events if e["kind"] == kind and t0 and at(e) >= t0
                 and all(e.get(k) == v for k, v in match.items())]
        return min(found, key=lambda e: e["at"]) if found else None

    alert = first("alert_firing")
    incidents = [e for e in (first("incident", time="opened"),
                             first("incident", time="first_seen")) if e]
    incident = min(incidents, key=lambda e: e["at"], default=None)
    cleared = first("clear", fault=start.get("fault"))
    if not fault and cleared and now - at(cleared) > TIMELINE_KEEP_S:
        return None
    catalogs = [e for e in events if e["kind"] == "inject" and e.get("fault") == CATALOG_ROLLOUT
                and catalog_by and catalog_by - 1800 <= at(e) <= catalog_by]
    catalog = max(catalogs, key=lambda e: e["at"]) if catalogs else None

    def gap(a: dict | None, b: dict | None) -> int | None:
        """Seconds from a to b; None if either is missing or b came first."""
        start_at, end_at = at(a), at(b)
        return (round(end_at - start_at) if start_at and end_at and end_at >= start_at
                else None)

    return {
        "fault": start.get("fault"), "run_id": start.get("run_id"),
        "catalog_at": catalog["at"] if catalog else None,
        "injected_at": start["at"],
        "first_alert_at": alert["at"] if alert else None,
        "first_alert": alert["text"] if alert else None,
        "incident_opened_at": incident["at"] if incident else None,
        "incident_id": incident.get("incident_id") if incident else None,
        "incident_first_seen": bool(incident) and incident["time"] == "first_seen",
        "cleared_at": cleared["at"] if cleared else None,
        "cleared_how": cleared.get("how") if cleared else None,
        "seconds": {"catalog_to_inject": gap(catalog, start),
                    "inject_to_alert": gap(start, alert),
                    "alert_to_incident": gap(alert, incident),
                    "inject_to_incident": gap(start, incident),
                    "incident_to_clear": gap(incident, cleared)},
    }
