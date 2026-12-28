# chaos/: scenarios and the injector

`inject.py` applies a scenario to the demo cluster, writes its ground truth, and puts the
cluster back. Every scenario is a YAML file in `scenarios/`; the kinds of change it may make
are the handlers in `inject.py` (`ACTIONS`). Details: the docstrings of `inject.py`, `S7.yaml`.

| Scenario | Target | What changes | Ground truth |
|---|---|---|---|
| S7 | payment | image 1.5.0 + commit annotation (rollout) | payment / deployment_regression |
| S9 | inventory | image 1.7.0 -> 1.8.0 + the tag's commit from `../shoplite` (rollout); local-only | inventory / deployment_regression |
| S6 | order | ConfigMap `PAYMENT_TIMEOUT_MS`, restart | order / config_error |
| S4 | payment | Chaos Mesh NetworkChaos: payment -> order delayed | payment / network_latency |
| S1 | inventory | admin call: process exits, start-up fails until `hold_s` (CrashLoopBackOff) | inventory / pod_failure |
| S3 | order | admin call: a padded copy of each order body kept, never released (OOMKilled) | order / memory_exhaustion |
| C1 | gateway | nothing in the cluster: one alert filed by hand (`POST /api/alerts`) | no service / no_clear_fault |
| C2 | payment | catalog 2.3.0 -> 2.3.1 + commit annotation, then S4's delay | payment / network_latency, catalog change coincidental |

```
uv run chaos/inject.py run --scenario S4 --target payment --baseline 3m --observe 5m --recover 2m \
    --gt-dir .local/ground_truth [--set latency_ms=800] [--set jitter_ms=50] [--capture] \
    [--allow-noisy-baseline]
uv run chaos/inject.py clear --run-id <id> --gt-dir .local/ground_truth
uv run chaos/inject.py status
uv run chaos/inject.py render --scenario S4 --target payment [--set ...]   # print, touch nothing
uv run chaos/inject.py cleanup [--namespace shop]   # empty PodNetworkChaos left by Chaos Mesh
```

Tests (no cluster): `cd chaos && uv run --no-project --with pytest --with pyyaml pytest -q tests`.

## Console (`console/`)

`make console` serves a page on http://127.0.0.1:8090 for the live demo: health per service,
buttons for S7, S9, S4, S1, S3, S6 and the catalog rollout (C2's first step), and a timeline
(injected -> first alert -> RootTrace incident). Each button runs `inject.inject()` as a dev
run without `--capture` (ground truth in `.local/console/runs/`, run IDs `r-YYYYMMDD-9NN`,
never `eval/`); Clear runs `inject.clear()`. One fault at a time, shared with this command
line through `.local/inject_state.json`; the console never clears a run started here.

Rules: localhost only, `X-Console: 1` on every POST, no telemetry (RootTrace never reads it),
no `backend/app` import, reads only `kubectl get`, Prometheus and RootTrace's
`GET /api/incidents`. After RootTrace's rollback of S7 the console marks the run "cleared by
rollback" without touching the cluster. Details and demo layout (console left, RootTrace
right): `docs/console.md`. Tests: `make console-test` (fakes only; `make chaos-test` skips
them without FastAPI).

## Quiet baseline (`run`)

Why: a bundle's window starts 45 minutes before its first alert (capture's
`window_for_incident`, cut to the whole minute): 30 minutes of baseline for the scorer
(`BASELINE_LOOKBACK`) plus 15 of incident window (`INCIDENT_LOOKBACK`). It reaches back before
the injection. Errors that happen in that part of the window and have nothing to do with the run become
evidence on replay. The S4 dev run's bundle had a gateway 504 and order -> payment timeouts
from 08:14:36, 14 minutes before the injection (see "S4 dev run" below).

