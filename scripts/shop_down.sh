#!/usr/bin/env bash
# Remove the load generator and ShopLite workloads, Services and ConfigMaps.
# The namespaces shop and loadgen stay. By default Postgres keeps its data (PVC postgres-data)
# and the Secret shoplite-db, so the next shop-up starts with the same database and passwords.
#   scripts/shop_down.sh            keep the PVC and the Secret
#   PURGE=1 scripts/shop_down.sh    remove those too: the next shop-up starts from an empty database
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=scripts/kube_common.sh
source "$ROOT/scripts/kube_common.sh"
cd "$ROOT"

command -v kubectl >/dev/null || die "kubectl not found"
assert_context

kc -n loadgen delete deployment/loadgen configmap/locustfile --ignore-not-found --wait
kc -n shop delete deployment,service,configmap -l app.kubernetes.io/part-of=shoplite \
  --ignore-not-found --wait
kc -n shop delete configmap/postgres-init --ignore-not-found --wait
if [[ ${PURGE:-} == 1 ]]; then
  echo "== PURGE=1: removing the Postgres PVC and the Secret"
  kc -n shop delete pvc/postgres-data secret/shoplite-db --ignore-not-found --wait
else
  echo "kept: pvc/postgres-data and secret/shoplite-db (PURGE=1 removes them)"
fi
kc -n shop get all,pvc 2>&1 || true
