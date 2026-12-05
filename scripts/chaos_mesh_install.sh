#!/usr/bin/env bash
# Install or upgrade Chaos Mesh into namespace chaos-mesh of the demo cluster, with the values
# in deploy/chaos-mesh/values.yaml, and wait until the controller and the daemon are Ready.
# Idempotent: a second run is a no-op helm upgrade. Run: make chaos-mesh-install.
#
# Version: the newest stable chart on 2026-12-05. Its Chart.yaml sets no kubeVersion limit and
# every object it renders uses GA APIs (apps/v1, admissionregistration.k8s.io/v1,
# apiextensions.k8s.io/v1, rbac/v1), checked with `helm template --kube-version 1.37.0`.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=scripts/kube_common.sh
source scripts/kube_common.sh

CHART_VERSION="${CHAOS_MESH_VERSION:-2.8.9}"
RELEASE=chaos-mesh
NAMESPACE=chaos-mesh
VALUES=deploy/chaos-mesh/values.yaml

assert_context
command -v helm >/dev/null || die "helm not found (make bootstrap)"

# The chart makes a new webhook certificate on every upgrade, which restarts both pods; so an
# upgrade runs only when the chart version or the values differ from the deployed release.
deployed_chart="$(helm --kube-context "$KUBECTX" -n "$NAMESPACE" list --deployed \
  --filter "^$RELEASE\$" -o json | sed -n 's/.*"chart":"\([^"]*\)".*/\1/p')"
same_values() {
  helm --kube-context "$KUBECTX" -n "$NAMESPACE" get values "$RELEASE" -o json \
    | uv run --no-project --quiet --with pyyaml python -c \
      'import json, sys, yaml; sys.exit(json.load(sys.stdin) != yaml.safe_load(open(sys.argv[1])))' "$VALUES"
}

if [[ $deployed_chart == "chaos-mesh-$CHART_VERSION" ]] && same_values; then
  echo "chaos-mesh $CHART_VERSION already deployed with $VALUES; not upgrading"
else
  helm repo add chaos-mesh https://charts.chaos-mesh.org --force-update >/dev/null
  helm repo update chaos-mesh >/dev/null
  helm upgrade --install "$RELEASE" chaos-mesh/chaos-mesh \
    --kube-context "$KUBECTX" \
    --namespace "$NAMESPACE" --create-namespace \
    --version "$CHART_VERSION" \
    -f "$VALUES" \
    --wait --timeout 6m
fi

kc -n "$NAMESPACE" rollout status deployment/chaos-controller-manager --timeout=180s
kc -n "$NAMESPACE" rollout status daemonset/chaos-daemon --timeout=180s
kc -n "$NAMESPACE" get pods -o wide
echo "chaos mesh $CHART_VERSION ready in namespace $NAMESPACE"
