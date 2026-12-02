#!/usr/bin/env bash
# Build one ShopLite image per service at its default version, plus payment 1.5.0 and catalog 2.3.1.
#   scripts/build_images.sh            build shoplite:<service>-<version>
#   scripts/build_images.sh --load     also import them into the kind cluster
# Versions come from DEFAULT_VERSIONS in apps/shoplite/shoplite/config.py.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONTEXT="$ROOT/apps/shoplite"
CLUSTER="${CLUSTER:-roottrace}"
EXTRA=("payment 1.5.0" "catalog 2.3.1")

die() { echo "build_images: $*" >&2; exit 1; }

LOAD=0
case "${1:-}" in
  "") ;;
  --load) LOAD=1 ;;
  *) die "usage: $0 [--load]" ;;
esac

mapfile -t BUILDS < <(
  uv run --project "$CONTEXT" python -c '
from shoplite.config import DEFAULT_VERSIONS
for service, version in DEFAULT_VERSIONS.items():
    print(service, version)'
)
[[ ${#BUILDS[@]} -gt 0 ]] || die "could not read the default versions"
BUILDS+=("${EXTRA[@]}")

TAGS=()
for build in "${BUILDS[@]}"; do
  read -r service version <<<"$build"
  tag="shoplite:$service-$version"
  echo "== build $tag"
  docker build --quiet --file "$CONTEXT/Dockerfile" \
    --build-arg "SERVICE_NAME=$service" --build-arg "SERVICE_VERSION=$version" \
    --tag "$tag" "$CONTEXT" >/dev/null
  TAGS+=("$tag")
done

if ((LOAD)); then
  # kind load docker-image fails with Docker Desktop's containerd image store
  # ("content digest not found"), so import into the node's containerd directly.
  for tag in "${TAGS[@]}"; do
    echo "== load $tag into $CLUSTER"
    docker save "$tag" | docker exec -i "$CLUSTER-control-plane" ctr -n k8s.io images import - >/dev/null
  done
fi

echo "built: ${TAGS[*]}"
