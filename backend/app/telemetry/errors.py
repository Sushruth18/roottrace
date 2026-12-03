"""Errors and the "missing" result shared by the telemetry clients and sources."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

SourceName = Literal["prometheus", "loki", "jaeger", "kubernetes"]
SOURCES: tuple[SourceName, ...] = ("prometheus", "loki", "jaeger", "kubernetes")


class TelemetryUnavailable(Exception):
    """A store could not answer: unreachable, timed out, HTTP error, unparsable reply.

    Raised by the clients. The message names the source, the API path and the reason,
    never a full URL (base URLs or kubeconfigs may carry credentials) and never a token.
    """

    def __init__(self, source: str, reason: str) -> None:
        self.source = source
        self.reason = reason
        super().__init__(f"{source}: {reason}")


class TelemetryMissing(BaseModel):
    """Returned (not raised) by a TelemetrySource when it has no answer for a call.

    Bundle mode: the call was not recorded. Live mode: the store was unavailable.
    Collectors check `isinstance(result, TelemetryMissing)` and mark coverage
    "missing"; an investigation never crashes on it.
    """

    model_config = ConfigDict(frozen=True)

    source: SourceName
    key: str
    reason: str

    def __bool__(self) -> bool:  # `if result:` treats missing like empty
        return False
