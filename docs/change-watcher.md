# The change watcher

Owner: SK. Code: `backend/app/ingest/change_watcher.py`, `platform_alerts.py`;
reading side: `backend/app/telemetry/changes.py`.

It watches namespace `shop` and records, as they happen, what changed (table `change_events`) and
what the platform reports as broken (alerts with source `k8s`). It reads Kubernetes as
`roottrace-reader` with GET requests only, writes only to RootTrace's database, and never reads `eval/`.

## Run it

```
make rbac-up      # once; make rbac-tokens when the 24 h token has expired
make rt-db rt-migrate rt-seed
make rt-watcher   # Ctrl+C or SIGTERM stops it
```

Leave it running **before** anything you want recorded: see "Why it must be running".

| Setting | Default | |
|---|---|---|
| `RT_WATCH_NAMESPACE` | `shop` | what is watched. `src.changes()` reads `RT_K8S_NAMESPACE`: keep them equal |
| `RT_WATCH_TIMEOUT_S` | 300 | the API server ends each watch after this; the watcher reconnects |
| `RT_K8S_KUBECONFIG` | `secrets/roottrace-reader.kubeconfig` | read again on every reconnect, so `make rbac-tokens` is picked up without a restart |
| `RT_DATABASE_URL` | from `.env` | where rows and alerts go |

Run one watcher at a time. A second one would not duplicate rows (see "No duplicates"), but there is
no reason to.

## What it records

| kind | when | `old` / `new` | `revision` | `commit` |
|---|---|---|---|---|
| `rollout` | the Deployment's pod template changed (image, `roottrace.io/commit`, env, anything but `restartedAt`) | Deployment state | from the new ReplicaSet | new annotation |
| `restart` | only `kubectl.kubernetes.io/restartedAt` changed | Deployment state | from the new ReplicaSet | none |
| `scale` | only `spec.replicas` changed | Deployment state | none | none |
| `configmap` | the data of a `<service>-config` ConfigMap changed | `{data}` / `{data, changed_keys}`: the full data on both sides | none | none |

**Deployment state** is `{images, annotations, template_hash, restarted_at, replicas, env}` on both sides.
`new` also has `generation`, `observed_generation`, `uid` and, once known, `replicaset` and
`replicaset_created`.

`env` is `{container: {name: value}}` with plain values only; a `valueFrom` entry is stored as its
name with `null`, never its value or reference. A row written before `env` was recorded has none, and
no env change is reported against it. Plain values are stored whole (in the database and in bundles);
the evidence pack shows only allowlisted names and hashes the rest.

- `at` is when the watcher received the change (UTC); for a catch-up change, see "Catch-up".
- One Deployment generation is one row. If several things changed in it, the kind is the first of
  rollout, restart, scale, and `old` / `new` still show every difference.
- `revision` is filled in a moment after the row appears; ReplicaSet updates never add rows. After a
  rollback the reused ReplicaSet keeps its old number and creation time for a moment, so only a number
  higher than the Deployment had before is accepted.
- The `configmap` row's `old.data` is the snapshot `revert_configmap` restores.
- ConfigMap data is stored whole. ShopLite's ConfigMaps hold no secrets (passwords are in a Secret,
  which the reader cannot see); anything put into them would be stored. The evidence pack redacts
  values outside its allowlist.
- Not recorded: deletions, status updates, annotations on the Deployment object itself, ConfigMaps not
  named `<service>-config`. A deleted object that comes back is compared with what it was, as long as
  the watcher kept running.

### No duplicates

Before writing, in one transaction: a Deployment row with the same `uid` and `generation` is not
written again; a ConfigMap row whose data equals the latest row's data is not written again. If the
database is down, rows wait in memory with their original `at` (they are lost if the watcher is
stopped before it comes back, and it then exits with status 1).

## Catch-up

On start the watcher lists Deployments, ReplicaSets and ConfigMaps. Where an object's latest row shows
a different `new` state than the live one, it records one change with `old` = last recorded, `new` =
live and `new.catch_up = true`.

`at` is when the cluster says the change happened, and `new.time_source` says where it came from:

| `time_source` | `at` | used for |
|---|---|---|
| `replicaset_created` | `creationTimestamp` of the ReplicaSet with the Deployment's current revision | rollout, restart |
| `managed_fields` | the newest `metadata.managedFields[].time` of the ConfigMap | configmap |
| `watcher_catch_up` | when the watcher noticed it: the change happened **at or before** this | everything else |

