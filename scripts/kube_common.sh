#!/usr/bin/env bash
# Sourced by shop_up.sh, shop_down.sh, release_from_shop_repo.sh and setup_discounts.sh.
# Not run on its own.
CLUSTER="${CLUSTER:-roottrace}"
KUBECTX="kind-$CLUSTER"

die() { echo "${0##*/}: $*" >&2; exit 1; }

# Refuse to touch any cluster but the demo cluster.
assert_context() {
  local current
  current="$(kubectl config current-context 2>/dev/null)" || die "no current kubectl context"
  [[ $current == "$KUBECTX" ]] || die "current context is '$current', expected '$KUBECTX'; nothing changed"
}

# Every call names the context explicitly, so a later context switch cannot redirect it.
kc() { kubectl --context "$KUBECTX" "$@"; }

# The ShopLite release repository, next to this one unless RT_SHOP_REPO says otherwise.
SHOP_REPO="${RT_SHOP_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/shoplite}"

# "<short sha> <subject>" of the commit a release tag of SHOP_REPO points at.
tag_release() {
  git -C "$SHOP_REPO" log -1 --format='%h %s' "refs/tags/$1" -- 2>/dev/null ||
    die "no tag $1 in $SHOP_REPO"
}
