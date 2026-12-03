# RootTrace's Kubernetes identities

Owner: SK. Manifests: `deploy/rbac/`. Scripts: `scripts/make_kubeconfigs.sh`, `scripts/can_i_matrix.sh`.

RootTrace never uses the admin kubeconfig. The worker reads with **roottrace-reader**; the executor
(`backend/executor/`, Dec 8) is the only writer, as **roottrace-executor**. Both are ServiceAccounts in
namespace `shop`, bound by namespaced Roles, labelled `app.kubernetes.io/part-of: roottrace`.

```
make rbac-up       # apply deploy/rbac, then write secrets/roottrace-{reader,executor}.kubeconfig
make rbac-check    # kubectl auth can-i matrix vs the expected answers; writes docs/can-i-matrix.md
make rbac-tokens   # new 24 h tokens (same files)
```

All three check that the current context is `kind-roottrace` first.

## roottrace-reader

| Rule | Why |
|---|---|
| `pods`: get, list, watch | pod phase, readiness, restart counts, last termination reason (OOMKilled, exit code) |
| `pods/log`: get | the previous container's log after a crash (`previous=true`), which may never have reached Loki |
| `events`: get, list, watch | Kubernetes events (probe failures, OOM kills, scheduling); they expire after about 1 h |
| `services`, `endpoints`: get, list, watch | which pods back a Service; topology checks |
| `configmaps`: get, list, watch | configuration changes (the change watcher diffs ConfigMaps) |
| `apps/deployments`, `apps/replicasets`: get, list, watch | rollouts: image, revision, the `roottrace.io/commit` annotation |

Not granted: Secrets (not even get by name), any write verb, `pods/exec`, anything outside `shop`
(observability, kube-system, chaos-testing), nodes and namespaces (cluster-scoped).

## roottrace-executor

| Rule | Why |
|---|---|
| `apps/deployments`, `apps/deployments/scale`: get, patch; resourceNames gateway, auth, catalog, order, payment, inventory | `rollback_deployment` (patch the pod template back) and `scale_deployment`. postgres is not on the list |
| `apps/replicasets`: get, list | find the previous revision's pod template for a rollback |
| `configmaps`: get, patch; resourceNames order-config, catalog-config, payment-config, inventory-config | `revert_configmap`. gateway-config, auth-config and postgres-init are not on the list |

Not granted: create and delete of anything (so no deleting pods to "restart" them, no new objects),
`update` (patch only), Secrets, `pods/exec`, list or watch of Deployments and ConfigMaps, RBAC objects,
`serviceaccounts/token`, other namespaces. The executor cannot list pods; it verifies through
RootTrace's reader and the telemetry stores.

**Why neither role has create, and why the executor cannot list:** Kubernetes cannot restrict `create`
by `resourceNames` (the name is not known when the request is authorized), and `list`/`watch` with
`resourceNames` only works when the request names a single object (`fieldSelector=metadata.name=...`); a
plain list is refused. A `create` rule would therefore allow creating any object of that type, and a
`list` rule would have to cover the whole namespace. Both are left out; `get` by name is enough for
the executor.

## Tokens and kubeconfigs

- `scripts/make_kubeconfigs.sh` calls `kubectl create token <sa> -n shop --duration=24h` for each
  ServiceAccount and writes `secrets/roottrace-reader.kubeconfig` and
  `secrets/roottrace-executor.kubeconfig` (mode 600): the API server address and CA from the
  `kind-roottrace` entry of your kubeconfig, the bearer token, default namespace `shop`. Tokens are
  never printed. `secrets/*` and `*.kubeconfig` are git-ignored (`git check-ignore -v` confirms it).
- **Tokens expire after 24 hours.** Then every Kubernetes read fails with HTTP 401 and coverage shows
  Kubernetes as missing. Run `make rbac-tokens`. Recreating the cluster (`make cluster-down`,
  `cluster-up`) also changes the API server port and CA: run `make rbac-up` again.
- The ServiceAccounts have `automountServiceAccountToken: false`: nothing in the cluster runs as them.
- `backend/app/config.py`: `RT_K8S_KUBECONFIG` (default `secrets/roottrace-reader.kubeconfig`, from the
  repo root), `RT_K8S_NAMESPACE` (`shop`). The client (`app/telemetry/k8s.py`) refuses
  client-certificate, exec and auth-provider kubeconfigs, so the admin kubeconfig cannot be used by
  mistake, and it only sends GET requests.
- **Docker Compose (Dec 8):** the kubeconfigs point at `https://127.0.0.1:<port>`, kind's published
  port on the host. From inside a container 127.0.0.1 is the container itself. Options to check then:
  put the RootTrace containers on the `kind` Docker network and use
  `https://roottrace-control-plane:6443` (kind's API certificate should list the node's container
  name; verify with `openssl s_client`), or `host.docker.internal:<port>` (the certificate does not
  name it, so TLS verification would fail). Generate container kubeconfigs with a server override then;
  do not turn TLS verification off.

## The matrix

`make rbac-check` asks the API server (`kubectl auth can-i ... --as=system:serviceaccount:shop:<sa>`)
42 questions per identity and exits 1 if any answer differs from the table in
`scripts/can_i_matrix.sh`. The last run is in [can-i-matrix.md](can-i-matrix.md) (42 of 42 as expected
on 2026-12-03).

Spot checks with the generated kubeconfigs (2026-12-03):

| Command | reader | executor |
|---|---|---|
| `get pods` | listed | Forbidden: cannot list pods (as the role intends) |
| `get secrets` | Forbidden | Forbidden |
| `delete pod <payment pod> --dry-run=server` | Forbidden | Forbidden |
| `patch deployment payment --dry-run=server --type=merge -p '{"metadata":{"annotations":{...}}}'` | not tried | allowed; kubectl prints `patched`, and the annotation was not stored (server dry run) |
| `patch deployment postgres --dry-run=server` (same patch) | not tried | Forbidden (kubectl's GET of postgres is refused first) |
