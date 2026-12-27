"""The three Kubernetes requests the executor makes, and no others: get one Deployment,
list ReplicaSets, JSON-patch one Deployment. No create, delete or scale exists here.

The kubeconfig is read the way app/telemetry reads the reader's (token only, so the
admin kubeconfig is refused).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol

import httpx

from app.telemetry.k8s import KubeConfig

FIELD_MANAGER = "roottrace-executor"
_APPS = "/apis/apps/v1/namespaces"
_CORE = "/api/v1/namespaces"


class K8sError(Exception):
    """A request failed. `status` is None when no answer arrived. Never holds a token."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class KubeApi(Protocol):
    def get_deployment(self, namespace: str, name: str) -> dict[str, Any]: ...

    def list_replicasets(self, namespace: str) -> list[dict[str, Any]]: ...

    def patch_deployment(
        self,
        namespace: str,
        name: str,
        operations: list[dict[str, Any]],
        *,
        dry_run: bool,
    ) -> dict[str, Any]: ...

    def get_configmap(self, namespace: str, name: str) -> dict[str, Any]: ...

    def patch_configmap(
        self,
        namespace: str,
        name: str,
        operations: list[dict[str, Any]],
        *,
        dry_run: bool,
    ) -> dict[str, Any]: ...


class ExecutorK8s:
    def __init__(
        self,
        config: KubeConfig,
        timeout_s: float = 10.0,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._http = httpx.Client(
            base_url=config.server,
            timeout=timeout_s,
            headers={"Authorization": f"Bearer {config.token}"},
            verify=config.ssl_context(),
            transport=transport,
            trust_env=False,  # no proxy between the executor and the API server
        )

    @classmethod
    def from_kubeconfig(cls, path: Path, **kw: Any) -> ExecutorK8s:
        return cls(KubeConfig.load(path), **kw)

    def _send(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        try:
            response = self._http.request(method, path, **kw)
        except httpx.HTTPError as exc:
            raise K8sError(f"{method} {path}: {type(exc).__name__}") from None
        try:
            body = response.json()
        except ValueError:
            body = None
        if response.status_code != 200 or not isinstance(body, dict):
            detail = body.get("message", "") if isinstance(body, dict) else ""
            hint = " (run make rbac-tokens)" if response.status_code == 401 else ""
            raise K8sError(
                f"{method} {path}: HTTP {response.status_code} {detail[:300]}{hint}",
                response.status_code,
            )
        return body

    def get_deployment(self, namespace: str, name: str) -> dict[str, Any]:
        return self._send("GET", f"{_APPS}/{namespace}/deployments/{name}")

    def list_replicasets(self, namespace: str) -> list[dict[str, Any]]:
        body = self._send("GET", f"{_APPS}/{namespace}/replicasets")
        return list(body.get("items") or [])

    def patch_deployment(
        self,
        namespace: str,
        name: str,
        operations: list[dict[str, Any]],
        *,
        dry_run: bool,
    ) -> dict[str, Any]:
        params = {"fieldManager": FIELD_MANAGER}
        if dry_run:
            params["dryRun"] = "All"
        return self._send(
            "PATCH",
            f"{_APPS}/{namespace}/deployments/{name}",
            params=params,
            content=json.dumps(operations),
            headers={"Content-Type": "application/json-patch+json"},
        )

    def get_configmap(self, namespace: str, name: str) -> dict[str, Any]:
        return self._send("GET", f"{_CORE}/{namespace}/configmaps/{name}")

    def patch_configmap(
        self,
        namespace: str,
        name: str,
        operations: list[dict[str, Any]],
        *,
        dry_run: bool,
    ) -> dict[str, Any]:
        params = {"fieldManager": FIELD_MANAGER}
        if dry_run:
            params["dryRun"] = "All"
        return self._send(
            "PATCH",
            f"{_CORE}/{namespace}/configmaps/{name}",
            params=params,
            content=json.dumps(operations),
            headers={"Content-Type": "application/json-patch+json"},
        )


class UnavailableKube:
    """Stands in when the kubeconfig cannot be loaded, so the call is still audited."""

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def get_deployment(self, *_: Any, **__: Any) -> dict[str, Any]:
        raise K8sError(self.reason)

    list_replicasets = patch_deployment = get_configmap = patch_configmap = (
        get_deployment
    )
