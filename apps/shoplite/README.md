# ShopLite

ShopLite is the small online shop that RootTrace investigates. Six FastAPI services are built from one
codebase and share one Postgres database; `SERVICE_NAME` picks which service a process runs. A client
logs in, lists products and places orders; placing an order reserves stock, records the order and
charges a stand-in payment processor. It is a deliberately simple demo system, not a real shop.

```
gateway -> auth, catalog, order
order   -> inventory, payment
catalog, inventory, order -> Postgres      (gateway, auth and payment use no database)
```

## Quick start
You need uv, Docker, curl and jq. Run everything from the repository root.

```bash
# Once: a local Postgres on port 5433. After a reboot: docker start shoplite-pg
docker run -d --name shoplite-pg -p 127.0.0.1:5433:5432 \
  -e POSTGRES_PASSWORD="$(openssl rand -hex 16)" postgres:16
# Give it a few seconds to start, then:

make shoplite-db       # schema, roles and 50 products; safe to re-run, restores stock levels
make shoplite-up       # all six services in the foreground; Ctrl+C stops them
```

In a second terminal:

```bash
make shoplite-smoke    # end-to-end requests through the gateway
make shoplite-leak     # check the service logs for words RootTrace must never see
make shoplite-test     # unit tests; needs neither the services nor the database
```

`make shoplite-db` generates the database passwords of the services into
`apps/shoplite/.local/db.env`, and `make shoplite-up` writes each service's output to
`apps/shoplite/.local/logs/<service>.log` (emptied at every start). Both are git-ignored.

## Local ports

| Service | gateway | auth | catalog | order | payment | inventory |
|---|---|---|---|---|---|---|
| Port | 8101 | 8102 | 8103 | 8104 | 8105 | 8106 |

## Configuration
Environment variables only (`shoplite/config.py`). An empty variable means the default. The last
column says where the value comes from once ShopLite runs in Kubernetes. Locally,
`scripts/run_local.py` sets the ports, service URLs, passwords and a few related values itself.

| Variable | Default | In Kubernetes |
|---|---|---|
| `SERVICE_NAME` | required: one of the six | ConfigMap |
| `SERVICE_VERSION` | gateway 3.1.0, auth 1.2.0, catalog 2.3.0, order 2.0.1, payment 1.4.0, inventory 1.7.0 | **The image's own `ENV`. Do not set it in a manifest** (see Images) |
| `POD_NAME` | hostname | downward API |
| `POD_NAMESPACE` | empty | downward API |
| `LOG_LEVEL` | `INFO` | ConfigMap |
| `BIND_HOST` | `0.0.0.0` | ConfigMap |
| `PORT` | `8000` | ConfigMap |
| `DB_HOST` | `localhost` | ConfigMap |
| `DB_PORT` | `5432` | ConfigMap |
| `DB_NAME` | `shoplite` | ConfigMap |
| `DB_USER` | `shoplite_<service>` | ConfigMap |
| `DB_PASSWORD` | empty | **Secret** |
| `DB_POOL_SIZE` | `5` (catalog, order) | ConfigMap |
| `INVENTORY_POOL_SIZE` | `3` | ConfigMap |
| `DB_POOL_TIMEOUT_MS` | `1000` | ConfigMap |
| `AUTH_URL` | `http://auth:8000` | ConfigMap |
| `CATALOG_URL` | `http://catalog:8000` | ConfigMap |
| `ORDER_URL` | `http://order:8000` | ConfigMap |
| `PAYMENT_URL` | `http://payment:8000` | ConfigMap |
| `INVENTORY_URL` | `http://inventory:8000` | ConfigMap |
| `GATEWAY_DOWNSTREAM_TIMEOUT_MS` | `2000` | ConfigMap |
| `INVENTORY_TIMEOUT_MS` | `500` | ConfigMap |
| `PAYMENT_TIMEOUT_MS` | `1500` | ConfigMap |
| `STATE_DIR` | `/var/run/shoplite` | ConfigMap |
| `OTEL_*` | see Telemetry | image `ENV`, Deployment |

## Endpoints
JSON in and out. Every service also has `GET /healthz` (process is up) and `GET /readyz` (can reach
its database, where it has one).

| Service | Method and path | Purpose |
|---|---|---|
| gateway | `POST /api/login` | `{username}` -> `{token}` |
| gateway | `GET /api/products?category=` | list products |
| gateway | `POST /api/orders` | `{sku, quantity 1-10}` with `Authorization: Bearer <token>`; 201 on success |
| auth | `POST /login` | `{username}` -> `{token}`; 401 for unknown users |
| auth | `POST /verify` | `{token}` -> `{user_id}`; 401 if invalid |
| catalog | `GET /products?category=` | at most 50 products |
| catalog | `GET /products/{sku}` | one product; 404 if absent |
| inventory | `POST /reserve` | `{sku, quantity}` -> `{sku, quantity, unit_price_cents}`; 404 unknown sku, 409 insufficient stock |
| payment | `POST /charge` | `{order_id, amount_cents, currency}` (USD, EUR, GBP, INR) -> `{payment_id, status}`; 20-80 ms |
| order | `POST /orders` | `{user_id, sku, quantity}`: reserve, record as `pending`, charge, mark `paid` or `failed` |

