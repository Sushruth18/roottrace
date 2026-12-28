#!/usr/bin/env bash
# Release one service from a tag of the ShopLite repository (../shoplite). Run by a person.
#   scripts/release_from_shop_repo.sh <service> <tag>                e.g. inventory inventory-1.8.0
#   scripts/release_from_shop_repo.sh <service> <tag> --build-only   build and load, deploy nothing
# The image is built from the tag's files, never from the working folder. The Deployment gets the
# image and the tag's commit (roottrace.io/commit) in one patch.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=scripts/kube_common.sh
source "$ROOT/scripts/kube_common.sh"

usage() { die "usage: $0 <service> <tag> [--build-only]"; }
[[ $# == 2 || ($# == 3 && $3 == --build-only) ]] || usage
service=$1 tag=$2 build_only=${3:-}

assert_context
[[ $tag =~ ^"$service"-([0-9]+\.[0-9]+\.[0-9]+)$ ]] || die "the tag must be $service-<x.y.z>, not $tag"
version=${BASH_REMATCH[1]}
release="$(tag_release "$tag")"
image="shoplite:$tag"

echo "== build $image from $release"
git -C "$SHOP_REPO" archive --format=tar "$tag" |
  docker build --quiet --build-arg "SERVICE_NAME=$service" --build-arg "SERVICE_VERSION=$version" \
    --tag "$image" - >/dev/null

echo "== load $image into $CLUSTER"
# As in build_images.sh: kind load docker-image fails with Docker Desktop's containerd image store.
docker save "$image" | docker exec -i "$CLUSTER-control-plane" ctr -n k8s.io images import - >/dev/null

if [[ -n $build_only ]]; then
  echo "built and loaded $image; no deployment changed"
  exit 0
fi

echo "== deploy/$service"
patch="$(python3 -c '
import json, sys
service, image, release = sys.argv[1:]
print(json.dumps({"spec": {"template": {
    "metadata": {"annotations": {"roottrace.io/commit": release}},
    "spec": {"containers": [{"name": service, "image": image}]}}}}))' "$service" "$image" "$release")"
kc -n shop patch deployment "$service" --type strategic -p "$patch"
kc -n shop rollout status "deployment/$service" --timeout=300s
