# Observability stack (kind cluster `roottrace`)

Owner: SK. Manifests: `deploy/observability/`. Every query the team uses: `deploy/observability/queries.yaml`.
Everything below the "verified" headings was read back from the running stack on 2026-12-01.

## Pipeline

```
 ShopLite pods (ns shop)                         OTel Collector (DaemonSet, ns observability)
 ┌──────────────────────┐  OTLP gRPC :4317       ┌────────────────────────────────────────┐
 │ traces + metrics     │ ─────────────────────▶ │ otlp ─▶ memory_limiter ─▶ attributes/   │──▶ Jaeger 2.23  :16686 (host 16686)
 │ (OTel SDK)           │                        │         drop-sql ─▶ batch                │     in-memory, max_traces 56000
 │                      │                        │ otlp ─▶ memory_limiter ─▶ batch          │──▶ Prometheus 3.16 OTLP receiver
 │ JSON logs on stdout  │  /var/log/pods/shop_*  │ file_log ─▶ transform/logs ─▶ batch      │     :9090 (host 9090), alert rules
 └──────────────────────┘ ─────────────────────▶ │  (namespaces shop, obs-smoke only)       │──▶ Loki 3.7 OTLP endpoint
                                                 └────────────────────────────────────────┘     :3100 (host 3100)
```

- No Grafana, no Alertmanager. RootTrace polls `GET /api/v1/alerts`.
- Apps do not export logs over OTLP. The Collector tails container stdout for an include-list of
  namespaces (`shop`, `obs-smoke`). kube-system, observability and experiment tooling never reach Loki.
- SQL text is stripped from spans in the Collector (`db.statement`, `db.query.text`). The stand-in
  has no database spans, so **this processor is untested until ShopLite is deployed (Dec 2)**.
- Retention: Prometheus 24 h / 1 GB, Loki 24 h (compactor), both on 2 Gi local-path PVCs. Jaeger is
  count-bounded (56000 traces, about 65 min at ~14.5 req/s) and loses everything when its pod restarts.
- Scrape/evaluation interval 15 s; apps export metrics every 10 s.

## Commands

```
make obs-up                       # apply deploy/observability (kustomize), wait, show obs-status
make obs-status                   # pods, host endpoints, loaded rules, active alerts
make obs-down                     # delete the stack and its PVCs (data gone); namespace stays
make obs-smoke [MODE=ok]          # stand-in: round trip trace -> log -> metric
make obs-smoke MODE=error|slow    # drive until HighErrorRate / LatencyP95High fires
make obs-queries [SERVICE=..]     # run every query in queries.yaml; needs traffic in the last 15 min
make obs-smoke-down               # delete ns obs-smoke and its image
```

Before ShopLite goes in on Dec 2: `make obs-smoke-down && make obs-down && make obs-up` so the
stores start empty (stand-in series would otherwise linger for 24 h).

## What ShopLite must set (MS)

| Setting | Value | Why |
|---|---|---|
| `OTEL_SEMCONV_STABILITY_OPT_IN` | `http` | **Required.** Instrumentation 0.66b2 still defaults to the old `http.server.duration` (ms, `http_status_code`). Without this no query or alert matches |
| `OTEL_METRIC_EXPORT_INTERVAL` | `10000` | Default is 60 s, which leaves `rate(...[1m])` with no data |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://otel-collector.observability:4317` | OTLP gRPC to the Collector |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `grpc` | |
| `OTEL_SERVICE_NAME` | `gateway` / `auth` / `catalog` / `order` / `payment` / `inventory` | becomes `service_name` |
| `OTEL_RESOURCE_ATTRIBUTES` | `service.version=$(SERVICE_VERSION),k8s.pod.name=$(POD_NAME),k8s.namespace.name=$(POD_NAMESPACE)` | `POD_NAME`/`POD_NAMESPACE` from the downward API |
| `OTEL_LOGS_EXPORTER` | `none` | logs go via stdout only, no duplicates |
| `OTEL_TRACES_EXPORTER`, `OTEL_METRICS_EXPORTER` | `otlp` | |
| `OTEL_PYTHON_FASTAPI_EXCLUDED_URLS` | `healthz,readyz` | health checks out of the metrics |

