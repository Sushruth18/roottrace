"""Canonical MS-owned remediation action catalog and parameter validation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal

from app.core import domain

# Deployment/scale targets permitted by deploy/rbac/executor.yaml (excludes postgres).
DEPLOYMENT_ALLOWED_TARGETS: frozenset[str] = frozenset(
    svc for svc in domain.SERVICES if svc != "postgres"
)

# ConfigMap targets and exact ConfigMap names permitted by deploy/rbac/executor.yaml.
CONFIGMAP_NAME_BY_TARGET: Mapping[str, str] = MappingProxyType(
    {
        "catalog": "catalog-config",
        "order": "order-config",
        "payment": "payment-config",
        "inventory": "inventory-config",
    }
)
CONFIGMAP_ALLOWED_TARGETS: frozenset[str] = frozenset(CONFIGMAP_NAME_BY_TARGET)


@dataclass(frozen=True)
class ParamSpec:
    """Validation specification for a single action parameter."""

    name: str
    param_type: type
    required: bool = True
    min_value: int | None = None
    max_value: int | None = None


@dataclass(frozen=True)
class ActionCatalogEntry:
    """Canonical metadata, RBAC target scope, and parameter schema for an action."""

    action_id: str
    description: str
    supported: bool
    allowed_targets: frozenset[str]
    configmap_names: Mapping[str, str]
    params_schema: Mapping[str, ParamSpec]
    default_risk: Literal["low", "medium", "high"]
    k8s_resource: str


ACTION_CATALOG: Mapping[str, ActionCatalogEntry] = MappingProxyType(
    {
        "rollback_deployment": ActionCatalogEntry(
            action_id="rollback_deployment",
            description="Roll back a Deployment to its previous ReplicaSet revision.",
            supported=True,
            allowed_targets=DEPLOYMENT_ALLOWED_TARGETS,
            configmap_names=MappingProxyType({}),
            params_schema=MappingProxyType({}),
            default_risk="low",
            k8s_resource="apps/deployments",
        ),
        "restart_deployment": ActionCatalogEntry(
            action_id="restart_deployment",
            description="Trigger a rolling restart of a Deployment.",
            supported=False,
            allowed_targets=DEPLOYMENT_ALLOWED_TARGETS,
            configmap_names=MappingProxyType({}),
            params_schema=MappingProxyType({}),
            default_risk="medium",
            k8s_resource="apps/deployments",
        ),
        "scale_deployment": ActionCatalogEntry(
            action_id="scale_deployment",
            description="Scale a Deployment to a specified positive replica count.",
            supported=False,
            allowed_targets=DEPLOYMENT_ALLOWED_TARGETS,
            configmap_names=MappingProxyType({}),
            params_schema=MappingProxyType(
                {
                    "replicas": ParamSpec(
                        name="replicas",
                        param_type=int,
                        required=True,
                        min_value=1,
                    )
                }
            ),
            default_risk="medium",
            k8s_resource="apps/deployments/scale",
        ),
        "revert_configmap": ActionCatalogEntry(
            action_id="revert_configmap",
            description="Revert a service ConfigMap to its prior known-good values.",
            supported=False,
            allowed_targets=CONFIGMAP_ALLOWED_TARGETS,
            configmap_names=CONFIGMAP_NAME_BY_TARGET,
            params_schema=MappingProxyType({}),
            default_risk="medium",
            k8s_resource="configmaps",
        ),
    }
)


def get_catalog_entry(action_id: str) -> ActionCatalogEntry | None:
    """Return the catalog entry for ``action_id``, or ``None`` if unknown."""
    return ACTION_CATALOG.get(action_id)


def resolve_configmap_name(target: str) -> str | None:
    """Return the RBAC-permitted ConfigMap name for ``target``, or ``None``."""
    return CONFIGMAP_NAME_BY_TARGET.get(target)


def validate_action_params(
    entry: ActionCatalogEntry, params: Mapping[str, Any] | None
) -> list[str]:
    """Validate ``params`` strictly against ``entry.params_schema`` without coercion."""
    if params is None:
        raw: Mapping[str, Any] = {}
    elif isinstance(params, Mapping):
        raw = params
    else:
        return ["params must be a JSON object"]

    errors: list[str] = []
    unexpected = sorted(set(raw.keys()) - set(entry.params_schema.keys()))
    if unexpected:
        errors.append(f"unexpected parameter(s): {', '.join(unexpected)}")

    for name, spec in entry.params_schema.items():
        if name not in raw:
            if spec.required:
                errors.append(f"missing required parameter {name!r}")
            continue

        value = raw[name]
        if spec.param_type is int:
            if isinstance(value, bool) or not isinstance(value, int):
                errors.append(f"parameter {name!r} must be an integer")
                continue
        elif not isinstance(value, spec.param_type):
            errors.append(
                f"parameter {name!r} must be of type {spec.param_type.__name__}"
            )
            continue

        if spec.min_value is not None and value < spec.min_value:
            errors.append(f"parameter {name!r} must be >= {spec.min_value}")
        if spec.max_value is not None and value > spec.max_value:
            errors.append(f"parameter {name!r} must be <= {spec.max_value}")

    return errors