- Seeded usernames: `alice`, `bob`, `carol`, `dave`, `erin`, `frank`, `grace`, `heidi`, `ivan`, `judy`.
- The client never sends a price. Inventory returns it and order computes the amount, charged in USD.
- Inventory tops any stock below 100 back up to 1000 every 30 s.

## Timeouts, retries and errors

| Call | Timeout | Retry |
|---|---|---|
| gateway -> auth, catalog, order | 2000 ms | none |
| order -> inventory | 500 ms | none |
| order -> payment | 1500 ms | exactly one, on timeout or connection error only; never after an HTTP 4xx or 5xx |

The limits apply to each network operation (connect, send, wait for data), not to the whole exchange.

**The gateway can return 504 while order is still waiting on payment**, because two payment attempts
can take longer than 2000 ms. This is expected. Order carries on and records its own outcome.

| Where | Cause | Result |
|---|---|---|
| gateway | missing or invalid token | 401 |
| gateway | downstream timeout | 504 |
| gateway | downstream connection error or 5xx | 502 |
| gateway | downstream 4xx | passed through |
| order | inventory 404 or 409 | passed through |
| order | inventory timeout or connection error | 500 |
| order | inventory, any other error response | 502 |
| order | payment timeout or connection error after the retry | 500, order `failed` |
| order | payment error response | 502, order `failed` |
| catalog, inventory, order | no database connection within `DB_POOL_TIMEOUT_MS` | 503 `database connection pool exhausted` |

## Logging
One JSON object per line on stdout:

```json
{"ts": "2026-11-30T16:00:00.000Z", "level": "INFO", "service": "order", "version": "2.0.1", "pod": "order-local", "logger": "shoplite.order", "message": "order paid", "trace_id": "", "span_id": "", "order_id": 1, "amount_cents": 2499}
```

- Always present: `ts` (UTC), `level`, `service`, `version`, `pod`, `logger`, `message`, `trace_id`,
  `span_id`. Other fields depend on the event; tracebacks go in `exception`.
- `trace_id` (32 hex characters) and `span_id` (16) are read from the current OpenTelemetry span.
  They are empty strings when no span is active: telemetry off, or a log line written outside a
  request (start-up, background work).
- Each request, health checks included, logs `request completed` with `method`, `path` (no query
  string), `status` and `duration_ms`.

## Known behaviours
This is a simple shop, and these are real:

- **A failed order can still be charged.** A payment that completes after order timed out charges an
  order already marked `failed`. Payment does not check for a repeated `order_id`, so the retry can
  charge it twice.
- **Reserved stock is not released** when a later step fails. This includes a reservation that
  inventory completes after order stopped waiting, which leaves stock reduced with no order row.
- **Auth sessions are in memory**, so run one auth replica. Restarting auth invalidates all tokens.
  Only the newest 10,000 are kept.
- **Pool timeout and "database down" look the same.** Both give the 503 `database connection pool
  exhausted` from the table above. `psycopg.pool` warnings starting `error connecting` indicate that
  the database is unreachable. (`/readyz` says `database unavailable` in either case.)
- **Order does not see inventory's pool timeout.** Order gives up at 500 ms, before the 1000 ms pool
  timeout, so it logs `timeout calling inventory`; the pool error appears only in inventory's log.

## Telemetry
Traces and metrics go to an OpenTelemetry Collector over OTLP gRPC. Logs stay JSON on stdout; there
is no OTel log exporter.

It is switched on by one variable. **Without `OTEL_EXPORTER_OTLP_ENDPOINT` nothing is set up**, so
tests and local runs without a Collector are unaffected.

| Variable | Default | Meaning |
|---|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset (off) | Collector address, e.g. `http://otel-collector.observability:4317` |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `grpc` (image, `run_local.py`) | gRPC is the only protocol the code uses |
| `OTEL_METRIC_EXPORT_INTERVAL` | `10000` (image, `run_local.py`) | metric export period, ms |
| `OTEL_SEMCONV_STABILITY_OPT_IN` | `http` (image, `run_local.py`) | needed for `http.server.request.duration`, in seconds |
| `OTEL_RESOURCE_ATTRIBUTES` | unset | extra resource attributes; merged in |

Defaults marked "image" are set in the Dockerfile, not in the code. Resource attributes:
`service.name` (`SERVICE_NAME`), `service.version` (`SERVICE_VERSION`), `k8s.pod.name`
(`POD_NAME`) and, when set, `k8s.namespace.name` (`POD_NAMESPACE`).

- Only the main app is instrumented (`instrument_app`, never the global call). `/healthz` and
  `/readyz` make no spans or metrics. FastAPI's own built-in telemetry is switched off so that each
  request has one server span. Outgoing calls through the service clients are traced, so
  `traceparent` flows gateway -> order -> payment and inventory.
