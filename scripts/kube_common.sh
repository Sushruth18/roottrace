#!/usr/bin/env bash
# Sourced by shop_up.sh and shop_down.sh. Not run on its own.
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
