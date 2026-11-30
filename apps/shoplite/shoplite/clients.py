"""HTTP clients for calls between services."""

import socket

import httpx

from shoplite.config import Settings

DOWNSTREAMS: dict[str, tuple[str, ...]] = {
    "gateway": ("auth", "catalog", "order"),
    "order": ("inventory", "payment"),
}

# Idle connections are dropped well before the server's 5 s keep-alive closes them.
LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=2.0)


class UpstreamError(Exception):
    status_code = 502

    def __init__(self, upstream: str, message: str, cause: str) -> None:
        super().__init__(message)
        self.upstream = upstream
        self.message = message
        self.cause = cause  # short reason, for logs


class UpstreamTimeout(UpstreamError):
    status_code = 504


class UpstreamUnavailable(UpstreamError):
    status_code = 503


def _connection_cause(exc: BaseException) -> str:
    """Name the OS error buried under httpx's and anyio's wrappers."""
    pending: list[BaseException | None] = [exc]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, ConnectionRefusedError):
            return "connection refused"
        if isinstance(current, ConnectionResetError):
            return "connection reset"
        if isinstance(current, socket.gaierror):
            return "name resolution failed"
        pending += [current.__cause__, current.__context__, *getattr(current, "exceptions", ())]
    return "connection error"


def error_detail(response: httpx.Response) -> str:
    """The reason an upstream gave for an error response."""
    try:
        detail = response.json()["detail"]
    except (ValueError, KeyError, TypeError):
        detail = response.reason_phrase
    return str(detail)[:200]


class Upstream:
    def __init__(self, name: str, base_url: str, timeout_ms: int) -> None:
        self.name = name
        self.timeout_ms = timeout_ms
        self.client = httpx.AsyncClient(
            base_url=base_url, timeout=timeout_ms / 1000, limits=LIMITS
        )

    async def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        """Send a request. HTTP error statuses are returned, not raised."""
        try:
            return await self.client.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise UpstreamTimeout(
                self.name,
                f"upstream {self.name} timed out after {self.timeout_ms} ms",
                f"timed out after {self.timeout_ms} ms",
            ) from exc
        except httpx.TransportError as exc:
            raise UpstreamUnavailable(
                self.name, f"{self.name} service unavailable", _connection_cause(exc)
            ) from exc

    async def aclose(self) -> None:
        await self.client.aclose()


def timeout_ms_for(settings: Settings, upstream: str) -> int:
    if settings.service_name == "gateway":
        return settings.gateway_downstream_timeout_ms
    if upstream == "payment":
        return settings.payment_timeout_ms
    return settings.inventory_timeout_ms


def create_upstreams(settings: Settings) -> dict[str, Upstream]:
    return {
        name: Upstream(name, getattr(settings, f"{name}_url"), timeout_ms_for(settings, name))
        for name in DOWNSTREAMS.get(settings.service_name, ())
    }
