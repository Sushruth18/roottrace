"""Read-only telemetry for RootTrace (SK): Prometheus, Loki, Jaeger, Kubernetes.

Collectors use the TelemetrySource seam, never the clients directly:

    from app.telemetry import get_telemetry_source, TelemetryMissing
    src = get_telemetry_source()          # RT_TELEMETRY_SOURCE: live | bundle:<run_id>
    # An investigation asks everything at once (collect.py): collect_raw(src, window).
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
from app.telemetry.changes import (
    Change,
    ChangeKind,
    to_change_record,
    to_pack_change,
)
from app.telemetry.collect import RawTelemetry, collect_raw, window_for_incident
from app.telemetry.errors import TelemetryMissing, TelemetryUnavailable
from app.telemetry.jaeger import error_origin, self_time, span_path
from app.telemetry.source import (
    LiveTelemetrySource,
    RecordingTelemetrySource,
    TelemetrySource,
    call_key,
)

__all__ = [
    "Bundle",
    "BundleTelemetrySource",
    "Change",
    "ChangeKind",
    "LiveTelemetrySource",
    "RawTelemetry",
    "RecordingTelemetrySource",
    "TelemetryMissing",
    "TelemetrySource",
    "TelemetryUnavailable",
    "call_key",
    "collect_raw",
    "error_origin",
    "get_telemetry_source",
    "read_bundle",
    "self_time",
    "span_path",
    "to_change_record",
    "to_pack_change",
    "window_for_incident",
]
