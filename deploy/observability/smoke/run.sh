#!/usr/bin/env bash
# obs-smoke: deploy the stand-in, drive traffic, read everything back through the host ports.
#   run.sh ok      round trip: trace in Jaeger -> same trace's log line in Loki -> Prometheus series + labels
#   run.sh error   drive 5xx until HighErrorRate{service_name="obs-smoke"} is firing
#   run.sh slow    drive slow requests until LatencyP95High{service_name="obs-smoke"} is firing
set -euo pipefail

MODE="${1:-ok}"
CTX="${KUBECTX:-kind-roottrace}"
CLUSTER="${CLUSTER:-roottrace}"
IMAGE="roottrace-obs-smoke:0.1.0"
DIR="$(cd "$(dirname "$0")" && pwd)"
PROM="http://localhost:9090"
LOKI="http://localhost:3100"
JAEGER="http://localhost:16686"
SVC="obs-smoke"
K=(kubectl --context "$CTX" -n obs-smoke)

say() { printf '\n== %s\n' "$*"; }
die() { echo "obs-smoke: $*" >&2; exit 1; }

deploy() {
  say "build $IMAGE and load it into kind"
  docker build -q -t "$IMAGE" "$DIR" >/dev/null
  # kind load can fail with Docker Desktop's containerd image store ("content digest not found");
  # import the saved image straight into the node's containerd instead.
  kind load docker-image "$IMAGE" --name "$CLUSTER" >/dev/null 2>&1 ||
    docker save "$IMAGE" | docker exec -i "$CLUSTER-control-plane" ctr -n k8s.io images import - >/dev/null
  kubectl --context "$CTX" apply -f "$DIR/k8s.yaml"
  "${K[@]}" rollout restart deploy/obs-smoke >/dev/null   # picks up a rebuilt image with the same tag
  "${K[@]}" rollout status deploy/obs-smoke --timeout=120s
}

drive() { # mode rps seconds
  "${K[@]}" exec deploy/obs-smoke -- python /app/drive.py --mode "$1" --rps "$2" --seconds "$3"
}

stop_driver() { # the slim image has no pkill; match drive.py's argv via /proc
  "${K[@]}" exec deploy/obs-smoke -- python -c '
import os, signal
for p in filter(str.isdigit, os.listdir("/proc")):
    try:
        if b"/app/drive.py\0" in open(f"/proc/{p}/cmdline", "rb").read():
            os.kill(int(p), signal.SIGTERM)
    except OSError:
        pass' 2>/dev/null || true
}

wait_for() { # description seconds command...
  local what="$1" limit="$2"; shift 2
  local start=$SECONDS
  until "$@"; do
    (( SECONDS - start < limit )) || die "timed out after ${limit}s waiting for $what"
    sleep 5
  done
}