Also: container name = service name (log fallback when a line is not JSON), JSON log lines keep the
fields `service`, `version`, `level`, `trace_id`, `span_id`. The stand-in in
`deploy/observability/smoke/k8s.yaml` is a working example of all of the above.
Optional: a histogram View with a 0.8 s bucket boundary. With the default buckets (…0.75, 1, 2.5…)
p95 is interpolated, e.g. a true p95 of 1.2 s reads 2.375 s (seen in the stand-in test).

## Verified label mapping

### Prometheus (OTLP receiver, `translation_strategy: UnderscoreEscapingWithSuffixes`)

| OTel | Prometheus |
|---|---|
| metric `http.server.request.duration` (unit s, histogram) | `http_server_request_duration_seconds_bucket`, `_count`, `_sum` |
| also emitted | `http_server_active_requests`, `http_server_response_body_size_bytes_*`, `target_info` |
| data point attributes `http.response.status_code`, `http.request.method`, `http.route`, `url.scheme`, `network.protocol.version` | `http_response_status_code`, `http_request_method`, `http_route`, `url_scheme`, `network_protocol_version` |
| resource `service.name` (promoted) | `service_name` (and `job`) |
| resource `service.version` (promoted) | `service_version` |
| resource `k8s.pod.name` (promoted) | `k8s_pod_name` |
| resource `k8s.namespace.name` (promoted) | `k8s_namespace_name` |
| resource `service.instance.id` | `instance`: **a new UUID per process**, so aggregate by `service_name` only, never by `instance` |
| other resource attributes (`telemetry.sdk.*`, …) | only on `target_info` (which has `job`, not `service_name`) |

Live series (stand-in):
```
http_server_request_duration_seconds_count{http_request_method="GET", http_response_status_code="200",
  http_route="/ok", instance="1942ad18-…", job="obs-smoke", k8s_namespace_name="obs-smoke",
  k8s_pod_name="obs-smoke-677b7887f8-q587k", network_protocol_version="1.1",
  service_name="obs-smoke", service_version="0.1.0", url_scheme="http"}
```

The Collector's own metrics (job `otel-collector`, scraped from :8888) carry no `_total` suffix
(`otelcol_exporter_sent_spans`, …) and keep dotted label names (`service.name`, `otel.signal`,
`server.address`, `url.path`): Prometheus 3 keeps UTF-8 names on scrape. App series never have dots.

### Loki (OTLP, defaults kept)

| Kind | Names |
|---|---|
| Index labels | `service_name`, `k8s_namespace_name`, `k8s_pod_name`, `k8s_container_name` |
| Structured metadata | `trace_id`, `span_id`, `level`, `severity_text`, `service_version`, `k8s_pod_uid`, `k8s_container_restart_count`, `log_iostream`, `observed_timestamp`, `scope_name`, `scope_version`; Loki adds `detected_level` |
| Line | the original JSON line, unchanged (`| json` works) |

Query by trace: `{service_name=~".+"} | trace_id="<32 hex>"`. Errors: `{service_name="order"} | level="ERROR"`.
`query_range` returns one entry per distinct label + structured-metadata set, so with `trace_id` in
metadata nearly every line is its own entry; this is response shape, not index cardinality.

### Jaeger 2.23 (OTLP)

Resource attributes on spans: `service.name`, `service.version`, `k8s.pod.name`, `k8s.namespace.name`,
`service.instance.id`, `telemetry.*`. Server span name `GET /ok`; FastAPI adds internal `http send` spans.

## Jaeger API change (2.23)

The old search API is gone: `GET /api/services` and `GET /api/traces?service=…` return **404**.
Checked in the v2.23.0 source (`cmd/jaeger/internal/extension/jaegerquery/internal`).

| Need | Use |
|---|---|
| services | `GET /api/v3/services` |
| operations | `GET /api/v3/operations?service=<name>` (plain `service`, not `query.serviceName`) |
| search | `GET /api/v3/trace-summaries?query.serviceName=..&query.startTimeMin=<RFC3339>&query.startTimeMax=..&query.searchDepth=20` |
| search, failed only | add `query.attributes={"error":"true"}` (verified: returns only `GET /error` traces) |
| one trace, OTLP JSON | `GET /api/v3/traces/<id>` |
| one trace, classic span tree | `GET /api/traces/<id>` (still served) |
| service graph | `GET /api/dependencies?endTs=<ms>&lookback=<ms>` (still served; empty with one service, **verify on Dec 2**) |

