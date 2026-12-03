#!/usr/bin/env bash
# Write token-based kubeconfigs for RootTrace's two ServiceAccounts (deploy/rbac/):
#   secrets/roottrace-reader.kubeconfig    secrets/roottrace-executor.kubeconfig
# Each holds the kind-roottrace API server address and CA, a bound token from
# `kubectl create token` (expires after DURATION, default 24h), and default namespace shop.
# Files are mode 600 under secrets/ (git-ignored). Tokens are never printed.
# Regenerate when they expire: make rbac-tokens.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=scripts/kube_common.sh
source scripts/kube_common.sh

NAMESPACE=shop
DURATION="${DURATION:-24h}"
OUT_DIR=secrets
SERVICE_ACCOUNTS=(roottrace-reader roottrace-executor)

assert_context

# Server and CA from the kind-roottrace cluster entry of the current kubeconfig.
cluster="$(kubectl config view -o jsonpath="{.contexts[?(@.name==\"$KUBECTX\")].context.cluster}")"
[[ -n $cluster ]] || die "context $KUBECTX has no cluster entry"
server="$(kubectl config view -o jsonpath="{.clusters[?(@.name==\"$cluster\")].cluster.server}")"
ca_data="$(kubectl config view --raw -o jsonpath="{.clusters[?(@.name==\"$cluster\")].cluster.certificate-authority-data}")"
[[ -n $server && -n $ca_data ]] || die "cluster $cluster has no server or certificate-authority-data"

mkdir -p "$OUT_DIR"
umask 077
for sa in "${SERVICE_ACCOUNTS[@]}"; do
  kc -n "$NAMESPACE" get serviceaccount "$sa" >/dev/null 2>&1 \
    || die "ServiceAccount $NAMESPACE/$sa is missing: run make rbac-up"
  token="$(kc -n "$NAMESPACE" create token "$sa" --duration="$DURATION")"
  [[ -n $token ]] || die "empty token for $sa"
  file="$OUT_DIR/$sa.kubeconfig"
  tmp="$(mktemp "$OUT_DIR/.$sa.XXXXXX")"
  cat >"$tmp" <<EOF
# RootTrace $sa: bound ServiceAccount token, expires after $DURATION
# (created $(date -u +%Y-%m-%dT%H:%M:%SZ)). Regenerate: make rbac-tokens
apiVersion: v1
kind: Config
clusters:
  - name: $cluster
    cluster:
      server: $server
      certificate-authority-data: $ca_data
users:
  - name: $sa
    user:
      token: $token
contexts:
  - name: $sa
    context:
      cluster: $cluster
      user: $sa
      namespace: $NAMESPACE
current-context: $sa
EOF
  unset token
  chmod 600 "$tmp"
  mv -f "$tmp" "$file"
  echo "wrote $file (mode 600, token valid $DURATION, server $server)"
done
git check-ignore -q "$OUT_DIR/${SERVICE_ACCOUNTS[0]}.kubeconfig" \
  || die "WARNING: $OUT_DIR/*.kubeconfig is not git-ignored"