round_trip() {
  say "drive ok traffic: 10 req/s for 40 s"
  drive ok 10 40

  # Jaeger 2.23 serves search only on /api/v3 (legacy /api/services and /api/traces?service= are gone).
  local t0 t1 sums
  t0="$(date -u -d '-15 min' +%Y-%m-%dT%H:%M:%SZ)"; t1="$(date -u -d '+1 min' +%Y-%m-%dT%H:%M:%SZ)"
  say "Jaeger: GET /api/v3/trace-summaries?query.serviceName=$SVC"
  jaeger_has_trace() {
    sums="$(curl -sfG "$JAEGER/api/v3/trace-summaries" --data-urlencode "query.serviceName=$SVC" \
      --data-urlencode "query.startTimeMin=$t0" --data-urlencode "query.startTimeMax=$t1" \
      --data-urlencode "query.searchDepth=20")" &&
      [[ "$(jq '[.summaries[]? | select(.rootOperationName == "GET /ok")] | length' <<<"$sums")" -gt 0 ]]
  }
  wait_for "a trace in Jaeger" 60 jaeger_has_trace
  local tid
  tid="$(jq -r '[.summaries[] | select(.rootOperationName == "GET /ok")][0].traceId' <<<"$sums")"
  say "Jaeger: GET /api/v3/traces/$tid"
  curl -sf "$JAEGER/api/v3/traces/$tid" | jq '.result.resourceSpans[] |
    {resource: ([.resource.attributes[] | select(.key | test("^(service|k8s)\\.")) | {(.key): .value.stringValue}] | add),
     spans: [.scopeSpans[].spans[] | {name, kind, status_code: ([.attributes[]? | select(.key == "http.response.status_code") | .value.intValue][0])}]}'

  say "Loki: {service_name=\"$SVC\"} | trace_id=\"$tid\""
  local q lines
  q="{service_name=\"$SVC\"} | trace_id=\"$tid\""
  loki_has_line() {
    lines="$(curl -sfG "$LOKI/loki/api/v1/query_range" --data-urlencode "query=$q" \
      --data-urlencode "since=15m" --data-urlencode "limit=5")" &&
      [[ "$(jq '[.data.result[].values[]] | length' <<<"$lines")" -gt 0 ]]
  }
  wait_for "the log line in Loki" 90 loki_has_line
  jq '.data.result[] | {stream, line: .values[0][1]}' <<<"$lines"

  say "Prometheus: series http_server_request_duration_seconds_count{service_name=\"$SVC\"}"
  local series
  prom_has_series() {
    series="$(curl -sfG "$PROM/api/v1/series" \
      --data-urlencode "match[]=http_server_request_duration_seconds_count{service_name=\"$SVC\"}")" &&
      [[ "$(jq '.data | length' <<<"$series")" -gt 0 ]]
  }
  local start=$SECONDS
  until prom_has_series || (( SECONDS - start >= 60 )); do sleep 5; done
  if ! prom_has_series; then
    say "expected metric not found; http_* metric names Prometheus actually has:"
    curl -sf "$PROM/api/v1/label/__name__/values" | jq -r '.data[] | select(test("^http_"))'
    die "metric name or labels differ from the plan"
  fi
  jq '.data' <<<"$series"

  say "round trip OK: trace $tid found in Jaeger, Loki and (as series) Prometheus"
}

alert_until_firing() { # mode alertname rps
  local mode="$1" alert="$2" rps="$3" limit=330
  say "drive $mode traffic at $rps req/s; polling $PROM/api/v1/alerts for $alert{service_name=\"$SVC\"}"
  drive "$mode" "$rps" "$limit" >/dev/null 2>&1 &
  local driver=$! start=$SECONDS state="" last=""
  trap 'kill $driver 2>/dev/null || true' EXIT
  while (( SECONDS - start < limit )); do
    state="$(curl -sf "$PROM/api/v1/alerts" | jq -r --arg a "$alert" --arg s "$SVC" \
      '[.data.alerts[] | select(.labels.alertname == $a and .labels.service_name == $s) | .state][0] // "inactive"')"
    [[ "$state" != "$last" ]] && printf '  t+%3ds  %s\n' $((SECONDS - start)) "$state" && last="$state"
    [[ "$state" == firing ]] && break
    sleep 5
  done
  kill $driver 2>/dev/null || true
  trap - EXIT
  stop_driver
  [[ "$state" == firing ]] || die "$alert did not fire within ${limit}s"
  say "$alert firing after $((SECONDS - start)) s:"
  curl -sf "$PROM/api/v1/alerts" | jq --arg a "$alert" --arg s "$SVC" \
    '.data.alerts[] | select(.labels.alertname == $a and .labels.service_name == $s)'
}

deploy
case "$MODE" in
  ok) round_trip ;;
  error) alert_until_firing error HighErrorRate 20 ;;
  slow) alert_until_firing slow LatencyP95High 20 ;;
  *) die "unknown mode '$MODE' (ok, error, slow)" ;;
esac