## Queries (`deploy/observability/queries.yaml`)

| ID | Use |
|---|---|
| `jaeger.services`, `jaeger.operations` | health check, telemetry client |
| `jaeger.trace_summaries`, `jaeger.error_trace_summaries` | bundle capture, trace search |
| `jaeger.trace_otlp`, `jaeger.trace_legacy` | one trace (bundle / E-T evidence) |
| `jaeger.dependencies` | service graph. **SKIPPED: needs two services, verify on Dec 2** |
| `prom.request_rate`, `prom.error_ratio`, `prom.latency_p95` | E-M evidence; same expressions as the alert rules |
| `prom.error_ratio_by_version`, `prom.requests_by_version` | E-V version split |
| `prom.requests_by_pod_status` | per pod / route / status |
| `prom.alert_rules`, `prom.alert_rules_error`, `prom.active_alerts` | health check, alert poller |
| `prom.collector_throughput` | pipeline is moving data |
| `loki.labels`, `loki.service_logs`, `loki.error_logs`, `loki.logs_by_trace`, `loki.log_volume_by_level` | bundle capture, log clustering (E-L), trace to logs |

## Alert rules (`deploy/observability/prometheus/rules/standard.yaml`)

| Alert | Expression (per `service_name`) | for | Stand-in test |
|---|---|---|---|
| `HighErrorRate` | 5xx / all over `rate[1m]` > 0.05 | 1m | pending t+27 s, firing t+93 s (30 % errors) |
| `LatencyP95High` | `histogram_quantile(0.95, … rate[1m])` > 0.8 | 2m | pending t+33 s, firing t+148 s (60 % at 1.2 s) |

`activeAt` in `/api/v1/alerts` is when the alert went pending; it fires at `activeAt + for`.

## Pinned images (digests pulled 2026-12-01)

| Image | Digest |
|---|---|
| `otel/opentelemetry-collector-contrib:0.166.0` | `sha256:3e18fe04181de50bdd72e23ad4a4d6214b54351e63d496f1c58127cc4541ad7f` |
| `prom/prometheus:v3.16.0` | `sha256:e04987641b57704f408e31f6373ba4138ecf27cb4a165d24aabb6c38fddd0f06` |
| `grafana/loki:3.7.11` | `sha256:4c86f2ad5003304c8da84d29da2279b04eb999d716f8089c88e4fa4a44b0781e` |
| `jaegertracing/jaeger:2.23.0` | `sha256:3823829974ccfc2485d2e48b165579091f32295022ae80ca49704e2f4834116e` |
| `python:3.12.16-slim` (stand-in base) | `sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016` |

Manifests pin by tag; these are the digests those tags resolved to. Collector 0.166 renamed
components: use `otlp_grpc`, `otlp_http`, `file_log` (the old names still work but log deprecation warnings).

## Demo PC notes

