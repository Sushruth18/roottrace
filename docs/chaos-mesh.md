# Chaos Mesh on the demo cluster

Installed 2026-12-05 with `make chaos-mesh-install` (scripts/chaos_mesh_install.sh, values
deploy/chaos-mesh/values.yaml). Used by scenario S4 (chaos/README.md).

## Versions

| | version |
|---|---|
| Kubernetes (kind node) | v1.37.0, containerd 2.3.4 |
| kubectl client | v1.36.1 |
| helm | v3.22.1 |
| chart chaos-mesh/chaos-mesh | 2.8.9 (app 2.8.9), newest stable on 2026-12-05 |

Compatibility: the chart's Chart.yaml has no `kubeVersion` limit and its README has no version
table. `helm template --kube-version 1.37.0` renders only GA APIs (apps/v1,
admissionregistration.k8s.io/v1, apiextensions.k8s.io/v1, rbac.authorization.k8s.io/v1), the
install went through, and both pods became Ready in under a minute. The S4 manifest validates
against the installed NetworkChaos CRD schema (v1alpha1).

## Values (differences from the chart)

- `chaosDaemon.runtime: containerd`, `socketPath: /run/containerd/containerd.sock` (kind).
- `controllerManager.replicaCount: 1` (default 3).
- `controllerManager.enableFilterNamespace: false` (the default). The chart does not require
  it; with it on, every target namespace would need the annotation
  `chaos-mesh.org/inject=enabled`, which the reader could see on namespace `shop`.
- `dashboard.create: false`, `dnsServer.create: false` (no UI, no DNSChaos).

The install is idempotent: it upgrades only when the chart version or the values differ from
the deployed release, because each upgrade makes a new webhook certificate and restarts both
pods.

## Memory (2026-12-05, docker stats / crictl stats, no metrics-server)

| | |
|---|---|
| chaos-controller-manager working set | 31.5 MiB |
| chaos-daemon working set | 10.1 MiB |
| kind node, before install | 2.479 GiB |
| kind node, after install (settled) | 2.852 GiB |

The node grew by more than the two containers (about 370 MiB against 42 MiB): image layers in
the page cache and the controller restart during the first idempotency test count there.

## Visibility

`make rbac-check` (docs/can-i-matrix.md) asserts that roottrace-reader and roottrace-executor
cannot get/list events or NetworkChaos in `chaos-testing` or `chaos-mesh`, cannot list
NetworkChaos in any namespace, cannot list the PodNetworkChaos objects Chaos Mesh writes in
`shop`, and cannot create NetworkChaos. 55 of 55 rows as expected on 2026-12-05.

## Removing

`helm --kube-context kind-roottrace -n chaos-mesh uninstall chaos-mesh` removes the pods;
the CRDs stay (Helm never deletes CRDs). Delete any NetworkChaos first, or its finalizer
blocks once the controller is gone.
