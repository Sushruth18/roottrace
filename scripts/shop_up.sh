#!/usr/bin/env bash
# Deploy ShopLite (namespace shop) and its load generator (namespace loadgen) to kind.
#   scripts/shop_up.sh            idempotent: a second run on the same commit changes nothing
#   SKIP_BUILD=1 scripts/shop_up.sh   reuse the images already in the node
# Passwords are generated into the Secret shoplite-db on first run, never written to a file.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=scripts/kube_common.sh
source "$ROOT/scripts/kube_common.sh"
cd "$ROOT"

command -v kubectl >/dev/null || die "kubectl not found"
assert_context

# The Deployments pin the default versions; stop early if the code has moved on.
check_versions() {
  local service version
  while read -r service version; do
    grep -q "image: shoplite:$service-$version\$" "deploy/shop/$service.yaml" ||
      die "deploy/shop/$service.yaml does not use shoplite:$service-$version (DEFAULT_VERSIONS changed)"
  done < <(uv run --project apps/shoplite python -c '
from shoplite.config import DEFAULT_VERSIONS
for service, version in DEFAULT_VERSIONS.items():
    print(service, version)')
}
check_versions
# The healthy inventory is release 1.7.0 of the shop repository: its annotation names that commit.
inventory_release="$(tag_release inventory-1.7.0)"

if [[ -z ${SKIP_BUILD:-} ]]; then
  echo "== images"
  bash scripts/build_images.sh --load
fi

echo "== namespaces"
for ns in shop loadgen; do
  kc get namespace "$ns" >/dev/null 2>&1 || kc create namespace "$ns"
done

echo "== secret shoplite-db"
if kc -n shop get secret shoplite-db >/dev/null 2>&1; then
  echo "exists, kept"
else
  kc -n shop create secret generic shoplite-db \
    --from-literal=postgres="$(openssl rand -hex 16)" \
    --from-literal=catalog="$(openssl rand -hex 16)" \
    --from-literal=inventory="$(openssl rand -hex 16)" \
    --from-literal=order="$(openssl rand -hex 16)" >/dev/null
  echo "created"
fi

echo "== postgres init scripts"
kc -n shop create configmap postgres-init --dry-run=client -o yaml \
  --from-file=01-init.sql=apps/shoplite/sql/init.sql \
  --from-file=02-seed.sql=apps/shoplite/sql/seed.sql \
  --from-file=03-roles.sh=deploy/shop/initdb/03-roles.sh |
  kc -n shop apply -f -

echo "== shop"
# The last commit that touched ShopLite, not HEAD: unrelated commits must not roll the pods.
commit="$(git log -1 --format=%h -- apps/shoplite)"
[[ -n $commit ]] || die "no commit touches apps/shoplite yet"
escaped="$(printf '%s' "$inventory_release" | sed 's/[&|\\]/\\&/g')"
kc kustomize deploy/shop |
  sed -e "s/@COMMIT@/$commit/" -e "s|@INVENTORY_RELEASE@|$escaped|" |
  kc apply -f -
kc -n shop rollout status deploy/postgres --timeout=300s
for service in gateway auth catalog order payment inventory; do
  kc -n shop rollout status "deploy/$service" --timeout=300s
done
kc -n shop wait --for=condition=Available deploy --all --timeout=60s

echo "== loadgen"
kc -n loadgen create configmap locustfile --dry-run=client -o yaml \
  --from-file=locustfile.py=apps/shoplite/loadgen/locustfile.py | kc -n loadgen apply -f -
kc apply -k deploy/loadgen
kc -n loadgen rollout status deploy/loadgen --timeout=300s

echo "== status"
kc -n shop get pods -o wide
kc -n loadgen get pods
echo "== products through http://localhost:8080"
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fsS --max-time 5 "http://localhost:8080/api/products?category=sports" | head -c 300; then
    echo
    exit 0
  fi
  sleep 3
done
die "the gateway did not answer on http://localhost:8080"
