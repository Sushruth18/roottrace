"""HTTP clients for calls between services."""

import httpx

from shoplite.config import Settings

DOWNSTREAMS: dict[str, tuple[str, ...]] = {
    "gateway": ("auth", "catalog", "order"),
    "order": ("inventory", "payment"),
}

DEFAULT_TIMEOUT_MS = 2000


class UpstreamError(Exception):
    status_code = 502

    def __init__(self, upstream: str, message: str) -> None:
        super().__init__(message)
        self.upstream = upstream
        self.message = message


class UpstreamTimeout(UpstreamError):
    status_code = 504


class UpstreamUnavailable(UpstreamError):
    status_code = 503


class Upstream:
    def __init__(self, name: str, base_url: str, timeout_ms: int) -> None:
        self.name = name
        self.timeout_ms = timeout_ms
        self.client = httpx.AsyncClient(base_url=base_url, timeout=timeout_ms / 1000)

    async def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        """Send a request. HTTP error statuses are returned, not raised."""
        try:
            return await self.client.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise UpstreamTimeout(
                self.name, f"upstream {self.name} timed out after {self.timeout_ms} ms"
            ) from exc
        except httpx.TransportError as exc:
            raise UpstreamUnavailable(self.name, f"{self.name} service unavailable") from exc

    async def aclose(self) -> None:
        await self.client.aclose()


def timeout_ms_for(settings: Settings, upstream: str) -> int:
    if settings.service_name == "gateway":
        return settings.gateway_downstream_timeout_ms
    if upstream == "payment":
        return settings.payment_timeout_ms
    return DEFAULT_TIMEOUT_MS


def create_upstreams(settings: Settings) -> dict[str, Upstream]:
    return {
        name: Upstream(name, getattr(settings, f"{name}_url"), timeout_ms_for(settings, name))
        for name in DOWNSTREAMS.get(settings.service_name, ())
    }
