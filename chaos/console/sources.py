"""What the console reads: kubectl get (kind-roottrace), Prometheus' HTTP API and RootTrace's
GET /api/incidents. Nothing here writes anything; tests replace `kubectl` and `http_get`.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

CONTEXT = "kind-roottrace"
PROMETHEUS_URL = os.environ.get("RT_PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
API_URL = os.environ.get("RT_API_URL", "http://localhost:8000").rstrip("/")
KUBECTL_TIMEOUT_S = 15
HTTP_TIMEOUT_S = 3

Kubectl = Callable[..., str]  # (*args) -> stdout; raises SourceDown
HttpGet = Callable[[str, dict], tuple[int, Any]]  # (url, params) -> (status, parsed JSON)


class SourceDown(Exception):
    """A store or the cluster did not answer as expected."""


def kubectl_get(*args: str) -> str:
    """Read-only kubectl against the demo cluster. Only `get` is allowed here."""
    if not args or args[0] != "get":
        raise ValueError(f"sources.kubectl_get only reads; refused: kubectl {' '.join(args[:2])}")
    try:
        result = subprocess.run(["kubectl", "--context", CONTEXT, *args], capture_output=True,
                                text=True, check=False, timeout=KUBECTL_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SourceDown(f"kubectl {' '.join(args[:3])}: {type(exc).__name__}") from None
    if result.returncode != 0:
        raise SourceDown(f"kubectl {' '.join(args[:3])} failed: {result.stderr.strip()[:200]}")
    return result.stdout


def http_get_json(url: str, params: dict) -> tuple[int, Any]:
    full = f"{url}?{urllib.parse.urlencode(params)}" if params else url
    try:
        with urllib.request.urlopen(full, timeout=HTTP_TIMEOUT_S) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as exc:
        return exc.code, None


class Sources:
    """The console's reads, with a short cache so that several open pages cost one read."""

    def __init__(self, kubectl: Kubectl = kubectl_get, http_get: HttpGet = http_get_json,
                 prometheus_url: str = PROMETHEUS_URL, api_url: str = API_URL,
                 ttl_s: float = 2.0, clock: Callable[[], float] = time.time):
        self._kubectl = kubectl
        self._http_get = http_get
        self.prometheus_url = prometheus_url
        self.api_url = api_url
        self._ttl = ttl_s
        self._clock = clock
        self._cache: dict[tuple, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def _cached(self, key: tuple, ttl: float, read: Callable[[], Any]) -> Any:
        with self._lock:
            hit = self._cache.get(key)
            if hit and self._clock() - hit[0] < ttl:
                return hit[1]
        value = read()
        with self._lock:
            self._cache[key] = (self._clock(), value)
        return value

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    # ------------------------------------------------------------------ kubectl
    def kubectl(self, *args: str) -> str:
        """For callers that need kubectl's raw text (scripts/alert_profile.py)."""
        try:
            return self._kubectl(*args)
        except SourceDown:
            raise
        except Exception as exc:  # noqa: BLE001 -- a fake or kubectl itself; one kind of failure
            raise SourceDown(str(exc)[:200]) from None

    def kube_json(self, *args: str, ttl: float | None = None) -> Any:
        def read() -> Any:
            out = self.kubectl(*args, "-o", "json")
            return json.loads(out) if out.strip() else None
        return self._cached(("kube", *args), self._ttl if ttl is None else ttl, read)

    def shop_objects(self) -> list[dict]:
        """Deployments, pods and ReplicaSets in shop, in one call."""
        return self.kube_json("get", "deployments,pods,replicasets", "-n", "shop")["items"]

    # ------------------------------------------------------------------ Prometheus
    def _get(self, url: str, params: dict, what: str) -> tuple[int, Any]:
        try:
            return self._http_get(url, params)
        except (OSError, ValueError) as exc:
            raise SourceDown(f"{what} did not answer ({type(exc).__name__})") from None

    def prom(self, path: str, params: dict, ttl: float | None = None) -> Any:
        """The `data` of a Prometheus API answer."""
        def read() -> Any:
            status, body = self._get(self.prometheus_url + path, params, "Prometheus")
            if status != 200 or not isinstance(body, dict) or body.get("status") != "success":
                raise SourceDown(f"Prometheus {path} answered HTTP {status}")
            return body["data"]
        key = ("prom", path, tuple(sorted((k, str(v)) for k, v in params.items())))
        return self._cached(key, self._ttl if ttl is None else ttl, read)

    def prom_raw_get(self, url: str, params: dict) -> tuple[int, Any]:
        """The (status, body) form scripts/alert_profile.py expects."""
        return self._get(url, params, "Prometheus")

    # ------------------------------------------------------------------ RootTrace (read only)
    def roottrace(self, path: str, params: dict | None = None, ttl: float | None = None) -> Any:
        def read() -> Any:
            status, body = self._get(self.api_url + path, params or {}, "RootTrace API")
            if status != 200:
                raise SourceDown(f"RootTrace {path} answered HTTP {status}")
            return body
        key = ("rt", path, tuple(sorted((params or {}).items())))
        return self._cached(key, self._ttl if ttl is None else ttl, read)
