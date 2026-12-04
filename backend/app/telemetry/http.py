"""GET-only HTTP access for the telemetry clients.

`ReadOnlyHTTP` is the only thing in app/telemetry that talks HTTP. It has exactly one
request method, `get`, and builds every request itself with method "GET": there is no
way to send POST, PUT, PATCH or DELETE through it (tests assert both). Errors become
`TelemetryUnavailable` with the API path only: base URLs can carry credentials and
query strings can be long, so neither goes into an error message.
"""

from __future__ import annotations

import ssl
from collections.abc import Mapping
from typing import Any

import httpx

from app.telemetry.errors import TelemetryUnavailable

Params = Mapping[str, str | int | float]


class ReadOnlyHTTP:
    """A base URL, a timeout and `get()`. Nothing else."""

    def __init__(
        self,
        source: str,
        base_url: str,
        timeout_s: float,
        *,
        headers: Mapping[str, str] | None = None,
        verify: ssl.SSLContext | bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.source = source
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout_s,
            headers=dict(headers or {}),
            verify=verify,
            transport=transport,
            follow_redirects=False,
            trust_env=False,  # no proxy or netrc credentials from the environment
        )

    def get(
        self,
        path: str,
        params: Params | None = None,
        *,
        ok_statuses: tuple[int, ...] = (200,),
        stream: bool = False,
        read_timeout_s: float | None = None,
    ) -> httpx.Response:
        """GET `path`. Statuses outside `ok_statuses` raise TelemetryUnavailable.

        `stream=True` returns before the body is read (the Kubernetes watch): the
        caller iterates it and must close it. `read_timeout_s` replaces the read
        timeout for this one request.
        """
        timeout = self._client.timeout
        if read_timeout_s is not None:
            timeout = httpx.Timeout(timeout.connect, read=read_timeout_s)
        request = self._client.build_request(
            "GET", path, params=dict(params or {}), timeout=timeout
        )
        try:
            response = self._client.send(request, stream=stream)
            if stream and response.status_code not in ok_statuses:
                response.read()  # for the error message
                response.close()
        except httpx.TimeoutException:
            raise TelemetryUnavailable(self.source, f"timeout on GET {path}") from None
        except httpx.HTTPError as exc:
            raise TelemetryUnavailable(
                self.source, f"{type(exc).__name__} on GET {path}"
            ) from None
        if response.status_code not in ok_statuses:
            raise TelemetryUnavailable(
                self.source,
                f"HTTP {response.status_code} on GET {path}: {_short_error(response)}",
                status=response.status_code,
            )
        return response

    def get_json(
        self,
        path: str,
        params: Params | None = None,
        *,
        ok_statuses: tuple[int, ...] = (200,),
    ) -> tuple[int, Any]:
        """GET and parse JSON. Returns (status, body)."""
        response = self.get(path, params, ok_statuses=ok_statuses)
        try:
            return response.status_code, response.json()
        except ValueError:
            raise TelemetryUnavailable(
                self.source, f"GET {path} did not return JSON"
            ) from None

    def close(self) -> None:
        self._client.close()


def _short_error(response: httpx.Response) -> str:
    """The store's own error text, cut short. Prometheus, Loki, Jaeger and the
    Kubernetes API return errors about the query, never credentials."""
    try:
        body = response.json()
    except ValueError:
        text = response.text
    else:
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                err = err.get("message")
            text = str(err or body.get("message") or body)
        else:
            text = str(body)
    return " ".join(text.split())[:200]
