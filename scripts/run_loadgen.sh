#!/usr/bin/env bash
# Drive ShopLite through its gateway with Locust, headless, and print the stats table.
#   scripts/run_loadgen.sh [SECONDS]        default 60
# Environment: HOST (default http://localhost:8101), USERS (default 20, about 15 requests/s),
# LOADGEN_SEED and LOADGEN_TASK_RATE (see apps/shoplite/loadgen/locustfile.py).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DURATION="${1:-60}"
HOST="${HOST:-http://localhost:8101}"
USERS="${USERS:-20}"

[[ $DURATION =~ ^[1-9][0-9]*$ ]] || { echo "run_loadgen: SECONDS must be a positive integer" >&2; exit 2; }
curl -fsS --max-time 3 -o /dev/null "$HOST/healthz" ||
  { echo "run_loadgen: no gateway answering at $HOST (make shoplite-up)" >&2; exit 1; }

echo "== $USERS users against $HOST for ${DURATION}s"
cd "$ROOT/apps/shoplite"
# A run with failed requests (expected when a release is bad) still counts as a finished run.
exec uv run locust -f loadgen/locustfile.py --headless --host "$HOST" \
  --users "$USERS" --spawn-rate "$USERS" --run-time "${DURATION}s" \
  --only-summary --stop-timeout 5 --exit-code-on-error 0
