"""Read-only telemetry for RootTrace (SK): Prometheus, Loki, Jaeger, Kubernetes.

Collectors use the TelemetrySource seam, never the clients directly:

    from app.telemetry import get_telemetry_source, TelemetryMissing
    src = get_telemetry_source()          # RT_TELEMETRY_SOURCE: live | bundle:<run_id>
    end = src.now(); start = end - timedelta(minutes=15)
    series = src.prom_query_range(q, start, end, 15)
    if isinstance(series, TelemetryMissing): ...  # mark coverage missing

See app/telemetry/README.md.
"""

from app.telemetry.bundle import (
    Bundle,
    BundleTelemetrySource,
    get_telemetry_source,
    read_bundle,
)
from app.telemetry.errors import TelemetryMissing, TelemetryUnavailable
from app.telemetry.source import (
    LiveTelemetrySource,
    RecordingTelemetrySource,
    TelemetrySource,
    call_key,
)

__all__ = [
    "Bundle",
    "BundleTelemetrySource",
    "LiveTelemetrySource",
    "RecordingTelemetrySource",
    "TelemetryMissing",
    "TelemetrySource",
    "TelemetryUnavailable",
    "call_key",
    "get_telemetry_source",
    "read_bundle",
]
