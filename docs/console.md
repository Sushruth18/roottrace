# ShopLite console

A local page for the live demo: the shop's health per service, the fault buttons, and a
timeline that times the demo (injected -> first alert -> Hypocenter incident). It sits in the
left half of the screen, Hypocenter in the right half.

```
make console        # http://127.0.0.1:8090 (Ctrl+C stops); process log .local/logs/console.log
make console-test   # tests with fakes: no cluster, no network
```

Code: `chaos/console/` (FastAPI + uvicorn, run with `uv run --no-project --with ...`, so it uses
neither the backend's environment nor its code). Page: `chaos/console/static/index.html`
(vanilla JS, inline CSS) and its two fonts in `chaos/console/static/fonts/` (Archivo and
JetBrains Mono, OFL licences beside them), served by the console at `/fonts/`. No CDN and no
build step, so it works offline.

## Boundary rules

- **Hypocenter never reads the console.** Nothing scrapes it, it exports no telemetry (no
  OpenTelemetry; `make console` sets `OTEL_SDK_DISABLED=true`), and its words (fault, S7,
  chaos) stay in this page, its log and `.local/console/`. The console reads Hypocenter's
  `GET /api/incidents` (and `GET /api/incidents/{id}` until it knows when the incident was
  created); it never writes
  to Hypocenter's API or database. If the API is down, the incident events are skipped.
- **Localhost only.** It binds 127.0.0.1 (other hosts are refused at start-up) and answers only
  `Host: 127.0.0.1` or `localhost`. Every POST needs the header `X-Console: 1` (403 without
  it): another site cannot send that header without a CORS preflight, which the console does
  not answer.
- **Cluster writes go through `chaos/inject.py` only.** A fault is `inject.inject()` as a dev
  run without `--capture`. Its ground truth goes to `.local/console/runs/` with run IDs
  `r-YYYYMMDD-9NN`, never to `eval/`. The console never reads or writes eval ground truth.
  Its own reads are `kubectl get`, Prometheus GET and Hypocenter GET.
- It does not import `backend/app`.

## Buttons

| Button | What inject.py changes | Expected | Ends |
|---|---|---|---|
| S7 | payment 1.4.0 -> 1.5.0 + release note | 5xx on order and gateway, HighErrorRate | Clear, or Hypocenter's rollback |
| S9 | inventory 1.7.0 -> 1.8.0 + that tag's commit, from `../shoplite` | some orders fail: inventory and order 500, gateway 5xx, HighErrorRate | Clear, or Hypocenter's rollback |
| S4 | NetworkChaos payment -> order 600 ms +-100 ms (chaos-testing) | p95 > 800 ms on order and gateway, LatencyP95High | by itself after 5 min; Clear deletes the object |
| S1 | inventory admin call: exits, start-up fails for 300 s | inventory CrashLoopBackOff, 500/502 on orders | by itself after 300 s |
| S3 | order admin call: 340 KiB per paid order kept | order OOMKilled about every 2 min | by itself after 600 s; Clear calls DELETE /state |
| S6 | order-config `PAYMENT_TIMEOUT_MS=40`, order restarted | about half the orders fail on payment timeouts | Clear |
| S8 | Deployment `order` container `order` explicit env `PAYMENT_TIMEOUT_MS=40` (`order-config` unchanged) | Payment timeouts may cause order failures and gateway 5xx responses | Clear, or rollback of `order` |
| catalog-rollout | catalog 2.3.0 -> 2.3.1 + release note (C2's first step) | nothing | Undo |

- **Before S9:** `bash scripts/setup_discounts.sh` (without it every reservation fails on 1.8.0, not only some) and `bash scripts/release_from_shop_repo.sh inventory inventory-1.8.0 --build-only` (puts the image in the node). Like S8, its run records stay under `.local/`.
- **S6 vs. S8:** `S6` modifies ConfigMap `order-config` (optional `payment_timeout_ms` param) and restarts `order`; `S8` adds an explicit `PAYMENT_TIMEOUT_MS="40"` env override on the `order` container inside `Deployment/order` (fixed at `40` ms) while leaving `order-config` at `"1500"`. Because `S8` changes `Deployment/order`'s pod template, rolling back `Deployment/order` restores the previous template without touching `order-config`.
- **Confirmation & Clear:** Pressing the `S8` button opens the existing confirmation panel (nothing changes in the cluster until **Inject** is pressed, and **Cancel** aborts without calling `POST /api/faults/S8/inject`). Manual **Clear** removes only the explicit `PAYMENT_TIMEOUT_MS` entry via strategic-merge `$patch: delete` and waits for `Deployment/order` rollout.
- **Local-only persistence:** `S8` run records are restricted strictly to `.local/` (`.local/console/runs/` from the console; `.local/ground_truth/` from `inject.py` directly) and never write into `eval/`.

One fault at a time: a second gets 409, and so does any fault while `inject.py` has an open run (`S8` shares this slot too; `.local/inject_state.json`). The catalog rollout does not take that slot, so it can run next to one fault. Clicking a button opens a confirm panel in the page; nothing happens until Inject is pressed.

Before injecting, the console runs inject.py's quiet-baseline check with `capture=False`: as
for `inject.py run` without `--capture`, a noisy baseline only gives a warning (logged, and
shown on the banner). It never refuses. No `allow_quiet_skip` was needed.

## Reconcile

At start-up and on every status poll the console compares its state
(`.local/console/state.json`) with inject.py's open run and the cluster:

- Its own S7 run is open but payment is back on 1.4.0 (Hypocenter's executor rolled it back):
  "cleared by rollback". The console closes the run (notes `cleared_at` in the dev run's
  ground truth, frees inject.py's slot) **without touching the cluster**, and never rolls back
  again. The same applies to S6 if `PAYMENT_TIMEOUT_MS` is back, and to `S8` if the explicit
  `PAYMENT_TIMEOUT_MS` entry on `Deployment/order` container `order` is gone (except when a
  console clear already deleted it and is still waiting on rollout, or when an external actor
  replaced it with a different value or `valueFrom`, which leaves the fault active without
  overwriting or misclassifying it as rollback).
- A run cleared with `inject.py clear` while the console was running or stopped: forgotten.
- A run started from the command line (`inject.py`, `batch.py`): shown, never cleared from
  here (its ground truth may be an eval run's).

## Baseline

**Check baseline** lists what differs from `deploy/shop` and from no fault: an open run,
images, `order` container `order`'s explicit `PAYMENT_TIMEOUT_MS` override (matched by container
name against `deploy/shop/order.yaml`, flagging `"40"` as restorable and any other explicit value
or `valueFrom` reference as non-restorable without deleting it or exposing `valueFrom` secrets),
`<service>-config` values, NetworkChaos objects in chaos-testing, PodNetworkChaos left in shop,
order's admin `/state` (read with `kubectl exec`), missing Deployments/containers, and pods not ready.
**Restore baseline** works only from a check made in the last 10 minutes, once per check.
It clears the open run with `inject.clear()`, checks again, then puts the rest back through
inject.py's handlers: image + release note (the newest ReplicaSet with the baseline image),
removing a leftover `PAYMENT_TIMEOUT_MS="40"` override on `Deployment/order` container `order`
(leaving `order-config` and unrelated env vars/containers untouched, waiting for rollout),
ConfigMap value + restart, delete NetworkChaos + PodNetworkChaos cleanup, order's
`DELETE /state`. Pods not ready (S1) are reported, not restarted: the switch ends by itself,
and `kubectl -n shop rollout restart deployment/inventory` is the emergency fix.

*(Note: `S8` injection, rollback reconciliation, and baseline checks/restoration have been
verified against fake cluster/telemetry suites only; live `kind-roottrace` cluster execution,
browser UI interaction, and end-to-end remediation remain pending live verification.)*

## Health

The 5xx ratio and p95 are the alert rules' own expressions
(`deploy/observability/prometheus/rules/standard.yaml`) without `> threshold`; the thresholds
come from the same file (5 %, 800 ms).

| Tile | When |
|---|---|
| bad (red) | over a threshold, an alert firing, no ready pod, CrashLoopBackOff / image pull error |
| warn (amber) | over half a threshold, an alert pending, fewer pods ready than desired, a restart in 15 min |
| ok (green) | none of those; the only place the console uses green |
| unknown (grey) | no metrics |

Restarts in 15 min come from the start times the pod reports (its two latest instances), its
creation time and the restart counts the console has watched. After a break (page closed, console
restarted) they may not tell how many restarts fell in the window: `restarts_15m` is then null
and the tile shows no number, only "restarted in the last 15 min" (`restarted_15m`) if at least
one did.

## API

| Method | Path | |
|---|---|---|
| GET | `/api/status` | services, loadgen (rps = gateway's), alerts, active fault, alert profile, sources |
| GET | `/api/series?service=x` | 10 min of rps / 5xx ratio / p95 ms, 15 s step (all services without `service`) |
| GET | `/api/events` | last 30 events (console actions, version changes, alerts firing/resolved, Hypocenter incidents) and the timeline |
| GET | `/api/faults` | the buttons |
| POST | `/api/faults/{id}/inject` | `{"params": {...}}` optional, e.g. S6 `payment_timeout_ms` |
| POST | `/api/faults/clear` | the fault; `{"id": "catalog-rollout"}` undoes the rollout |
| POST | `/api/baseline/check` | |
| POST | `/api/baseline/restore` | 409 without a fresh check |

Version changes come from each deployment's revision as the console sees it change (a rollback
reuses an old ReplicaSet, so creation times cannot tell); "rollback" is added when the
ReplicaSet is older than the revision it replaced.

### Timers and timeline

- The fault and catalog timers tick in the page every second. Each `/api/status` reply only
  corrects them, so a late or failed poll does not stop them, and they never run backwards. The
  fault timer shows "–" for the few seconds between the click and the change itself (inject.py's
  baseline check): `elapsed_s` is null until then.
- The timeline shows the active fault from the click on, with "waiting…" for what has not
  happened; the injection time appears once inject.py has made the change, before the rollout is
  complete.
- A cleared run stays on the timeline, with all its times, for 10 minutes; then the timeline is
  empty ("Inject a fault to start the timeline") until the next fault. The events list keeps it.
- "Incident opened" is when Hypocenter created the incident. Its API has no field for that and
  its audit log no `incident.created` entry (that event is only a line in the API's log), but an
  incident is created on receiving its first alert that can open one, so the console takes the
  earliest `received_at` in `GET /api/incidents/{id}` that is not of a k8s warning. Those (a
  failing probe) are held and join the incident later. If `can_open_incident` in
  `backend/app/ingest/alerts.py` changes, change `HELD_ALERT` in `chaos/console/monitor.py`.
- If the API does not give it, the console uses the moment it first saw the incident, labelled
  "first seen by the console" (`incident_first_seen`). An incident that was already there when the
  console started looking gets no time on the timeline.
- A step that came before the one on its left (S1's pod event opens the incident before any
  Prometheus alert fires) has no gap between them.

## Demo layout

```
+---------------------------+---------------------------+
| ShopLite console (:8090)  | Hypocenter UI (:5173)     |
| tiles, timeline, buttons  | Inbox -> incident -> Act  |
+---------------------------+---------------------------+
```

1. `make check-demo` (demo alert profile), `make rt-api`, `make rt-worker`, `make rt-watcher`,
   the UI, then `make console`. Both windows half width (~900 px).
2. **Check baseline**: clean (or **Restore baseline**).
3. **catalog-rollout**, wait 2 min, **S7**. Watch payment's tile, then the timeline fill:
   first alert, then Hypocenter's incident.
4. Approve the rollback in Hypocenter. payment returns to 1.4.0, the console shows "cleared by
   rollback" and the event "payment 1.5.0 -> 1.4.0 ... (rollback)".
5. Undo the catalog rollout (or Restore baseline).

Files: `.local/console/state.json` (state), `.local/console/console.log` (what the console
did, including inject.py's output), `.local/console/runs/` (dev run ground truth),
`.local/logs/console.log` (the process's own output).