- Database calls get a client span named like `SELECT products`, with `db.system.name`,
  `db.operation.name` and `db.collection.name`. **The SQL text is never recorded.** The stock psycopg
  instrumentation always sets `db.statement` and `db.query.text` and has no option to leave them
  out, so a small helper (`db_span` in `shoplite/telemetry.py`) is used instead.
- `http.server.request.duration` has explicit buckets `0 0.005 0.01 0.025 0.05 0.075 0.1 0.25 0.5
  0.75 0.8 1 2.5 5 7.5 10` seconds, so a 0.8 s threshold is an exact bucket edge.
- Locally, `make shoplite-up` passes the endpoint through if it is set:
  `OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317 make shoplite-up`.

## Images
One `Dockerfile`, one image per service and version. The build args `SERVICE_NAME` and
`SERVICE_VERSION` are baked into the image's `ENV`; the container runs as the numeric user
10001:10001, creates `STATE_DIR` for it, and exposes the main port (8000) only.

```bash
make shoplite-images           # or: scripts/build_images.sh
make shoplite-images LOAD=1    # also import them into the kind cluster "roottrace"
```

| Image tag | Notes |
|---|---|
| `shoplite:gateway-3.1.0`, `auth-1.2.0`, `catalog-2.3.0`, `order-2.0.1`, `payment-1.4.0`, `inventory-1.7.0` | the default versions |
| `shoplite:catalog-2.3.1` | behaves exactly like 2.3.0 |
| `shoplite:payment-1.5.0` | from 1.5.0, a charge whose `amount_cents` is a multiple of 3 gets a 500 and an ERROR log line; every other charge is approved. Versions are compared as numbers |

**For whoever deploys these:** `SERVICE_VERSION` must come only from the image. Do not put it in a
ConfigMap or an `env:` entry; then patching just the image (payment 1.4.0 -> 1.5.0) also changes the
`service.version` label on traces and metrics. `SERVICE_NAME` is baked in as well. Mount `STATE_DIR`
as an `emptyDir`. The images are not `:latest`, so a node that already has them (kind, via `LOAD=1`)
does not pull them.

## Load generator
`loadgen/locustfile.py` needs only the standard library and Locust, so it can be mounted into the
official Locust image. Each simulated user logs in once, then does two product listings for every
order (random product from the list, quantity 1-3). 20 users make about 15 requests per second.

```bash
make shoplite-load                           # 60 s against http://localhost:8101
make shoplite-load DURATION=90 HOST=http://gateway:8000 USERS=20
```

| Variable | Default | |
|---|---|---|
| `HOST` | `http://localhost:8101` | gateway URL (the Locust `--host` flag wins) |
| `LOADGEN_SEED` | `1234` | user N draws from `Random(seed + N)`, so runs repeat |
| `LOADGEN_TASK_RATE` | `0.75` | tasks per second for each user |

Expect about 61% of orders to fail on payment 1.5.0 with the seeded catalog (quantity 3 always gives
a multiple of 3, and 21 of 50 prices divide by 3 themselves), which is about 19% of all gateway
requests. The locust package is in the `loadgen` dependency group: installed by default here, never in
the image.

## Working on the code
- Run one service on its own from `apps/shoplite/`: `SERVICE_NAME=auth uv run python -m shoplite.main`.
  Always use `-m`: run by file path, `shoplite/logging.py` would shadow the standard `logging`.
- Without Docker's `shoplite-pg`, point `scripts/db_apply.py` at any Postgres 16 with `DB_HOST`,
  `DB_PORT` and `PGPASSWORD`.
- Schema changes go in `sql/init.sql`, which must stay plain SQL and safe to re-run.
  `CREATE TABLE IF NOT EXISTS` will not alter an existing table.
- The words listed under "Hard rules" in the root `CLAUDE.md` must never appear in the code, the SQL
  or the logs. `tests/test_leak_words.py` checks the sources and `make shoplite-leak` the logs.

## Next (Dec 1, MS)
- [x] OpenTelemetry SDK and auto-instrumentation
  - [x] Use `instrument_app` on the main app only, not the global instrument call
  - [x] Never instrument the admin app
  - [x] Exclude `/healthz` and `/readyz`
  - [x] Instrument psycopg without recording SQL statement text on inventory (a span helper, see Telemetry)
  - [x] Check for doubled spans: FastAPI's built-in telemetry is switched off on the main app
  - [x] Resource attributes `service.name`, `service.version` and `k8s.pod.name` (from `POD_NAME`)
- [x] Dockerfile: one image, `SERVICE_NAME` selects the service
  - [x] `.dockerignore` excludes `__pycache__` and `.local`
  - [ ] Mount `STATE_DIR` as an `emptyDir` (in the Deployment, next session)
- [x] Locust file: 10-20 requests per second, fixed seed
- [x] Payment 1.4.0 and 1.5.0 behaviour inside `compute_charge` (`services/payment.py`)