What: after the baseline and right before injecting, `run` asks for the app's namespaces (the
`namespace` of a scenario's actions, or a Chaos Mesh object's selector and target: `shop`)
over [injection time - 45 min, cut to the minute; injection time] (`QUIET_LOOKBACK_S` =
`INCIDENT_LOOKBACK_S` + `BASELINE_LOOKBACK_S` in `inject.py`; a test keeps them equal to the
collector's):

- Prometheus, 5xx: the raw `http_server_request_duration_seconds_count` counters with
  `http_response_status_code=~"5.."` and `k8s_namespace_name=<ns>`. A counter that moves, a
  series that first appears (which `rate()` cannot see) or a reset to a non-zero value is
  a 5xx at that time.
- Prometheus, alerts: any `ALERTS` series, pending or firing.
- Jaeger: traces with an error span of a service that reported HTTP metrics in that namespace
  (v3 search, `{"error":"true"}`, at most 20 per service), named by the service that has
  the error span.

URLs: `RT_PROMETHEUS_URL` and `RT_JAEGER_URL` from the environment (the backend's names; the
`.env` file is not read), else `localhost:9090` and `localhost:16686`.

With `--capture`, anything found refuses the run before anything is changed: exit status 1,
and one line per finding with the service, the signal and the times, then how many minutes of
quiet are required and how long to wait (from the latest finding). A store that does not
answer refuses too (the baseline cannot be shown to be quiet). `--allow-noisy-baseline`
injects anyway and says so on stderr. Without `--capture` it only warns. Every `run` writes
the result into the ground truth as `baseline_check` (`quiet`, `findings`, `unchecked`,
`allowed_noisy`, window); a plain `inject` writes `null` there.

### Back-to-back runs

A run's own symptoms must be out of the next run's 45 minutes. They last until about 2 minutes
after the clear (S7 on Dec 5: cleared 14:32:37, last `HighErrorRate` resolved 14:34:20; S4 can add
1-2 timeouts at the clear).

| Part | Minutes | From |
|---|---|---|
| quiet needed before the injection | 45 | `QUIET_LOOKBACK_S` |
| symptoms after the clear | about 2 | observed |
| the window start is cut to the whole minute | up to 1 | `quiet_window_start` |
| **minimum, clear -> next injection** | **48** | |
| observe (injection -> clear) | 5 | `--observe 5m` |
| **minimum, injection -> next injection** | **about 53** | plus capture and rollout time |

Clear -> next injection is the previous run's `--recover` plus the next run's `--baseline`, so use
`--recover 2m --baseline 47m` (49 minutes plus the clear's rollout, a small margin). One run then
takes about 47 + 5 + 2 = 54 minutes, plus about 1 minute of rollouts and capture.

**12 runs: about 11 hours** (12 x 54 = 10 h 48 min, plus overhead). If the cluster has already been
quiet for 45 minutes, the first run can use `--baseline 3m`: about 10 h 15 min. With a baseline
that is too short every run after the first is refused, and an unattended batch does not retry.

The check sees 5xx, alerts and error traces, not changes. A bundle's `changes[]` reaches 75 minutes
before its first alert, so it holds the previous run's rollout and rollback; the evidence pack
drops changes older than 30 minutes before the first alert. Jaeger keeps about 65 minutes at the
demo load and the window needs about 50 at capture time: do not raise the load or restart Jaeger
during a batch. The load must also have been running 45 minutes or more before the first alert:
the baseline traces come from three 10-minute slices, the oldest starting 45 minutes before it
(`backend/app/telemetry/README.md`, "Baseline traces"). Check each capture's output for
`WARNING baseline_traces`; an empty slice alone does not show there.

## Unattended batch (`batch.py`)

`batch.py` works through a plan file (`batches/core.yaml`: ten runs, `--baseline 3m --observe 5m
--recover 2m --capture`, default record and bundle folders) without anyone watching. It does not
lengthen `--baseline`: it lets the quiet-baseline check refuse, sleeps until the time the refusal
names plus 60 s, and tries again. Details: the docstring of `batch.py`.

```
make batch-core-dry                  # plan, expected timeline, one preflight pass; changes nothing
make batch-core                      # run it (resumes: entries with bundle + record file are skipped)
make batch-core ONLY=core-03,core-08 # or START_AT=core-06
touch .local/batch/STOP              # stop after the current run (Ctrl-C: inject.py clears, then stop)
```

| Step | What | On failure |
|---|---|---|
| preflight | context; no open run; 7 deployments rolled out, pods Ready; no restart since the last run; payment on 1.4.0; order `PAYMENT_TIMEOUT_MS`/`INVENTORY_TIMEOUT_MS` 1500; no marker file in order's or inventory's `/var/run/shoplite` and order's `receipt_kb` 0 (read through `kubectl exec`, as `inject.py` does); no NetworkChaos, no PodNetworkChaos with actions; node without pressure; load generator up 45 min; Prometheus, Loki, Jaeger answer; watcher process and RootTrace's database; reader identity (`kubectl auth can-i` with the reader kubeconfig); 10 GiB free | read again every minute; stop after 15 min (load age: until it is old enough, at most 60 min) |
| clock | 30 s of wall vs monotonic time, recorded per attempt | never fails |
| run | `inject.py run ... --capture`, never `--allow-noisy-baseline` | refusal: sleep until "until" + 60 s, retry; skipped after 3 h |
| after | bundle and record file exist (the record is never opened), capture's replay and leak lines, `scripts/leak_grep_bundles.sh` and `app.telemetry.leakscan` | leak: bundle to `.local/quarantine/`, stop (exit 3) |
| failed run or clear | recorded; preflight checks again (restarts during the run do not count) | not back in 15 min, or 2 failures in a row: stop |

Output in `.local/batch/`: `<date>.log` (for a person), `<date>.summary.json` (per entry: attempts,
guard waits, times, bundle, leak result, clock samples, outcome; `record_without_bundle` lists
failed runs that left a record file), `<date>/<key>-<n>.out` (inject.py's own output),
`core.state.json` (what a restart resumes from). None of them holds record-file content.

Change watcher: capture reads `changes[]` from the `change_events` table (through
`ChangeStore`, RootTrace's database), which only the running watcher fills; it cannot backfill a
rollback (README of the watcher, "Why it must be running"). A recent row proves nothing (rows
appear only when something changes), so the preflight checks the process (`pgrep -f
app.ingest.change_watcher`) and the database port, and after each S7/S6 run the log warns if the
capture lists no change made after the injection.

Timing: about 59 min per run (refused until about 46 min after the previous run's symptoms end,
+ 60 s, preflight, 3 min baseline, 5 min observe, capture, clear, 2 min recover): 10 runs about
9 h from a quiet start; the dry run prints the times, including the wait for a baseline that is
not quiet yet. The reader token lasts 24 h (`make rbac-tokens` right before starting).

## C1 and C2: control runs

`batches/controls.yaml`: C1, then C2. Both with `--capture`, into the same folders as the core
batch. For the scorer: `docs/control-runs.md`.

```
make batch-controls-dry              # plan, timeline, one preflight pass
make batch-controls                  # about 25 min from a quiet start
uv run chaos/inject.py render --scenario C1 --target gateway
uv run chaos/inject.py render --scenario C2 --target payment [--set step_gap_s=180] [--set latency_ms=800]
```

Start first: RootTrace's database, `make rt-watcher` (C2's release must be recorded) and the
API, with investigations off so that filing an alert starts none:
`RT_AUTO_INVESTIGATE=false make rt-api`.

For these two runs the preflight has two more checks, made only when an entry needs them:
`GET /api/health` answers 200 with `db: ok` (C1), and catalog is on 2.3.0 (C2).

**C2 is last in the plan** because it changes catalog twice (release, then back at the clear).
A bundle's `changes[]` reaches 75 minutes before its first alert, so another run after it would
carry catalog changes it did not make, and C2's symptoms would hold that run back for 45
minutes. C1 changes nothing and leaves no 5xx, alert or error trace, so C2 can follow it at once.
Do not roll or restart anything in `shop` in the 30 minutes before C1: such a change would be
evidence in its bundle (the quiet-baseline check does not see changes).

### C1: an alert with nothing behind it

No change to the cluster. `inject` files this with `POST /api/alerts` (`--api-url` or
`RT_API_URL`, default `http://localhost:8000`):

```json
{"name": "Checkout feels slow for some customers", "service": "gateway", "severity": "warning",
 "description": "Support ticket: a few customers say checkout takes a while. No error codes reported."}
```

The alert's id, incident id, `starts_at` and `received_at` are kept in the ground truth
(`after`). The quiet-baseline check applies as for every run. `clear` does nothing: the API has
no way to resolve an alert, so it stays firing and its incident open in RootTrace's database.

Capture goes through `scripts/capture_with_alert.py` (the backend's own capture, plus two
things): the alert is added to the bundle's `alerts[]`, and the window is anchored on its
`starts_at` (45 minutes before it). The entry has a Prometheus alert's fields and no others
(the bundle model refuses extra keys), so its origin is the label `source: manual`. A
Prometheus alert around the run is a `WARNING` line in the batch log: then the run is not a
quiet one and should not be scored. Runs without a hand-filed alert use
`app.telemetry.capture` as before.

Expected: no confident root cause (insufficient evidence), and nothing rolled back.

### C2: a harmless release, then a slow network

| Step | What | When |
|---|---|---|
| 1 | catalog -> `shoplite:catalog-2.3.1`, annotation `7c9e2f1 catalog: sort search results by name` | start |
| 2 | S4's NetworkChaos on payment, exactly S4's | `step_gap_s` (120) after step 1's rollout is complete |
| clear 1 | delete the NetworkChaos | after capture |
| clear 2 | catalog back to the image and annotation it had (2.3.0), wait for both | |

2.3.1 is the same code as 2.3.0: `scripts/build_images.sh` builds it from the same context with
only `SERVICE_VERSION` changed (identical image layers). The note's "sort search results" is
not in it.

Parameters: `step_gap_s` (120), and S4's `latency_ms` (600) and `jitter_ms` (100).

`--observe` counts from step 1. The plan uses **6m30s**: step 2 lands about 2m15s in; S4's
alert fired 2m15s and 2m45s after the delay in the two core runs (800 and 600 ms), i.e. up to
about 5m here; and the delay's own `duration: 5m` ends about 7m15s in. 6m would leave under a
minute for the alert, 7m almost none before the delay expires. With a larger `step_gap_s`, add
the difference to `--observe`.

Expected: payment / network_latency ranked first, the catalog change judged coincidental, and
no action on catalog.

## S1 and S3: ShopLite's admin port

Both use the `admin_call` handler: one request to the container's loopback-only admin server
(port 9000, `apps/shoplite/shoplite/admin.py`), sent with `kubectl exec <pod> -c <container> --
python -c <ADMIN_CLIENT>` (the image has python, not curl). It needs exactly one pod
(`replicas: 1`; refused otherwise) that is Ready (refused otherwise: left over from an earlier
run?).

- Hiding: the admin port is in no Service and no container port (pinned by
  `tests/test_manifests.py`), its server is not traced and writes no log line, and
  `kubectl exec` writes no Kubernetes Event. Nothing in the cluster changes: no object, label,
  annotation or env. ShopLite keeps the switch in a marker file with its expiry in the pod's
  emptyDir (`/var/run/shoplite`), which survives container restarts but not a new pod. Paths,
  keys and file names are neutral (`/index/reload`, `hold_s`, `receipt_kb`, `stock-index.json`,
  `receipt-copies.json`); a test greps what is sent against the bundle leak words.
- The exec'd python (about 10 MiB) runs in the container's own cgroup.
- `render` prints the action, the exec command, the clear and the emergency clear.

```
uv run chaos/inject.py render --scenario S1 --target inventory [--set hold_s=150]
uv run chaos/inject.py render --scenario S3 --target order [--set kb_per_order=680]
make shop-mem WATCH=5   # memory per container from the kubelet (Prometheus has none)
```

### S1: inventory cannot start

`POST /index/reload {"hold_s": 300}` writes the marker (expiry now + hold_s), answers 202 and
the process exits 0.5 s later with status 1 and no log line (`os._exit`). At every start,
inventory reads the marker before anything else: unexpired, it logs one line
`failed to load stock index: segment checksum mismatch` (ERROR) and exits 1; expired, it deletes
it and starts normally. The kubelet restarts it with its back-off (10, 20, 40, 80, 160, 300 s).

`inject` waits until the container has restarted (90 s at most) and records restart count and
last exit (`after`). `clear` has nothing to call (no exec into a container that is not running):
it waits until inventory is Ready again, at most `hold_s` + 300 s (longest back-off) + 120 s.
`cleared_at` is when the clear began; the clear prints when inventory was ready.

Expected timeline at hold_s 300 (back-off on the cluster's kubelet, approximate): failed starts
at about 3, 15, 37, 79 and 161 s; the next start, about 320 s, is after the expiry and succeeds;
Ready at about 5.5 min. At hold_s 150 the start at about 160 s succeeds: Ready at about 2.8 min.

Emergency clear (not in normal runs; it is a `restart` change RootTrace sees):
`kubectl -n shop rollout restart deployment/inventory` (a new pod starts with an empty emptyDir).

### S3: order keeps every order body

`POST /state {"receipt_kb": 340, "receipt_hold_s": 600}` writes the marker (size and expiry) and
turns the setting on; order reads the marker at every start (`preflight`), so it survives the
OOM restarts until hold_s after the injection, without being extended by them. Each paid order
then appends its body padded with spaces to receipt_kb KiB to a list that is never trimmed.
`clear`: `DELETE /state` (marker deleted, copies released), retried for up to 180 s while order
is restarting, then waits until order is Ready. A setting left from an earlier run
(`receipt_kb` not 0) refuses the injection.

Sizing (measured 2026-12-05 between 19:00 and 19:21 UTC):

| | value | from |
|---|---|---|
| order limit | 256 MiB | `deploy/shop/order.yaml`, live deployment |
| order working set | 61-62 MiB, flat from 9 to 22 min after a start | kubelet summary (`make shop-mem`) |
| paid orders | 4.85/s | `rate(http_server_request_duration_seconds_count{service_name="order",http_route="/orders",http_response_status_code="201"}[15m])` |
| room | 256 - 62 = 194 MiB | |
| per order for the first OOM at 120 s | 194 x 1024 / (4.85 x 120) = 341 KiB | default `kb_per_order: 340` |
| blueprint's 64 KiB | first OOM after about 640 s (10.7 min) | longer than the observe window |

Expected at the default: first OOM kill about 2 min after the injection, restart (a few
seconds without order), the second about 2 min after that (a fresh process is a little
smaller), restarted after the kubelet's 10 s back-off: two `OOMKilled` in a 5 min observe
window, gateway 502 on `/api/orders` while order is down, gaps in order's spans.

Lesson from Dec 6: runs in which no alert had fired before the capture were excluded. S3 needs
`--observe 8m` and at least 680 KiB per order (`--set kb_per_order=680`); the default 340 KiB
with a 5 minute observe is not enough. `batch.py` does not exclude such a run by itself: it
logs `capture: no alert had fired at capture time`, so read the log before scoring.

Known limits:
- No memory series reaches Prometheus (only HTTP metrics come through the collector), so the
  bundle has no "memory rising" curve: the memory evidence is the `OOMKilled` container status
  and restarts (and the watcher's `OOMKilled` platform alert). A kubelet-stats source in the
  collector would add it (deploy/observability, not in this change).
- Each outage is short (seconds to about 20 s), and `HighErrorRate` needs the 5xx ratio over 1 min
  above 5 % for 1 min: it may fire late or not before the capture. Then `capture` finds no firing
  alert and anchors the window at the capture time. If the dev run shows no firing alert,
  use `--set kb_per_order=680` (first OOM after about 1 min; the back-off then lengthens each
  outage) or a longer `--observe`.

## S4: network delay with Chaos Mesh

Needs Chaos Mesh: `make chaos-mesh-install` (values: `deploy/chaos-mesh/values.yaml`, notes:
`docs/chaos-mesh.md`). The `chaos_mesh` handler creates one object with `kubectl create -f -`
(admin context, as for S7/S6), waits until Chaos Mesh reports `AllInjected` (90 s at most,
else the run fails and is cleared), and on clear deletes it with `--wait` (Chaos Mesh drops its
finalizer only after the delay is out of the pods). It refuses to start while any NetworkChaos
is left in `chaos-testing`, so that two delays never add up.

The object is named `exp-<8 hex>`, a hash of the run ID (`run_tag` in inject.py): no scenario
ID, no run ID, no scenario word. Only what Chaos Mesh needs (its API group, the namespace
`chaos-testing`, the spec fields) contains such words, and none of it is readable by RootTrace.

`duration: 5m` is a safety net: Chaos Mesh ends the delay by itself if clear never runs. With
`--observe` longer than 5m, the end of the observe window is already recovered.

### S4: why only payment -> order (deviation from the blueprint YAML)

The blueprint's object delays *all* egress of the payment pods. S4.yaml adds
`direction: to` and a `target` selecting the order pods (`app: order`, mode all), so only
packets payment sends to order are delayed. Checked against the code and the cluster
(2026-12-05):

- payment makes no network call per request: it has no database pool (`DB_SERVICES` in
  `apps/shoplite/shoplite/db.py` is catalog, inventory, order) and no upstreams
  (`DOWNSTREAMS` in `clients.py`); its "processor" is an in-process sleep. So the blueprint's
  worry that payment's own Postgres calls would slow its handler does not apply.
- spans are timed in-process and exported in batches, so a delayed OTLP export would not
  change span durations either.
- but everything else payment sends would be delayed: replies to the kubelet's readiness and
  liveness probes (`timeoutSeconds: 2` in `deploy/shop/payment.yaml`), and its OTLP metric and
  trace exports to the collector. At 600 ms the probes still pass, but at a larger
  `--set latency_ms` (about 1900 ms with jitter) they fail: pods leave the Service, kubelet
  writes `Unhealthy` events, and the incident gains evidence that is not part of the fault.
  Late OTLP batches also make payment's metrics arrive late or with gaps.

With the target selector, none of that happens and the evidence is exactly the intended one:
the netem qdisc sits on the egress of payment's pods and matches order's pod IPs, so payment's
responses (and its TCP ACK/SYN-ACK to order) wait in the kernel *after* the handler has
written them. Payment's SERVER span (ends when the response is handed to the socket) stays
flat, order's CLIENT span to payment grows by about latency_ms (twice that on a new
connection, whose SYN-ACK is delayed too; order's keep-alive expiry is 2 s), and payment
returns no errors. Pod labels used: `app=payment`, `app=order` (`kubectl get pods -n shop
--show-labels`). Do not restart order during an S4 run: the target is resolved to pod IPs.

### Expected symptoms at the defaults

600 ms +- 100 ms stays below order's `PAYMENT_TIMEOUT_MS` (1500), so there are no timeouts,
no retries and no 5xx: the alerts that should fire are the latency ones (p95 > 800 ms for
2 min) on order and gateway. The blueprint's "gateway 504s" need order to exceed gateway's 2 s
timeout, i.e. a delay above payment's timeout; that also produces "timeout calling payment"
errors in order, which is S6's pattern, so S4 keeps the delay below it. If the latency alert
does not fire, use `--set latency_ms=800` (still below the timeout).

### Known behaviour

- At the default 600 ms delay, gateway p95 peaks just under 800 ms (758 to 795 ms in the dev
  run), so only order's `LatencyP95High` fires. An order-only alert is normal.
- Order's client span to payment rises by about twice the delay at p95 (+1187 ms at 600 ms):
  a new connection pays the delay twice, once for the SYN-ACK and once for the response.
- 1-2 order -> payment timeouts can happen at the moment the delay is removed (seen at
  08:33:10 in the dev run). Order retries and the call succeeds: no 5xx. They come after the
  capture, so they are not in the run's bundle, but they are error traces in the next run's
  quiet-baseline window (see "Quiet baseline").
- Chaos Mesh writes `PodNetworkChaos` objects and `Normal Updated` events about them into the
  target namespace (`shop`). The reader cannot read the objects; it can read the events. Their
  source component is `podnetworkchaos` (no "chaos-mesh"), so it is the involved object's API
  group `chaos-mesh.org` that makes `is_tooling_event` drop them, in the collector and in the
  platform alerts alike. Pinned by `backend/app/telemetry/tests/test_tooling_events.py`.
- The `PodNetworkChaos` objects stay after the delay is gone; `clear` removes the empty ones
  (see "Hiding").

### Hiding

- The NetworkChaos lives in `chaos-testing`; Chaos Mesh writes `PodNetworkChaos` objects
  next to the payment pods in `shop`. The reader identity can read neither, nor events in
  `chaos-testing` or `chaos-mesh`, nor NetworkChaos anywhere (rows in `make rbac-check`).
- Chaos Mesh empties the `PodNetworkChaos` objects when the NetworkChaos is deleted but leaves
  them in `shop` (one per payment pod, and one for an order pod written during the clear).
  `clear` deletes, after the NetworkChaos is gone, every `PodNetworkChaos` in the selected
  namespaces whose spec is empty, waits until each is gone and prints how many. One whose
  spec still has ipsets, chains or tcs belongs to another experiment: it is logged and left.
  Nothing is deleted while any NetworkChaos is still in `chaos-testing`. A failure here is a
  warning; the clear still completes. `inject.py cleanup` does the same by hand (refused while
  a run is open).
- Events in `shop` about Chaos Mesh objects are dropped by the collector:
  `is_tooling_event` in `backend/app/telemetry/k8s.py` (API group `chaos-mesh.org`, namespace
  `chaos-testing`, reporting component `chaos-mesh`).
- Chaos Mesh's own pods log in `chaos-mesh`, which the OTel collector does not read (it reads
  `/var/log/pods/shop_*` only), and Prometheus scrapes only the collector, so the chart's
  `prometheus.io/scrape` annotations are ignored.
- Run the bundle leak scan after a `--capture` run as for S7.

### Fallback if Chaos Mesh cannot delay traffic on kind (design only, not built)

Use it only if the dev run shows no delay (order's client span to payment flat, or the run
fails with "not injected after 90 s").

An admin-port (9000) switch in payment, next to the existing runtime_state switches, sets a
delay in ms. It is applied by an outer ASGI wrapper placed *around* the already-instrumented
app, so the wait happens outside the OpenTelemetry SERVER span: the wrapper forwards the
request, and holds the response's `http.response.start`/`http.response.body` messages for the
delay before passing them to the server. The span has ended by then, so payment's server
time stays flat and order's client span grows, which is what a slow network looks like.

Not inside the handler: a sleep there is payment self-time, i.e. an application slowdown, and
the right diagnosis would no longer be network_latency.

Costs and conditions:
- an `apps/shoplite` change and an image rebuild (MS's folder; to coordinate), plus a test that
  the server span duration does not include the delay;
- the switch word and its log lines must pass `make shoplite-leak` (no banned words);
- ground truth stays `network_latency` only if the server span is verified flat in Jaeger on
  the first run; otherwise the scenario is a payment slowdown and must be labelled so.

## S4 dev run (Dec 5)

One run, run ID `r-20261205-002`, ground truth in `.local/ground_truth/`, bundle
`.local/bundles/r-20261205-002.json.gz`. A second run was not needed: a p95 alert fired.

```
uv run chaos/inject.py run --scenario S4 --target payment --baseline 3m --observe 5m --recover 2m \
    --capture --gt-dir .local/ground_truth
```

- Parameters: defaults, latency 600 ms, jitter 100 ms, payment -> order, `duration: 5m`.
- Times (UTC): baseline 08:25:06; injected 08:28:07.3; Chaos Mesh reported the delay at
  08:28:10.5 (`networkchaos/exp-91911b05 delay 600ms +-100ms {'app': 'payment'} -> {'app': 'order'}`);
  capture 08:33:07 to 08:33:10; cleared 08:33:11.1; done 08:35:12.
- Load: Locust, about 14.8 req/s at gateway (`/api/products` 10.0, `/api/orders` 4.9).

### Baseline vs during

Prometheus, the alert rules' expressions. Baseline: 3 min window ending at injection. During:
4 min window ending at the clear, plus the highest 1 min value (the alert's own window, checked
every 15 s) during the delay. Spans from Jaeger: baseline 08:25:07 to 08:28:07, during
08:28:31 to 08:33:06, up to 1000 traces each (903 and 1000 spans per series).

| | baseline | during (4 min) | during, peak 1 min |
|---|---|---|---|
| gateway p95 | 188 ms | 793 ms | 795 ms |
| order p95 | 206 ms | 1550 ms | 1833 ms |
| payment p95 | 91 ms | 90 ms | 91 ms |
| 5xx ratio, gateway / order / payment | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| payment SERVER `POST /charge` p50 / p95 | 53 / 79 ms | 52 / 79 ms | |
| order CLIENT -> payment p50 / p95 | 55 / 81 ms | 661 / 1268 ms (max 1460) | |

- Payment's server span did not change (p95 79 ms -> 79 ms). Order's client span to payment
  went up by 606 ms at p50 and by 1187 ms at p95.
- Status codes over the 5 min ending at the clear: gateway 200 and 201 only (502/504: 0),
  order 201 only, payment 200 only.
- Recovery: order p95 795 ms at 08:33:44, 213 ms at 08:34:14; gateway 188 ms at 08:34:14.

### Alerts

- `LatencyP95High` order: activeAt 08:28:52, firing about 08:30:52 (polled firing at
  08:31:12), received by RootTrace 08:30:59, ended 08:33:42.
- `LatencyP95High` gateway: did not fire. Gateway p95 stayed between 758 and 795 ms during the
  delay, below the 800 ms threshold.
- `HighErrorRate`: did not fire on any service.
- k8s platform alerts (ProbeFailing etc.): none during the run. Events in `shop` from 08:24 on:
  no `Unhealthy`, nothing on payment or order pods.
- Order -> payment `httpx.ReadTimeout` (1.5 s): 2 traces, both started at 08:33:10, during the
  clear. Order retried and the call succeeded (201). No timeouts during the steady delay.

### Incident and investigation

- INC-0005 "LatencyP95High on order", severity warning, 1 alert, services [order]. Older
  incidents INC-0002 to INC-0004 (from 07:04 and earlier) were open and did not absorb it.
- Alerts: `LatencyP95High` / order / prometheus / warning / received 08:30:59.46. No other alert
  joined.
- Auto investigations: 1, started 08:30:59.57, status failed (expected: the investigator is not on
  main).

### Leak checks

- Payment and order pods: same names, IPs, restart counts (order 1, payment 0 and 0), labels
  and annotation keys before and after.
- Events in `shop` during the run: 5, all `Normal Updated` on `PodNetworkChaos` objects
  (reporting component `podnetworkchaos`; 08:28:08 x2, 08:33:10 x2, 08:33:11 x1). They contain
  "chaos" and "podnetworkchaos"; none contain "exp-", "tc" or "netem". The bundle holds 0 k8s
  events, so the collector dropped them (`is_tooling_event`).
- After the clear: `chaos-testing` has no NetworkChaos. `shop` still has 3 `PodNetworkChaos`
  objects with `spec: {}` (both payment pods from 08:28:07, order pod from 08:33:10). Deleted
  the same day with `inject.py cleanup`; `clear` now removes them itself.
- Bundle grep, case-insensitive: chaos 0, networkchaos 0, podnetworkchaos 0, exp- 0, s4 0,
  latency_ms 0, jitter 0, netem 0, inject 0, scenario 0, ground_truth 0. "fault" 3, all inside
  `DEFAULT` in ConfigMap `01-init.sql` (postgres schema).
- Repo leak scanner (`python -m app.telemetry.leakscan`): clean, 0 planted fake secrets. The
  injector's own capture check also reported clean, with an identical replay digest.
- Bundle content not from S4: its window (08:13 to 08:33) includes 4 error traces from
  08:14:36, before the run (one gateway 504 on `/api/orders`, order -> payment ReadTimeouts of
  about 2 s). The bundle has no ERROR or CRITICAL log lines. The quiet-baseline check, run
  afterwards against the same Prometheus and Jaeger as of 08:28:07, reports
  `gateway: 1 HTTP 504 answer(s) (5xx) at 08:14:45Z`, `gateway: 1 error trace(s)` and
  `order: 4 error trace(s) in Jaeger at 08:14:36Z`: with `--capture` it would have refused.
- `python -m app.telemetry.leakscan` with a path relative to `backend/` failed
  (FileNotFoundError): it read paths from the repo root. It now reads them from the working
  directory (and falls back to the repo root).
- After the run: `inject.py status` reported "no run is injected". `make shop-status` showed all
  pods ready, restarts unchanged.