A time is only used if it is later than the object's latest row. Otherwise `at` is when the watcher
noticed, and `time_source` is `watcher_catch_up`. That happens after a rollback, because the
reused ReplicaSet keeps its old creation time; the controller marks such a ReplicaSet with
`deployment.kubernetes.io/revision-history`. It also happens for a scale, which leaves nothing
dated, and for a ConfigMap without `managedFields`.

A managedFields time is the object's last write, so a metadata-only edit made after the data
change moves it later (never earlier).

**Deployments without a row.** If a Deployment has no row yet, its current ReplicaSet is compared
with the ReplicaSet of the revision before it. `old` is taken from that ReplicaSet's template, and
`old.replicaset` names it; `old.replicas` is the live count, because a template does not hold one.
This is done only when the time is known and later than the watcher's first row in the namespace,
when the watcher was demonstrably in service:

- On a fresh database nothing is recorded, as before.
- A first deploy (no earlier revision) records nothing.
- A rollback (reused ReplicaSet) records nothing.

A watch that expires (410 Gone) is listed again and compared the same way. Its changes have
`at` = when noticed and `time_source = watcher_catch_up`; the gap is usually seconds.

Limits:

- **Several changes made while it was down appear as one**, dated by the last of them. A change that
  was undone appears as nothing.
- **A ConfigMap with no row gets none**: nothing in the cluster holds its earlier data.

## Why it must be running

Neither can be recovered afterwards:

- Kubernetes events expire after about an hour.
- A rollback reuses an old ReplicaSet, which keeps its original creation time. Nothing in the cluster
  says when the rollback happened.

## Platform alerts

From the pods and events watches, through the normal intake (`ingest_alert`, source `k8s`), so they
group into incidents with the Prometheus alerts. Service = the pod's `app` label.

| name | severity | raised when |
|---|---|---|
| `OOMKilled` | critical | a container was terminated with reason OOMKilled in the last 5 minutes |
| `CrashLoopBackOff` | critical | a container is waiting with that reason |
| `ProbeFailing` | warning | at least 3 `Unhealthy` events within 60 s for one pod |

- One alert per service, name and container: the pod name is a label, left out of the fingerprint.
- Resolved when, for every pod that had it, the pod has been Ready (or deleted) and quiet for 2 minutes.
- Alerts still firing when the watcher stopped are picked up at the next start and resolved from there.
- Events about experiment tooling are dropped before anything sees them.
- A pod that is slow to start can fail its readiness probe three times and raise `ProbeFailing`.

## Why it is its own process

A watch has no end, and a queue job that runs longer than `RT_JOB_LOCK_TIMEOUT_S` (300 s) is treated
as abandoned and run again. So the watcher is `python -m app.ingest.change_watcher`, not the
`watch_changes` job kind (whose stub in `app/workers/handlers.py` is unused).

Inside: one thread per resource (deployments, replicasets, configmaps, pods, events) only reads and
queues; the main thread owns all state and does the writing. Network errors reconnect with backoff
(1 s to 30 s); 410 Gone lists again; 401 logs a hint to run `make rbac-tokens` and retries.

## Logs

```
watcher.starting / watcher.baseline {deployments, replicasets, configmaps, catch_up, ...}
change.recorded {service, kind, object, revision, catch_up}
change.revision {service, object, revision}
platform_alert.raised / platform_alert.resolved
watcher.status {streams_alive, events_processed, changes_recorded, pending_writes, ...}   every minute
watcher.stopped {...}
```

`streams_alive` should be 5.

## Reading changes

Use the seam, not the table; it works on a bundle too.

```python
from app.telemetry import TelemetryMissing, to_change_record, to_pack_change

changes = src.changes(first_alert - timedelta(minutes=30), src.now())
if not isinstance(changes, TelemetryMissing):
    records = [to_change_record(c) for c in changes]          # app.rca.types.ChangeRecord
    pack = [to_pack_change(c, rank_score=1.0) for c in changes]  # pack_inputs.ChangeCandidate
```

`Change`: `id, service, kind, at, object_kind, object_name, revision, commit, old, new`, plus
`changed_keys()`, `image("old"|"new")` and `catch_up`.

`to_change_record`: versions come from the image tag without the service name
(`shoplite:payment-1.5.0` → `1.5.0`) and only for rollouts; `initial_deploy` is False, because a first
deploy is never recorded as a change.

## Tests

`make rt-test` (unit tests on watch streams recorded from the cluster, `tests/fixtures/watch/`), and
`cd backend && uv run pytest -m live -rs tests/test_change_watcher_live.py`: 20 s against the idle
cluster records nothing and exits cleanly on SIGTERM.
