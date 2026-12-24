# app/telemetry (SK)

Read-only access to Prometheus, Loki, Jaeger and Kubernetes, behind one seam (`TelemetrySource`)
that is either **live** (HTTP APIs, plus RootTrace's `change_events` table) or a **frozen bundle**,
so evaluation runs exactly the product's
code path. Collectors (TG's `rca/`, the `pack_inputs` collectors) use the seam, never the clients.

```python
from datetime import timedelta
from app.telemetry import TelemetryMissing, get_telemetry_source

src = get_telemetry_source()  # RT_TELEMETRY_SOURCE: live | bundle:<run_id>
end = src.now()  # never datetime.now(): bundle mode answers the bundle's end
start = end - timedelta(minutes=15)
series = src.prom_query_range(q, start, end, 15)
if isinstance(series, TelemetryMissing):  # same in both modes; never an exception
    coverage["metrics"] = "missing"
```

## Clients: what they return

All results are frozen Pydantic models (`models.py`), datetimes timezone-aware UTC, lists sorted.
Every request is a GET through `http.ReadOnlyHTTP`, which has no other method. Failures raise
`TelemetryUnavailable(source, reason)`; the reason names the API path, never a URL with
credentials, a query or a token. Each client has `health()` -> `available | unreachable`.

| Client | Methods | Returns |
|---|---|---|
| `prometheus.PrometheusClient` | `query(promql, at)`, `query_range(promql, start, end, step_s)` | `list[Series]`: `labels`, `points[(at, value)]`; NaN/±Inf dropped and counted in `dropped_non_finite` (histogram_quantile gives NaN with no traffic) |
| | `alerts()` | `list[Alert]`: `name, labels, annotations, state, active_at, value` (`active_at` = pending since; fires at `active_at + for`) |
| | `rules()` | `list[Rule]` for the health panel |
| `loki.LokiClient` | `query_range(logql, start, end, limit, direction)` | `list[LogEntry]`: `ts, labels` (index labels + structured metadata), `line`; oldest first; `limit` ≤ 5000 |
| | `metric_range(logql, start, end, step_s)` | `list[Series]` for `count_over_time` etc. |
| | `parse_shoplite_line(line)` | `ShopLiteLine`: `ts, level, service, version, pod, message, trace_id, span_id, extras` or None |
| `jaeger.JaegerClient` | `services()` | sorted names, Jaeger's own `jaeger` removed |
| | `find_traces(service, start, end, limit, attributes, min_duration_ms)` | `list[Trace]` (whole traces), `attributes={"error": "true"}` for failed ones; more matches than `limit`: the most recent, not the longest |
| | `get_trace(trace_id)`, `dependencies(end, lookback)` | `Trace` or None; `list[Dependency(parent, child, call_count)]` |
| | `self_time(trace)`, `error_origin(trace)`, `span_path(trace, "error"/"slow")` (also exported from `app.telemetry`) | span_id -> ms; deepest error span without error children; `list[PathStep]` = `pack_inputs.SpanStep` fields |
| `k8s.K8sClient` | `pods()`, `events(since)`, `deployments()`, `replicasets()`, `configmaps()`, `pod_logs(pod, container, previous=True, tail)` | `Pod` (container ready, restart count, state, last termination reason and exit code), `EventList(events, dropped)`, `Deployment`, `ReplicaSet` (owner, revision, image, commit annotation, created), `ConfigMap` (data; `kube-root-ca.crt` left out), `PodLogs` |

`K8sClient.list_raw(resource, namespace)` and `K8sClient.watch(resource, namespace, resource_version,
timeout_s=, stop=)` serve the change watcher (deployments, replicasets, configmaps, pods, events). A
watch is a streaming GET (`?watch=1&allowWatchBookmarks=true&timeoutSeconds=`): it reconnects with
backoff, lists again after 410 Gone (yielding `RELIST`), and raises on 401/403.

A `Span` has `trace_id, span_id, parent_span_id, service, name, kind, start, end, duration_ms, status
(ok|error|unset), status_message`, a small attribute subset (`http.route`, `http.request.method`,
`http.response.status_code` as int, `error.type`, `server.address`, `db.system.name`,
`service.version`, `k8s.pod.name`) and exception events (type and message, never the stack trace).
`span.is_error` is status error or HTTP 5xx.

**Kubernetes** is read with `secrets/roottrace-reader.kubeconfig` (`make rbac-up`, `docs/rbac.md`). The
loader accepts bearer-token kubeconfigs only and refuses client certificates, exec and auth plugins.
Events about the experiment tooling (involvedObject API group `chaos-mesh.org`, reporting component or
source `chaos-mesh`, namespace `chaos-testing`) are dropped before anything sees them; only their count
is kept (`EventList.dropped`). Merge events by `(reason, kind, name)` with `k8s.merge_events()`.

**Topology** (`topology.py`): `src.topology(start, end)` gives Jaeger's dependency graph for the window
when it has one, else the static `topology.yaml` (blueprint), and says which (`source`, `note`). Jaeger
never has the database edges, so union with the static postgres edges if you need them.

## The seam (`source.py`, `bundle.py`)

| Class | |
|---|---|
| `TelemetrySource` | Protocol: `mode`, `now()`, `health()`, `prom_query`, `prom_query_range`, `prom_alerts`, `loki_query_range`, `loki_metric_range`, `jaeger_services`, `jaeger_find_traces`, `jaeger_get_trace`, `jaeger_dependencies`, `k8s_pods`, `k8s_events`, `k8s_deployments`, `k8s_replicasets`, `k8s_configmaps`, `k8s_pod_logs`, `changes`, `topology` |
| `LiveTelemetrySource` | the four clients and the change store; a `TelemetryUnavailable` becomes `TelemetryMissing`; a missing or expired kubeconfig only makes Kubernetes missing |
| `RecordingTelemetrySource` | wraps a live source, records every call under `call_key()`, `write_bundle(path, run_id, start, end, changes=)` |
| `BundleTelemetrySource` | `window()` is the captured window and `now()` its end; answers from `<RT_BUNDLE_DIR>/<run_id>.json.gz`; no network; an unrecorded call returns `TelemetryMissing("not recorded in bundle <run_id>")`; a call that was missing at recording time replays as the same missing |
| `get_telemetry_source(settings)` | picks one from `RT_TELEMETRY_SOURCE`; opens only the one bundle file, never anything under ground truth |

`call_key()` = method + query with whitespace collapsed + parameters, times truncated to the second.
Replay therefore needs **the same calls with the same windows**: derive every window from `src.now()`
or from the incident's alert times, never from the wall clock. `k8s_events(since)` replays any `since`
at or after the recorded one.

The bundle (version 1) holds telemetry only (`run_id, window, alerts, prometheus, loki, loki_metrics,
jaeger{services, traces, find, not_found, dependencies}, k8s{...}, changes, missing, meta`); unknown
keys are refused, and there is no field for ground truth or scenario names. `changes[]` holds `Change`
objects, recorded by calling `changes()` (or passed to `write_bundle(changes=)`).

## Collecting for an investigation (`collect.py`): for TG and MS

**The rule: call `collect_raw(src, window_for_incident(...))` live, `collect_raw(src, src.window())`
in replay.** Do not write your own queries: a bundle answers only identical calls.

```python
from app.telemetry import collect_raw, get_telemetry_source, window_for_incident

src = get_telemetry_source()
if src.mode == "bundle":
    window = src.window()  # never the wall clock
else:
    window = window_for_incident(first_alert_at, src.now())  # first alert's starts_at
raw = collect_raw(src, window)
```

`window_for_incident` is first alert minus `WINDOW_LOOKBACK` (45 minutes = `INCIDENT_LOOKBACK` 15
+ `BASELINE_LOOKBACK` 30), cut to the minute, to `end`, cut to the second. Metric and alert series,
error counts and the Jaeger dependencies stop at the window's last whole minute; error log lines,
the version split and changes go to its exact end, and the error and slow trace searches to 15 s
before it. The extra 30 minutes are the scorer's
baseline (metrics, logs, and the "Baseline traces" below). Bundles with a shorter window (captured
15 minutes before their first alert) replay unchanged, with the "short baseline" gap. Pass the
incident's earliest `alerts.starts_at`. Capture takes the earliest **Prometheus** alert
(`ALERTS_FOR_STATE`), so when a platform alert (source `k8s`) came first, a live window starts a
little earlier than the bundle's. Replay collects the same data either way: it uses `src.window()`.
A bundle's `alerts` are Prometheus' only; platform alerts are not in it. But when a replayed
investigation's earliest alert is a platform alert from an earlier minute, the bundle does not reach
45 minutes before it: `choose_baseline` then starts scoring 5 minutes before that alert (or just
before a change), not 15, so a replay can score differently from the live run, with no gap saying so.

`RawTelemetry` (frozen, JSON via `to_json()`, same order every time, `digest()`):

| Field | Content |
|---|---|
| `collector_version`, `window`, `health` | |
| `alerts`, `alert_series`, `alert_for_state` | alerts now; `ALERTS` and `ALERTS_FOR_STATE` over the window (15 s steps) |
| `metrics[signal][service]` | `request_rate`, `error_ratio_5xx`, `latency_p95` (seconds): `list[Series]`, 1 minute steps |
| `unavailable[signal]` | `cpu`, `memory`: nothing exports them |
| `requests_by_version[service]`, `version_split[service]` | `increase` over the whole window; the split (`requests`, `error_ratio` by `service_version`) only for services with more than one version |
| `error_logs[service]`, `error_counts[service]` | up to 500 ERROR/CRITICAL lines, oldest first; lines per minute (`list[Point]`) |
| `jaeger_services`, `traces`, `error_trace_ids[service]`, `slow_trace_ids` | whole traces, each once (`traces_by_id()`); 20 error traces through gateway, 10 per other service; the 10 longest among duration tiers 2000/800/250/100 ms (these searches end 15 s before the window's end); and the baseline traces below, which are in `traces` only |
| `topology` | Jaeger dependencies, or `source="static"` with the reason in `note` |
| `pods`, `events`, `events_dropped`, `deployments`, `replicasets`, `configmaps` | events since the window start; objects as they were when asked |
| `changes` | `list[Change]`, window start minus 30 minutes to window end (75 minutes before the first alert; the pack keeps those from 30 minutes before it) |
| `gaps` | `[(field, source, key, reason)]`: what could not be answered. An empty field with no gap means "nothing there" |

Dicts keyed by service have all seven services. Two things to expect: an error trace can exist with no
incident (a retried timeout, a client's 4xx), and there is no data before the window start.

### Baseline traces

The error and slow searches return the most recent matches, so almost none of their traces are from
before the incident. The scorer's added self-time needs some, so `collect_raw` searches the
**baseline period** on its own: `[window.start, window.start + BASELINE_LOOKBACK)`, which for a
`window_for_incident` window is everything before first alert - `INCIDENT_LOOKBACK` (cut to the
minute, the same instant as `choose_baseline`'s scoring start). The period is cut into three
10-minute slices, searched one by one.

| Constant (`collect.py`) | Value | |
|---|---|---|
| `BASELINE_SLICES`, `BASELINE_SLICE` | 3, 10 minutes | equal parts of the baseline period |
| `BASELINE_TRACES_PER_SERVICE` | 20 | per service over all slices |
| `BASELINE_SLICE_DEPTHS` | (7, 7, 6), oldest first | one search per service and slice, no filter, this search depth; so also the most kept |
| `BASELINE_MIN_TRACES` | 5 | fewer kept in total is a gap; equals `MIN_BASELINE_TRACES` in `ai/rca_adapter.py` (tested) |

- Only for windows of at least `WINDOW_LOOKBACK` (45 minutes). A shorter window asks nothing new, so
  bundles captured with one replay to the same digest and `COLLECTOR_VERSION` stays "1". A bundle of
  45 minutes or more recorded *without* these searches would replay with "not recorded" gaps.
- A trace with any error span (status error or HTTP 5xx) is dropped, not replaced: with errors
  among a search's matches, fewer are kept. Jaeger's search has no "not error" filter.
- Each search ends 15 s before its slice does, so a slice's traces are over before the next part.
- The traces go into `traces` in the usual form (same span attributes). They are in neither
  `error_trace_ids` nor `slow_trace_ids`, so the evidence pack does not show them.
- **Three snapshots, not an average.** A search returns the most recent matches, so at the demo load
  each slice's traces start within a few seconds (about 3 s on 2026-12-05) just before the slice
  ends: about 35, 25 and 15 minutes before the first alert. The services' searches largely return
  the same requests.

Gaps: a service with any slice Jaeger does not answer gets one gap `baseline_traces.<service>` (its
other slices are still read). All searches answered but fewer than 5 traces kept in total (nothing
that old is held, or there was no traffic) is one gap `baseline_traces` with the count. Either way
collection goes on, `capture` prints it as `WARNING baseline_traces...`, and the pack lists
`jaeger: baseline_traces unavailable`. **An empty slice is no gap** while the total is 5 or more,
and neither is a service without baseline traces: count the traces per slice to see that.

Bundle size: on 2026-12-05 the 21 searches found 40 distinct traces (320 spans; 14, 14 and 12 per
slice); added to `r-20261205-003` they take it from 145 KB to 159 KB (+13 KB, about 9%). With no
overlap between the services' searches (at most 120 traces) expect about +40 KB.

## Capturing a bundle (`capture.py`, `leakscan.py`)

```bash
uv run python -m app.telemetry.capture --run-id <id> --out eval/bundles/<id>.json.gz  [--end now]
uv run python -m app.telemetry.leakscan eval/bundles/<id>.json.gz
```

Format and rules: `eval/bundles/README.md`. `inject.py run --capture` calls it before the clear.

## Changes (`changes.py`)

`src.changes(start, end)` returns `list[Change]` (start and end inclusive, oldest first) or
`TelemetryMissing(source="changes")`.

| Mode | Where from |
|---|---|
| live | `change_events` in RootTrace's database (SELECT only, namespace `RT_K8S_NAMESPACE`), written by the change watcher (`docs/change-watcher.md`). No database: missing, never an exception |
| recording | records the answers; several calls add up |
| bundle | the bundle's `changes[]`, filtered to the window asked. `null` (never asked) is missing; `[]` is "no changes". A bundle does not remember which window was recorded, so **record the widest window you will ask for** |

`Change` (frozen, UTC): `id, service, kind (rollout|configmap|scale|restart), at, object_kind,
object_name, revision, commit, old, new`; `changed_keys()`, `image("old"|"new")`, `catch_up`. Adapters:
`to_change_record(change)` (TG's `rca` `ChangeRecord`) and `to_pack_change(change, rank_score)`
(`pack_inputs.ChangeCandidate`). All exported from `app.telemetry`.

`changes` is not one of the four telemetry stores: `health()` does not report it.

## Retention: capture right after a run

| Store | Keeps | Consequence |
|---|---|---|
| Jaeger | the last 56,000 traces, about 65 min at 14 req/s; nothing after a restart | traces and `/api/dependencies` for older windows are empty |
| Kubernetes events | about 1 h | older events are gone |
| Prometheus, Loki | 24 h | |

So record a bundle (`app.telemetry.capture`) within the hour.

Jaeger margin for the baseline period (it is count-bounded; checked 2026-12-05: traces 65 minutes
old were held, none 66 or more; `docs/observability.md` says about 65 at ~14.5 req/s, and the table
takes 63 to 65). Capture runs A minutes after the first alert (about 4 in an S7 or S4 run with
`--observe 5m`); the minute cut of the window adds up to 1 to each age.

| What must still be in Jaeger | Age at capture | Margin at A = 4 | Lost if A is over about |
|---|---|---|---|
| all of the oldest slice (from the window start, first alert - 45 min) | 45 + A | 13 to 16 min | 17 |
| what the oldest slice's searches return (its end, first alert - 35 min) | 35 + A | 23 to 26 min | 27 |
| the same for the middle slice (first alert - 25 min) | 25 + A | 33 to 36 min | 37 |
| the same for the newest slice (first alert - 15 min) | 15 + A | 43 to 46 min | 47 |

Eviction takes the oldest first, so losing the early part of a slice changes nothing: its searches
still find the most recent traces of the slice. A slice is empty only if Jaeger no longer reaches
back to that slice's end, was restarted since, or had no traffic then. Higher load shortens all of
these in proportion. So capture within about 25 minutes of the first alert to have all three.

Spans reach Jaeger a few seconds late: end trace searches ~15 s before `now()`. A new pod's counters
start with a zero sample now (`docs/observability.md`, "New-series counters"), but `rate[1m]` still
needs a minute to build up: take onsets of new series from logs or traces.

## Probe and tests

```bash
cd backend
uv run python -m app.telemetry.probe --minutes 10                       # live
uv run python -m app.telemetry.probe --minutes 10 --record .local/bundles/probe-1.json.gz
RT_BUNDLE_DIR=.local/bundles uv run python -m app.telemetry.probe --minutes 10 --source bundle:probe-1
uv run pytest -rs app/telemetry/tests          # unit tests on recorded responses (+ live ones)
uv run pytest -rs -m live app/telemetry/tests  # only the live ones; skipped if a store is down
uv run python -m app.telemetry.tests.fixtures.capture   # re-capture fixtures (then run gitleaks)
```

`--record` paths and `RT_BUNDLE_DIR` are relative to the repo root. The replay prints the same report
apart from the mode line. `make rt-test` runs these tests with the rest; `make telemetry-test` runs
only them.
