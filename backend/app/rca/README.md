# app/rca — deterministic root-cause scoring (TG)
Ranks candidate services without the LLM; a prior for a human, not a verdict. Pure (no I/O,
no clock, no sleeping), never reads the evaluation tables and answer keys, never raises on
missing data (returns a status or flag), order-independent (sorted inputs, `math.fsum`).
Tests: `cd backend && uv run pytest app/rca/tests` (not in `testpaths` yet).
## Formulas
- z_t = (x_t − median(base)) / (1.4826·MAD(base) + eps); 1-min UTC grid; base = 30 min before
  the window start; None/NaN dropped (a gap breaks a run, never a zero).
- Metric onset: first of 2 adjacent minutes with |z| > 3. A = min(10, max |z|)/10.
- O(s) = share of error traces whose origin is s. T(s) = share of added self-time.
- E = 1 − (onset − earliest)/180 s, floored at 0; 0 without onset. K = 1 on a platform signature.
- C(s) = max exp(−Δt/5 min) over changes 0 ≤ Δt ≤ 30 min before the onset; 0 without onset.
- D(s) = 1 if a direct callee has a strictly earlier onset and a higher O or T.
- score = 0.25A + 0.25O + 0.15T + 0.15E + 0.10K + 0.10C − 0.20D (frozen 2026-12-03, never
  tuned on test runs), 3 decimals; rank by score ↓, onset ↑ (None last), name.

## Thresholds (`config.py`)
| Constant | Value | Why |
|---|---|---|
| eps 5xx ratio / p95 / rate / CPU / memory | 0.005 / 0.02 s / 1 rps / 0.01 cores / 5 MiB | MAD = 0 must not divide by 0 or blow tiny wobbles up. **PLACEHOLDERS** until checked on live baselines |
| Z_THRESHOLD, CONSECUTIVE_POINTS | 3, 2 | blueprint; one spike never counts |
| BASELINE, MIN_BASELINE_POINTS | 30 min, 10 | blueprint baseline; under 10 points MAD is not robust |
| EVENT_FOLLOWERS, EVENT_FOLLOW_WINDOW | 3, 60 s | one stray error is not an onset |
| REFINE_BEFORE / REFINE_AFTER | 120 s / 60 s | grid minute is too coarse; rate[1m] lags the first errors |
| MIN_ERROR_TRACES, MIN_VERSION_SPANS | 5, 5 | below this, flag low_sample / version verdict inconclusive |
| SELF_TIME_MIN_ADDED_MS, SELF_TIME_MIN_REL | 5 ms, 20 % | T noise floor, hand-set before the evaluation |
| PROBE_STARTUP_GRACE | 2 min | a new pod fails its probes until it is up |
| CHANGE_DECAY, CHANGE_PROXIMITY_MAX, EARLINESS_SPAN | 5 min, 30 min, 180 s | blueprint |

## Deliberate deviations from the blueprint
- T is per (service, operation): mean self-time incident − baseline, counted only above
  max(5 ms, 20 % of baseline); an operation new in the incident has baseline 0.
- Edge gap (client − matching server duration) is reported per callee, not in T or the score;
  matched client spans are left out of T. A client timeout with no server child stays in T.
- Medians of the edge gaps and of the added self-time are reported next to the means, for the
  verifier's network check. They are not in T or the score.
- Onset: metric onset refined to the service's own event onset in [−120 s, +60 s]. A series
  that starts in the window (new pods) or lacks a baseline uses the event onset alone;
  all-`no_anomaly` services ignore their error events (background noise).
- K counts only Kubernetes events and pod statuses (experiment-tooling events dropped). A
  probe that fails only within 2 min after a rollout of the same service does not count. Log
  templates are reported as log signatures with an advisory hint, never in K or the score.
- One error origin per trace, from `telemetry.jaeger.error_origin`; a client timeout without a
  callee server span blames the caller (D handles it). Version error rate uses entry spans only.
- D is direct callees only (known limitation): if the middle service has no onset, a deeper
  callee cannot explain the top caller.

## Hints (advisory `Category` values, never scored)
OOMKilled, Evicted → memory_exhaustion · CrashLoopBackOff, probe failed, BackOff restarting,
FailedScheduling, too many open files → pod_failure · ImagePull → deployment_regression ·
connection refused, no such host → dependency_unavailable · invalid/missing config →
config_error · timeout, deadline exceeded → none (a symptom; would bias the model).

## What the Dec 4 collector must build
- `RcaInputs`: services from the topology, `SignalInput` per service × signal (TelemetryMissing
  passed through), adjacency caller → callees, k8s events and pods, log templates.
- `window_start` = first alert − 15 min, with "now" from `src.now()`, never the wall clock.
- Baseline traces from the 30 min before the window; incident traces cut to the window.
- `ChangeRecord`s from ReplicaSets (old/new version, revision, commit; `initial_deploy` True
  for the first ReplicaSet with no older one, None when unknown). rca never reads Kubernetes.
- `ErrorEvent`s from the service's OWN error logs and OWN error spans (`Span.is_error`); never
  attribute a callee's errors to the caller.
- `pack_adapter.to_pack_candidates` gives pack rows plus `notes` (onset source, flags).
