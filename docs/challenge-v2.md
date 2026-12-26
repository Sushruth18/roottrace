# Challenge the diagnosis: the held-out v2 recordings

One run of `scripts/challenge_v2.py` on the 10 recordings of set `v2` (`eval/runs.yaml`), with the rules of
[challenge.md](challenge.md) unchanged. Right answers: `eval/ground_truth`. Each right answer is compared with
every other service and cause; better, equal or worse is what the screen would show. No AI is called.

## Counts

| better | equal | worse | cannot compare | comparisons |
|---|---|---|---|---|
| 538 | 0 | 0 | 92 | 630 |

## Per run

| Recording | Right answer | Score | better | equal | worse | cannot compare |
|---|---|---|---|---|---|---|
| r-20261223-002 | payment / deployment_regression | 4 | 55 | 0 | 0 | 8 |
| r-20261223-003 | order / memory_exhaustion | 3 | 53 | 0 | 0 | 10 |
| r-20261223-004 | order / config_error | 4 | 55 | 0 | 0 | 8 |
| r-20261224-001 | inventory / pod_failure | 4 | 53 | 0 | 0 | 10 |
| r-20261224-002 | payment / network_latency | 4 | 53 | 0 | 0 | 10 |
| r-20261224-003 | order / memory_exhaustion | 3 | 53 | 0 | 0 | 10 |
| r-20261224-004 | payment / deployment_regression | 4 | 55 | 0 | 0 | 8 |
| r-20261224-005 | order / config_error | 4 | 55 | 0 | 0 | 8 |
| r-20261224-006 | inventory / pod_failure | 3 | 53 | 0 | 0 | 10 |
| r-20261225-001 | payment / network_latency | 4 | 53 | 0 | 0 | 10 |
| Total | | | 538 | 0 | 0 | 92 |

## Every pair where the right answer does worse or only as well

- none

## Better by one sign only

- r-20261223-003, right order/memory_exhaustion (3) against gateway/cpu_saturation (2)
- r-20261223-003, right order/memory_exhaustion (3) against order/pod_failure (2)
- r-20261224-003, right order/memory_exhaustion (3) against gateway/cpu_saturation (2)
- r-20261224-003, right order/memory_exhaustion (3) against order/pod_failure (2)
- r-20261224-006, right inventory/pod_failure (3) against payment/dependency_unavailable (2)
- r-20261224-006, right inventory/pod_failure (3) against inventory/memory_exhaustion (2)
- r-20261225-001, right payment/network_latency (4) against order/cpu_saturation (3)

## Limits

- The recordings were held out, but every right answer also appears among the 12 practice runs, and v2
  has no "no clear fault" run.
- In 7 comparisons the right answer led by only one sign.
- CPU saturation, dependency unavailable, database connectivity and database slow query are not tested
  as right answers.
- Where a ground truth accepted several causes, the first listed counted as the right answer and the
  others were not counted as wrong ones. No v2 run did.
