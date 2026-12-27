"""Constants of the scoring engine.

The candidate-score weights are frozen 2026-12-03, never tuned on test runs.
Blueprint: score(s) = 0.25A + 0.25O + 0.15T + 0.15E + 0.10K + 0.10C - 0.20D
"""

from __future__ import annotations

from datetime import timedelta
from types import MappingProxyType
from typing import Final

# ------------------------------------------------------------------ score weights
# frozen 2026-12-03, never tuned on test runs
W_A: Final = 0.25  # anomaly strength: min(10, max |z|) / 10
W_O: Final = 0.25
W_T: Final = 0.15
W_E: Final = 0.15  # onset earliness: 1 for the earliest onset, 0 at +EARLINESS_SPAN
W_K: Final = 0.10  # 1 if a platform signature is present
W_C: Final = 0.10
W_D: Final = 0.20  # subtracted

# T noise floor: hand-set before the evaluation, frozen 2026-12-03, never tuned on
# test runs. Per (service, operation), added self-time counts only when the incident
# mean exceeds the baseline mean by at least max(MIN_ADDED_MS, MIN_REL * baseline).
# A deliberate deviation from the plain blueprint formula (jitter would otherwise give
# some service T = 1 in a quiet run).
SELF_TIME_MIN_ADDED_MS: Final = 5.0
SELF_TIME_MIN_REL: Final = 0.20

# ------------------------------------------------------------------ window
WINDOW_BEFORE_FIRST_ALERT: Final = timedelta(minutes=15)

# ------------------------------------------------------------------ anomaly / onset
Z_THRESHOLD: Final = 3.0  # |z| must be strictly greater
CONSECUTIVE_POINTS: Final = 2  # one isolated spike never counts
BASELINE: Final = timedelta(minutes=30)  # the 30 min before the window start
MIN_BASELINE_POINTS: Final = 10
GRID_STEP: Final = timedelta(minutes=1)
MAD_SCALE: Final = 1.4826  # MAD -> sigma for normal data
A_CAP: Final = 10.0  # A = min(A_CAP, max |z|) / A_CAP

# Additive eps in the z denominator, per signal, in the signal's own unit.
# PLACEHOLDER: TG to confirm against live baselines before scoring is frozen.
EPS: Final = MappingProxyType(
    {
        "error_ratio_5xx": 0.005,  # ratio (0..1)                    PLACEHOLDER
        "latency_p95": 0.02,  # seconds                              PLACEHOLDER
        "request_rate": 1.0,  # requests per second                  PLACEHOLDER
        "cpu": 0.01,  # cores                                        PLACEHOLDER
        "memory": 5 * 1024 * 1024,  # bytes (5 MiB)                  PLACEHOLDER
    }
)

# ------------------------------------------------------------------ event onsets
# An error event is an onset only when at least EVENT_FOLLOWERS more error events of
# the same service follow within EVENT_FOLLOW_WINDOW (one stray error is not an onset).
EVENT_FOLLOWERS: Final = 3
EVENT_FOLLOW_WINDOW: Final = timedelta(seconds=60)
# A metric onset (grid minute) is refined to the service's own event onset found in
# [metric_onset - REFINE_BEFORE, metric_onset + REFINE_AFTER].
REFINE_BEFORE: Final = timedelta(seconds=120)
REFINE_AFTER: Final = timedelta(seconds=60)

# ------------------------------------------------------------------ traces
MIN_ERROR_TRACES: Final = 5  # fewer error traces: OriginShares.low_sample
MIN_VERSION_SPANS: Final = 5  # entry spans per side before a version verdict

# ------------------------------------------------------------------ platform signatures
# A new pod fails its probes until it is up: such failures are part of a rollout.
PROBE_STARTUP_GRACE: Final = timedelta(minutes=2)

# ------------------------------------------------------------------ later parts
CHANGE_DECAY: Final = timedelta(minutes=5)
CHANGE_PROXIMITY_MAX: Final = timedelta(minutes=30)
EARLINESS_SPAN: Final = timedelta(seconds=180)
