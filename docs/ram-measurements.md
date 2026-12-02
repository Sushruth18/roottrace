# RAM measurements

Owner: SK. Demo PC: Docker Desktop on WSL2, engine 14 CPUs / 15.6 GB. kind node `roottrace-control-plane`
(Kubernetes v1.37.0). The roadmap's real measurement (with ShopLite) is Dec 3; everything here is
**pipeline only, no ShopLite**.

How measured:
- node total: `docker stats --no-stream roottrace-control-plane` (what `make mem` prints)
- per container: `docker exec roottrace-control-plane crictl stats -o json`, `memory.workingSetBytes`
- Stand-in load: `deploy/observability/smoke/drive.py` inside the stand-in pod, 20 req/s

## 2026-12-01: observability stack (Collector 0.166.0, Prometheus 3.16.0, Loki 3.7.11, Jaeger 2.23.0)

| Time (UTC) | State | Node total | Collector | Loki | Jaeger | Prometheus | Stand-in | Scope |
|---|---|---|---|---|---|---|---|---|
| 02:24 | idle cluster, before `obs-up` | 623.5 MiB | – | – | – | – | – | pipeline only, no ShopLite |
| 02:35 | stack + stand-in under load (20 req/s, 60 % at 1.2 s) | 1.348 GiB | 85 MiB | 82 MiB | 32 MiB | 29 MiB | 45 MiB | pipeline only, no ShopLite |
| 02:38 | stack idle, right after load | 1.335 GiB | 90 MiB | 94 MiB | 40 MiB | 29 MiB | 47 MiB | pipeline only, no ShopLite |
| 09:51 | settled: 10 min without traffic | 1.102 GiB | 92 MiB | 68 MiB | 14 MiB | 29 MiB | 44 MiB | pipeline only, no ShopLite |

Notes:
- WSL restarted at 09:35 (outside this work). The kind node and every pod came back on their own,
  so the 09:51 row is 16 min after a fresh node start. Jaeger was empty after the restart (in-memory),
  then held about 600 traces (one per stand-in request). It is not a like-for-like continuation of the 02:38 row.
- Observability + stand-in working set, settled: **247 MiB** (203 MiB for the four components).
  Their limits total 2.3 GiB (Collector 256Mi, Prometheus 768Mi, Loki 512Mi, Jaeger 512Mi, stand-in 256Mi),
  so there is plenty of headroom. Prometheus is still small because it holds only hours of data.
- kube-system at 09:51: kube-apiserver 232, etcd 63, kube-controller-manager 51, kube-scheduler 24,
  coredns 2 × 13, kube-proxy 18, kindnet 12, local-path-provisioner 8 MiB: **434 MiB**.

## Where the node total goes (the ~710 MiB the containers did not explain)

On Dec 1 morning the node total rose by 725 MiB (623.5 MiB to 1.348 GiB), but the new containers'
working sets add up to only about 300 MiB. Re-measured at 09:51 (settled) from inside the node:

```
free -m (node)        total 15994  used 4127  free 5473  buff/cache 6732  available 11866
                      (this is the whole WSL2 VM, not the node: the container sees the host's /proc/meminfo)

node cgroup           memory.current 2349 MiB = anon 779 + file 1518 (active 284, inactive 1224) + kernel 45
docker stats          1.102 GiB  ≈ memory.current − inactive_file (2349 − 1224 = 1125 MiB)

by cgroup (current − inactive_file):
  pods (kubepods)     854 MiB   anon 612, active_file 216   ← container working sets sum to 681 MiB
  kubelet             ~112 MiB
  system.slice        164 MiB   containerd, systemd, journald
  rest of node        ~100 MiB  kernel and unattributed

top processes by RSS: kube-apiserver 308, otelcol-contrib 237, loki 158, kube-controller-manager 113,
  kubelet 100, prometheus 92, containerd 78, etcd 75, python (stand-in) 69, kube-scheduler 64,
  jaeger 62, coredns 61 + 60, kube-proxy 47, local-path-provisioner 40 MiB
  containerd-shim: 14 processes, 170 MiB together. Sum of RSS over all node processes: 1821 MiB.
```

What this confirms:
- **`docker stats` counts active page cache.** Its number equals `memory.current − inactive_file`, so
  recently used file pages (container image layers, Prometheus TSDB and Loki chunk files, Go binaries)
  are included. At 09:51 that is 284 MiB of active file cache, 216 MiB of it charged to pods.
- **Runtime overhead outside the containers is real and grows with pod count.** There is one
  containerd-shim per pod (14 shims, 170 MiB RSS), plus kubelet about 112 MiB and containerd 78 MiB.
  The five pods added today brought five more shims and pause containers.
- **RSS overstates.** It counts the mapped binary pages shared with the page cache. For example
  otelcol-contrib has 237 MiB RSS but a 92 MiB working set. Use working set (crictl) per container.

What I could not confirm:
- The exact split of yesterday's 725 MiB jump. I did not capture `memory.stat` at 02:24 or 02:35, and
  the 09:35 restart reset the node, so the before/after comparison cannot be redone exactly. The
  09:51 numbers fit "containers about 250 MiB + active file cache about 220 MiB + shims/pause for five
  pods", but that is an attribution, not a measurement of the original jump.
- Whether the active file cache would be reclaimed under memory pressure without harm. It normally
  is (it is cache), so `docker stats` likely overstates what the node truly needs. Not tested.

Budget view for Dec 3: plan against the node total from `docker stats` (the conservative number), and
watch container working sets for limits.
