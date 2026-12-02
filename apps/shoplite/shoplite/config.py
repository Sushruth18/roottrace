"""Service configuration, read from environment variables only."""

import socket
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ServiceName = Literal["gateway", "auth", "catalog", "order", "payment", "inventory"]

DEFAULT_VERSIONS: dict[str, str] = {
    "gateway": "3.1.0",
    "auth": "1.2.0",
    "catalog": "2.3.0",
    "order": "2.0.1",
    "payment": "1.4.0",
    "inventory": "1.7.0",
}


class Settings(BaseSettings):
    # No env_file: the process environment is the only source.
    model_config = SettingsConfigDict(env_ignore_empty=True, extra="ignore", frozen=True)

    service_name: ServiceName
    service_version: str = ""  # per-service default, see _fill_defaults
    pod_name: str = ""  # hostname when unset
    pod_namespace: str = ""  # Kubernetes namespace; empty outside a cluster
    log_level: str = "INFO"

    bind_host: str = "0.0.0.0"
    port: int = 8000
    admin_port: int = 9000

    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "shoplite"
    db_user: str = ""  # shoplite_<service> when unset
    db_password: SecretStr = SecretStr("")
    db_pool_size: int = Field(5, ge=1)
    db_pool_timeout_ms: int = Field(1000, gt=0)
    inventory_pool_size: int = Field(3, ge=1)

    auth_url: str = "http://auth:8000"
    catalog_url: str = "http://catalog:8000"
    order_url: str = "http://order:8000"
    payment_url: str = "http://payment:8000"
    inventory_url: str = "http://inventory:8000"

    gateway_downstream_timeout_ms: int = Field(2000, gt=0)
    payment_timeout_ms: int = Field(1500, gt=0)
    inventory_timeout_ms: int = Field(500, gt=0)

    state_dir: str = "/var/run/shoplite"

    @model_validator(mode="before")
    @classmethod
    def _fill_defaults(cls, data: dict) -> dict:
        service = data.get("service_name")
        if service in DEFAULT_VERSIONS:
            data.setdefault("service_version", DEFAULT_VERSIONS[service])
            data.setdefault("db_user", f"shoplite_{service}")
        return data

    @model_validator(mode="after")
    def _distinct_ports(self) -> Self:
        if self.port == self.admin_port:
            raise ValueError("PORT and ADMIN_PORT must differ")
        return self

    @property
    def pod(self) -> str:
        return self.pod_name or socket.gethostname()
