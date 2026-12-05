# ShopLite on kind

Owner: SK (cluster, deploy). Manifests: `deploy/shop/`, `deploy/loadgen/`. Scripts: `scripts/shop_up.sh`,
`scripts/shop_down.sh`. Fault tooling: `chaos/inject.py`. ShopLite itself is described in
`apps/shoplite/README.md`.

## What runs where

| Namespace | What | Who reads its telemetry |
|---|---|---|
| `shop` | Postgres, gateway, auth, catalog, order, payment (2 replicas), inventory | the Collector tails its logs; every pod exports traces and metrics |
| `loadgen` | one Locust pod (headless, 20 users, about 14 requests/s at the gateway) | nobody: the Collector's log include-list is `shop` and `obs-smoke` |
| `observability` | Collector, Prometheus, Loki, Jaeger (`docs/observability.md`) | |

**Deviation from the blueprint diagram:** the diagram draws the load generator inside `shop`. It is in its
own namespace `loadgen` instead, so its logs never reach Loki and its pod is not something RootTrace can
list. Its traffic still enters through the gateway Service, so ShopLite's telemetry is the same.

```
loadgen/locust ──▶ gateway.shop:8000 ──▶ auth, catalog, order ──▶ inventory, payment
                        │                  catalog, inventory, order ──▶ postgres.shop:5432
                   NodePort 30080 ──▶ host :8080 (deploy/kind-config.yaml)
```

## Ports

| | Port | Notes |
|---|---|---|
| every ShopLite container and Service | 8000 | `http`; the only container port and the only Service port |
| gateway NodePort | 30080 | host `localhost:8080` |
| Postgres | 5432 | ClusterIP `postgres`, not published to the host |
| Locust | none | web UI is off |

## Deploy and tear down

```
make shop-up         # scripts/shop_up.sh; about 2 minutes the first time
make shop-status     # pods: image, commit annotation, restarts
make loadgen-stop    # scale the load generator to 0; loadgen-start returns it to 1
make shop-down       # removes workloads, Services and ConfigMaps; keeps the Postgres PVC and the DB Secret
make shop-down PURGE=1   # also removes the PVC and the Secret: the next shop-up starts from an empty database
```

`shop-up` checks that the current kubectl context is `kind-roottrace`, builds and imports the images
(`scripts/build_images.sh --load`), creates the Secret if it is missing, applies `deploy/shop`, waits for
Postgres and the six Deployments, then applies `deploy/loadgen`. Run it twice on the same commit and the
second run reports every object `unchanged`. `SKIP_BUILD=1 make shop-up` reuses the images in the node.

Generated at deploy time, because kustomize cannot read files outside its own directory and passwords
must not be in git:

| Object | Made from |
|---|---|
| Secret `shoplite-db` (keys `postgres`, `catalog`, `inventory`, `order`) | `openssl rand`, once; kept on later runs |
| ConfigMap `postgres-init` | `apps/shoplite/sql/init.sql`, `seed.sql`, `deploy/shop/initdb/03-roles.sh` |
| ConfigMap `locustfile` (ns `loadgen`) | `apps/shoplite/loadgen/locustfile.py` |
| the `@COMMIT@` in the manifests | `git log -1 --format=%h -- apps/shoplite`: the last commit that touched ShopLite, so unrelated commits never roll the pods |

Postgres runs the init scripts once, when its volume is empty: schema and 50 products, the three service
roles, and their passwords from the Secret (the same result as `make shoplite-db` locally). Deleting the
PVC (`make shop-down PURGE=1`, which removes the Secret too, so the passwords stay in step with the data)
starts from scratch. A plain `shop-down` keeps both, and the next `shop-up` finds its database as it was.

## What the Deployments contain

- Labels `app: <service>` and `app.kubernetes.io/part-of: shoplite`. One replica each, except payment: 2,
  rolling update with `maxSurge 1, maxUnavailable 0`, so a rollout has a short period with both versions.
  Auth stays at 1 (its sessions are in memory).
- Image `shoplite:<service>-<version>`, `imagePullPolicy: IfNotPresent`: the images come from the node, not
  a registry. Postgres and Locust are pinned by tag and digest.
- ConfigMap `<service>-config` per service, loaded with `envFrom`: log level, port, downstream URLs,
  timeouts (order: payment 1500 ms, inventory 500 ms), pool sizes, database host and user, and the Collector
  address. Database passwords come from the Secret through `secretKeyRef`.
- Downward API `POD_NAME` and `POD_NAMESPACE`; `STATE_DIR` is an `emptyDir`; pods run as 10001, never as
  root, without privilege escalation.
- Annotation `roottrace.io/commit: "<sha> <service>: release <version>"` on the pod template. It is what
  RootTrace's change watcher reads as the release note.
- Readiness `/readyz`, liveness `/healthz` (20 s delay, then 6 failures at 10 s), so a slow Postgres
  start makes pods unready rather than restarting them.
- Memory: order has a 256 Mi limit on purpose (a later memory scenario relies on it); the other ShopLite
  services have 256 Mi limits too, with roughly 40-60 Mi in use, and CPU limits at 250-500 m, well above
  what 15 requests/s needs.

## Why `SERVICE_VERSION` is not in the Deployment

`SERVICE_NAME` and `SERVICE_VERSION` are baked into each image's `ENV`. The version shows up as
`service.version` on every trace, metric and log line. A release is therefore *only* a change of image:
patching payment from `shoplite:payment-1.4.0` to `shoplite:payment-1.5.0` changes the version label by
itself, as a real rollout would. If the Deployment also set `SERVICE_VERSION`, the label would stay at the
old value until someone remembered to change two things, and a manifest would be able to claim a version
the binary is not.

## Checks

```
make shop-status
kubectl -n shop get deploy,pods,svc -o wide
curl -s localhost:8080/api/products?category=sports | jq '.products | length'
make obs-queries SERVICE=gateway     # all 22 pass, including jaeger.dependencies
```

## Configuration mistake (S6) and the change watcher

`chaos/scenarios/S6.yaml` sets `PAYMENT_TIMEOUT_MS` in ConfigMap `order-config` to 40 and restarts
`order` (`kubectl rollout restart`), because pods read the ConfigMap only at start. `clear` writes back
the value read before the patch and restarts `order` again.

```
uv run chaos/inject.py run --scenario S6 --target order --baseline 3m --observe 5m --recover 2m
```

Payment's server-side time on `/charge` is about 52 ms at p50 and 90 ms at p95 (Prometheus,
2026-12-04), so at 40 ms roughly 7 of 10 attempts and half of the orders (one retry) time out.

If a run was lost and the value is still 40 (`inject.py` then refuses to inject), `make shop-up` puts the
manifest's 1500 back; restart `order` afterwards: `kubectl -n shop rollout restart deploy/order`.

Start `make rt-watcher` before a run, so that the ConfigMap edit and the restart are recorded with their
times (`docs/change-watcher.md`).

The 40 is a scenario parameter: `--set payment_timeout_ms=30` for a stronger version, for example if
no alert fires.

## Bundles from a run

`inject.py run ... --capture` freezes the run's telemetry after the observe phase and before the
clear, while the alerts still fire: `eval/bundles/<run_id>.json.gz`, or `.local/bundles/` with
`--gt-dir .local/ground_truth`. A failed capture is noted in the run record and the run goes on.
Format, replay and checks: `eval/bundles/README.md`.

Leave about 48 minutes between the clear of one captured run and the injection of the next: a
bundle's window starts 45 minutes before the first alert, so it would otherwise hold the end of the
previous run (`chaos/README.md`, "Quiet baseline").
