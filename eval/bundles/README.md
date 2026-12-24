# Telemetry bundles

Owner: SK. One file per captured incident: `<run_id>.json.gz`. A bundle holds every query result an
investigation needs for that incident's window, so that RootTrace and every system it is compared
with read exactly the same data, with the cluster switched off.

`<run_id>` is opaque (`r-YYYYMMDD-NNN`). A bundle does not say what happened or why.

**Ground truth lives separately, in `eval/ground_truth/`, and is never read by RootTrace or by any
system under test. Only `eval/score.py` reads it.** Nothing in a bundle points to it.

## Format

Gzip-compressed JSON, bundle `version` 1 (`backend/app/telemetry/bundle.py`, extra keys refused):

| Key | Content |
|---|---|
| `version`, `run_id`, `window{start,end}` | the window, UTC: the start in whole minutes, the end in whole seconds (older bundles: a whole minute) |
| `alerts[]` | `/api/v1/alerts` as it answered at capture time |
| `prometheus{key: series[]}` | range and instant queries |
| `loki{key: lines[]}`, `loki_metrics{key: series[]}` | ERROR and CRITICAL lines, error counts per minute |
| `jaeger{services, traces, find{key: trace_ids}, not_found, dependencies, dependencies_key}` | each trace once; searches refer to them by ID |
| `k8s{namespace, events, events_since, events_dropped, pods, replicasets, deployments, configmaps, pod_logs}` | as at capture time |
| `changes[]` | rows of the change watcher, from 30 minutes before the window |
| `missing{key: reason}` | calls a store could not answer at capture time |
| `meta{created_at, health, recorder_version}` | `recorder_version` is `<recorder>+collect.<collector>` |

A `key` is the call itself: method, query (whitespace normalized) and parameters, times cut to the
second. Replay answers only identical calls.

## Capture

```bash
uv run chaos/inject.py run ... --capture     # after the observe phase, before the clear
# or by hand, while the alerts still fire (repo root paths):
cd backend && uv run python -m app.telemetry.capture --run-id <id> --out eval/bundles/<id>.json.gz
```

Capture finds the first alert of the current incident in Prometheus' `ALERTS` history, takes the
window from 45 minutes before it went pending (30 minutes of baseline plus the 15 minute incident
lookback) to now (if nothing fired: the last 45 minutes), and
records `collect_raw` (`backend/app/telemetry/collect.py`). Capture within the hour: Jaeger keeps
about 65 minutes of traces and Kubernetes keeps events about an hour. The change watcher
(`make rt-watcher`) must have been running, or `changes[]` is empty.

A bundle is written only if the leak scan finds nothing and replaying it gives the same result. It
is never rewritten: capture a new run instead.

## Replay

```bash
RT_TELEMETRY_SOURCE=bundle:<run_id> RT_BUNDLE_DIR=eval/bundles   # the default directory
```

```python
src = get_telemetry_source()
raw = collect_raw(src, src.window())   # never the wall clock; src.now() is the window's end
```

`raw.gaps` is empty when everything asked for was recorded. A call that was not recorded gives
`TelemetryMissing`, never a live request. After a change to the queries
(`collect.COLLECTOR_VERSION`), older bundles answer "missing" for what changed.

## Checks

```bash
cd backend && uv run python -m app.telemetry.leakscan eval/bundles/<run_id>.json.gz
# from the repo root; without --max-archive-depth gitleaks does not look inside a .gz
gitleaks dir eval/bundles --config .gitleaks.toml --max-archive-depth 2
```

The leak scan looks for the words RootTrace must never see, other run IDs and run record file names.

ShopLite writes planted **fake** secrets to its logs on purpose. A bundle keeps log lines as they
are (redaction happens when the evidence pack is built), and the scan reports how many lines hold
them. Real secrets must never be in a bundle: run gitleaks before committing one.