- **Docker Desktop must be set to start at sign-in on the demo PC** (Settings → General → "Start
  Docker Desktop when you sign in"). When it is not running, `docker` and `kubectl` vanish from WSL:
  both are symlinks into `/mnt/wsl/docker-desktop`.
- After a WSL or Docker restart the kind node and every pod come back by themselves. Prometheus and
  Loki keep their data (PVCs). Jaeger starts empty.
- `kind load docker-image` fails for multi-arch images with Docker Desktop's containerd image store
  (`ctr: content digest … not found`). Either let the node pull the pinned tag, or import directly:
  `docker save <image> | docker exec -i roottrace-control-plane ctr -n k8s.io images import -`
  (`smoke/run.sh` does this automatically).
- Host ports bind 0.0.0.0 (kind-config, unchanged), so 9090/3100/16686 are reachable from the LAN.

## Changes on 2026-12-03 (SK)

### New-series counters: `created-timestamp-zero-ingestion`

**Problem (Dec 2 run):** a new pod's counter series starts at its first pushed sample, which already
counts the requests served before it. `rate()`/`increase()` need two samples, so those requests are
never seen and a new pod reads as quiet for its first minute. After the payment 1.5.0 rollout this
made order's 5xx onset look earlier than payment's.

**Option:** Prometheus 3.16 `--enable-feature=created-timestamp-zero-ingestion`. Its docs only list
scrape protocols (PrometheusProto, OpenMetrics), but in this version the OTLP receiver honours it as
well: the data point's `StartTimeUnixNano` is stored as a 0-valued sample. Checked against
`prometheus --help` in the container (other start-timestamp features: `st-storage`,
`use-start-timestamps`, and `st-synthesis`, which the docs say does not work for OTLP). Not used:
`st-storage` keeps start times without zero samples and would need `use-start-timestamps` to change
`rate()`. Applied in `deploy/observability/prometheus/deployment.yaml`; the PVC is kept.

**A/B** (delete one payment pod, the Deployment recreates it; query
`sum by (k8s_pod_name)(rate(http_server_request_duration_seconds_count{service_name="payment"}[1m]))`
at 15 s steps from the new pod's first sample). Only the new pod's column is shown.

| t after first sample (s) | A: before (pod j9z7w) | B: after (pod qblsw) |
|---|---|---|
| first raw sample | count = **4** at 01:47:29 | count = **0** at 01:52:55.337 (start time); first export (1) 8 s later |
| 0 | no value | no value |
| 15 | 0.268 | 0.031 |
| 30 | 0.491 | 0.102 |
| 45 | 0.704 | 0.172 |
| 60 | 0.874 | 0.302 |
| 75 | 1.127 | 0.527 |
| 90 | 1.108 | 0.490 |
| 120 | 0.993 | 0.114 |
| 180 | 0.611 | 0.582 |
| requests counted by the pod in 3 min | 164 | 68 |
| visible to `rate()`/`increase()` (last minus first sample) | 160: **4 lost** | 68: **0 lost** |

The flag removes the loss. The two pods got different traffic (order's keep-alive connections stay
on the older payment pod), so compare the "lost" rows, not the rates. Not fixed: `rate(...[1m])` still has no value at
the first sample and climbs over the first minute while its window fills. **For the scorer:** for
onsets of series that start inside the window (new pods, new versions), use the first error log line
or error trace, or `increase()` over a window that covers the series start, not the first non-zero
`rate[1m]` point. After a Prometheus restart, series that already existed are not affected.

### Jaeger retention

| | Before | After |
|---|---|---|
| `max_traces` | 30000 | **56000** |
| Memory limit / request | 512 Mi / 128 Mi | **768 Mi / 256 Mi**, `GOMEMLIMIT=640MiB` |
| Retention at 14-14.5 req/s at the gateway (one trace per request) | ~35 min | **~65 min** |
| Memory, measured (working set, `crictl stats`) | 121 MiB at ~9,700 traces, 161 MiB at ~13,800 | 104 MiB at ~6,900 traces (8 min after restart), 127 MiB at ~11,000 (13 min); projected ~575 MiB when full |

About 10 KiB per trace (4 to 7 spans) plus ~26 MiB base, so 56,000 traces is ~575 MiB. Retention
still depends on load: at 20 req/s it is ~47 min. Jaeger still loses everything on restart.

### Jaeger v3 search (verified 2026-12-03)

`GET /api/v3/traces` searches and returns **whole traces** (OTLP JSON), so the clients do not need
`/api/v3/trace-summaries`. Parameters: `query.service_name`, `query.start_time_min`,
`query.start_time_max` (RFC 3339, both required, 400 without), `query.search_depth` (max traces,
default 100; `query.num_traces` is an alias), `query.attributes` as a JSON object with string values
(`{"error":"true"}`). Unknown keys are **silently ignored** (`query.service=payment` returns every
service), and so is the map form `query.attributes[error]=true`. CamelCase spellings work too. No
match: HTTP 404 `{"error":{"httpCode":404,"message":"No traces found"}}`. `/api/dependencies` is
computed from the traces in memory: empty for any window Jaeger no longer holds, and it never has
postgres edges (database spans are client spans with no server span on the other side).

### Reading it from RootTrace

`backend/app/telemetry/` (clients and the TelemetrySource seam, see its README), Kubernetes as
roottrace-reader (`docs/rbac.md`). `make telemetry-probe` prints health and a summary.
