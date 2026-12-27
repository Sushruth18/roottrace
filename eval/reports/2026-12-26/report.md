# Evaluation report: 20261225-gemini-3.5-flash-lite-6ce96ac

Hackathon prototype. Nothing here is a claim of significance.

|  |  |
|---|---|
| Evaluation | 20261225-gemini-3.5-flash-lite-6ce96ac |
| Report date | 2026-12-26 |
| Git | 6ce96ac |
| k | 2 |
| B1 token cap | 210,000 |
| RT model | gemini-3.5-flash-lite |
| RT prompt | investigate_v3 (795210d6e269) |
| A0 | Hypocenter without Gemini: no model, rules a0_rules_v3 |
| B1 model | gemini-3.5-flash-lite |
| B1 prompt | b1_rawlog_v2 (1d8a1f91d2fb) |
| B2 | Loudest service: no model, rules b2_loudest_v1 |

## Summary

Accuracy counts runs with a cause. A degraded, failed or not-run job is a miss. Cost is the list-price equivalent; the free tier billed 0.

B2 is judged fairly only on "right service" (M1b). It names the loudest service and cannot name a cause: its category is always "unknown". Every metric that needs a category or a confidence is n/a for it, not 0.

| Metric | RT | A0 | B1 | B2 |
|---|---|---|---|---|
| Answers per run | 2 | 1 | 2 | 1 |
| M1 top-1, test | 19 of 20 (95%) | 4 of 10 (40%) | 3 of 20 (15%) | n/a: names no cause |
| M1 top-1, dev | 0 of 0 | 0 of 0 | 0 of 0 | n/a: names no cause |
| M1 top-1, all | 19 of 20 (95%) | 4 of 10 (40%) | 3 of 20 (15%) | n/a: names no cause |
| M1b service, test | 19 of 20 (95%) | 4 of 10 (40%) | 12 of 20 (60%) | 3 of 10 (30%) |
| M1b service, dev | 0 of 0 | 0 of 0 | 0 of 0 | 0 of 0 |
| M1b service, all | 19 of 20 (95%) | 4 of 10 (40%) | 12 of 20 (60%) | 3 of 10 (30%) |
| M2 top-3, test | 19 of 20 (95%) | 4 of 10 (40%) | 3 of 20 (15%) | n/a: names no cause |
| M2 top-3, dev | 0 of 0 | 0 of 0 | 0 of 0 | n/a: names no cause |
| M2 top-3, all | 19 of 20 (95%) | 4 of 10 (40%) | 3 of 20 (15%) | n/a: names no cause |
| M5 cited IDs not in its input, before verification | 0 of 77 (0%) | 0 of 0 | 0 of 41 (0%) | 0 of 0 |
| M5 invented citations shown (target 0) | 0 | n/a: no citations | n/a: unverified | n/a: no citations |
| M5 invented IDs anywhere in the answers | 0 | n/a | n/a | n/a |
| M5 graded by a person: item supports the claim | supports 20 of 20 (100%), partly 0, no 0 (20 of 20 sampled graded) | n/a: no citations | not graded (B1) | n/a: no citations |
| M6 false positives on controls (target 0) | 0 of 0 | 0 of 0 | 0 of 0 | n/a: names no cause |
| M10 input tokens: mean / median / max | 12,748 / 13,032 / 15,075 | 0 / 0 / 0 | 71,306 / 89,308 / 124,780 | 0 / 0 / 0 |
| M10 output tokens: mean / median / max | 827 / 810 / 1,093 | 0 / 0 / 0 | 576 / 576 / 718 | 0 / 0 / 0 |
| M10 thinking tokens: mean / median / max | not reported | 0 / 0 / 0 | not reported | 0 / 0 / 0 |
| M11 cost per investigation: mean / median / max | $0.0059 / $0.0058 / $0.0072 | $0.0000 / $0.0000 / $0.0000 | $0.0228 / $0.0282 / $0.0392 | $0.0000 / $0.0000 / $0.0000 |
| M11 cost, total of the known | $0.1178; 0 unknown | $0.0000; 0 unknown | $0.4566; 0 unknown | $0.0000; 0 unknown |
| M12 failed Gemini calls | 4 of 24 (17%) | 0 of 0 | 2 of 22 (9%) | 0 of 0 |
| M12 retries | 4 | 0 | 2 | 0 |
| M12 calls blocked before sending | 1 | 0 | 0 | 0 |
| M12 degraded investigations | 0 | 0 | 0 | 0 |
| M12 failed runs | 0 | 0 | 0 | 0 |
| M12 not run (quota) | 0 | 0 | 0 | 0 |
| M12 no answer file | 0 | 0 | 0 | 0 |
| Injected calls (not in M12) | 0 | 0 | 0 | 0 |
| Latency s: mean / median / max | 4.5 / 3.3 / 14.5 | 0.2 / 0.2 / 0.3 | 4.6 / 4.6 / 8.4 | 0.0 / 0.0 / 0.1 |

## Controls

- RT: no-cause control correct 0 of 0; harmless change left alone 0 of 0
- A0: no-cause control correct 0 of 0; harmless change left alone 0 of 0
- B1: no-cause control correct 0 of 0; harmless change left alone 0 of 0
- B2: no-cause control correct n/a (names no cause); harmless change left alone 0 of 0

| run | system | status | rank 1 | truth | result | note |
|---|---|---|---|---|---|---|

## Input size per run (M10)

| run | RT pack, estimate | RT input | B1 input |
|---|---|---|---|
| r-20261223-002 | 11,745 | 15,075 | 124,582 |
| r-20261223-003 | 9,370 | 12,570 | 49,360 |
| r-20261223-004 | 10,041 | 13,273 | 89,541 |
| r-20261224-001 | 9,723 | 12,956 | 91,460 |
| r-20261224-002 | 7,600 | 10,736 | 2,353 |
| r-20261224-003 | 8,585 | 11,828 | 49,517 |
| r-20261224-004 | 11,584 | 14,901 | 124,780 |
| r-20261224-005 | 10,057 | 13,275 | 89,074 |
| r-20261224-006 | 9,928 | 13,107 | 91,338 |
| r-20261225-001 | 6,665 | 9,759 | 1,053 |

## Every run

| run | split | system | status | rank 1 (level) | correct | top 3 | invented / cited | tokens in / out | cost | latency s | degraded or failure |
|---|---|---|---|---|---|---|---|---|---|---|---|
| r-20261223-002 | test | RT | answered | payment / deployment_regression (high) | correct | yes | 0 of 5 | 15,075 / 912 | $0.0068 | 14.5 |  |
| r-20261223-002 | test | RT r2 | answered | payment / deployment_regression (high) | correct | yes | 0 of 4 | 15,075 / 883 | $0.0067 | 3.4 |  |
| r-20261223-002 | test | A0 | answered | payment / deployment_regression (medium) | correct | yes | 0 of 0 | 0 / 0 | $0.0000 | 0.2 |  |
| r-20261223-002 | test | B1 | answered | payment / config_error (high) | no | no | 0 of 3 | 124,582 / 585 | $0.0388 | 4.4 |  |
| r-20261223-002 | test | B1 r2 | answered | payment / unknown (high) | no | no | 0 of 3 | 124,582 / 613 | $0.0389 | 4.7 |  |
| r-20261223-002 | test | B2 | answered | order / unknown (low) | wrong service | - | 0 of 0 | 0 / 0 | $0.0000 | 0.1 |  |
| r-20261223-003 | test | RT | answered | order / memory_exhaustion (high) | correct | yes | 0 of 4 | 12,570 / 813 | $0.0058 | 3.4 |  |
| r-20261223-003 | test | RT r2 | answered | order / memory_exhaustion (high) | correct | yes | 0 of 4 | 12,570 / 785 | $0.0057 | 3.0 |  |
| r-20261223-003 | test | A0 | answered | gateway / unknown (low) | no | no | 0 of 0 | 0 / 0 | $0.0000 | 0.1 |  |
| r-20261223-003 | test | B1 | answered | order / dependency_unavailable (high) | no | no | 0 of 2 | 49,360 / 525 | $0.0161 | 4.5 |  |
| r-20261223-003 | test | B1 r2 | answered | order / dependency_unavailable (high) | no | no | 0 of 2 | 49,360 / 519 | $0.0161 | 8.4 |  |
| r-20261223-003 | test | B2 | answered | gateway / unknown (low) | wrong service | - | 0 of 0 | 0 / 0 | $0.0000 | 0.0 |  |
| r-20261223-004 | test | RT | answered | order / config_error (high) | correct | yes | 0 of 4 | 13,273 / 931 | $0.0063 | 3.1 |  |
| r-20261223-004 | test | RT r2 | answered | order / config_error (high) | correct | yes | 0 of 4 | 13,273 / 959 | $0.0064 | 3.0 |  |
| r-20261223-004 | test | A0 | answered | order / config_error (medium) | correct | yes | 0 of 0 | 0 / 0 | $0.0000 | 0.3 |  |
| r-20261223-004 | test | B1 | answered | payment / network_latency (high) | no | no | 0 of 1 | 89,541 / 533 | $0.0282 | 4.8 |  |
| r-20261223-004 | test | B1 r2 | answered | payment / unknown (high) | no | no | 0 of 3 | 89,541 / 619 | $0.0284 | 3.2 |  |
| r-20261223-004 | test | B2 | answered | order / unknown (low) | right service | - | 0 of 0 | 0 / 0 | $0.0000 | 0.0 |  |
| r-20261224-001 | test | RT | answered | inventory / pod_failure (high) | correct | yes | 0 of 4 | 12,956 / 811 | $0.0059 | 3.8 |  |
| r-20261224-001 | test | RT r2 | answered | inventory / pod_failure (high) | correct | yes | 0 of 3 | 12,956 / 745 | $0.0057 | 13.0 |  |
| r-20261224-001 | test | A0 | answered | order / unknown (low) | no | no | 0 of 0 | 0 / 0 | $0.0000 | 0.2 |  |
| r-20261224-001 | test | B1 | answered | inventory / pod_failure (high) | correct | yes | 0 of 3 | 91,460 / 686 | $0.0292 | 4.4 |  |
| r-20261224-001 | test | B1 r2 | answered | inventory / pod_failure (high) | correct | yes | 0 of 3 | 91,460 / 691 | $0.0292 | 6.4 |  |
| r-20261224-001 | test | B2 | answered | order / unknown (low) | wrong service | - | 0 of 0 | 0 / 0 | $0.0000 | 0.0 |  |
| r-20261224-002 | test | RT | answered | payment / network_latency (high) | correct | yes | 0 of 2 | 10,736 / 606 | $0.0047 | 2.9 |  |
| r-20261224-002 | test | RT r2 | answered | payment / network_latency (high) | correct | yes | 0 of 3 | 10,736 / 714 | $0.0050 | 3.0 |  |
| r-20261224-002 | test | A0 | answered | gateway / unknown (low) | no | no | 0 of 0 | 0 / 0 | $0.0000 | 0.1 |  |
| r-20261224-002 | test | B1 | answered | order / unknown (low) | no | no | 0 of 1 | 2,353 / 508 | $0.0020 | 2.2 |  |
| r-20261224-002 | test | B1 r2 | answered | order / unknown (low) | no | no | 0 of 1 | 2,353 / 517 | $0.0020 | 2.2 |  |
| r-20261224-002 | test | B2 | answered | gateway / unknown (low) | wrong service | - | 0 of 0 | 0 / 0 | $0.0000 | 0.0 |  |
| r-20261224-003 | test | RT | answered | order / memory_exhaustion (high) | correct | yes | 0 of 4 | 11,828 / 878 | $0.0057 | 4.1 |  |
| r-20261224-003 | test | RT r2 | answered | order / memory_exhaustion (high) | correct | yes | 0 of 4 | 11,828 / 777 | $0.0055 | 3.0 |  |
| r-20261224-003 | test | A0 | answered | gateway / unknown (low) | no | no | 0 of 0 | 0 / 0 | $0.0000 | 0.1 |  |
| r-20261224-003 | test | B1 | answered | order / dependency_unavailable (high) | no | no | 0 of 2 | 49,517 / 582 | $0.0163 | 4.8 |  |
| r-20261224-003 | test | B1 r2 | answered | order / dependency_unavailable (high) | no | no | 0 of 2 | 49,517 / 560 | $0.0163 | 5.3 |  |
| r-20261224-003 | test | B2 | answered | gateway / unknown (low) | wrong service | - | 0 of 0 | 0 / 0 | $0.0000 | 0.0 |  |
| r-20261224-004 | test | RT | answered | payment / deployment_regression (high) | correct | yes | 0 of 5 | 14,901 / 1,093 | $0.0072 | 6.9 |  |
| r-20261224-004 | test | RT r2 | answered | payment / deployment_regression (high) | correct | yes | 0 of 5 | 14,901 / 1,014 | $0.0070 | 3.8 |  |
| r-20261224-004 | test | A0 | answered | payment / deployment_regression (medium) | correct | yes | 0 of 0 | 0 / 0 | $0.0000 | 0.2 |  |
| r-20261224-004 | test | B1 | answered | payment / config_error (high) | no | no | 0 of 3 | 124,780 / 664 | $0.0391 | 4.4 |  |
| r-20261224-004 | test | B1 r2 | answered | payment / deployment_regression (high) | correct | yes | 0 of 3 | 124,780 / 697 | $0.0392 | 4.7 |  |
| r-20261224-004 | test | B2 | answered | payment / unknown (low) | right service | - | 0 of 0 | 0 / 0 | $0.0000 | 0.1 |  |
| r-20261224-005 | test | RT | answered | order / config_error (high) | correct | yes | 0 of 4 | 13,275 / 934 | $0.0063 | 3.5 |  |
| r-20261224-005 | test | RT r2 | answered | order / config_error (high) | correct | yes | 0 of 3 | 13,275 / 808 | $0.0060 | 3.1 |  |
| r-20261224-005 | test | A0 | answered | order / config_error (medium) | correct | yes | 0 of 0 | 0 / 0 | $0.0000 | 0.1 |  |
| r-20261224-005 | test | B1 | answered | payment / dependency_unavailable (medium) | no | no | 0 of 1 | 89,074 / 466 | $0.0279 | 4.6 |  |
| r-20261224-005 | test | B1 r2 | answered | payment / unknown (high) | no | no | 0 of 2 | 89,074 / 569 | $0.0281 | 4.8 |  |
| r-20261224-005 | test | B2 | answered | order / unknown (low) | right service | - | 0 of 0 | 0 / 0 | $0.0000 | 0.0 |  |
| r-20261224-006 | test | RT | answered | inventory / pod_failure (low) | correct | yes | 0 of 4 | 13,107 / 725 | $0.0057 | 3.5 |  |
| r-20261224-006 | test | RT r2 | answered | inventory / pod_failure (low) | correct | yes | 0 of 5 | 13,107 / 754 | $0.0058 | 3.0 |  |
| r-20261224-006 | test | A0 | answered | order / unknown (low) | no | no | 0 of 0 | 0 / 0 | $0.0000 | 0.2 |  |
| r-20261224-006 | test | B1 | answered | inventory / deployment_regression (high) | no | no | 0 of 3 | 91,338 / 718 | $0.0292 | 5.2 |  |
| r-20261224-006 | test | B1 r2 | answered | inventory / deployment_regression (high) | no | no | 0 of 3 | 91,338 / 625 | $0.0290 | 4.3 |  |
| r-20261224-006 | test | B2 | answered | order / unknown (low) | wrong service | - | 0 of 0 | 0 / 0 | $0.0000 | 0.0 |  |
| r-20261225-001 | test | RT | answered | payment / network_latency (high) | correct | yes | 0 of 3 | 9,759 / 737 | $0.0048 | 3.3 |  |
| r-20261225-001 | test | RT r2 | answered | order / network_latency (low) | no | no | 0 of 3 | 9,759 / 656 | $0.0046 | 2.8 |  |
| r-20261225-001 | test | A0 | answered | order / unknown (low) | no | no | 0 of 0 | 0 / 0 | $0.0000 | 0.1 |  |
| r-20261225-001 | test | B1 | answered | gateway / no_clear_fault (low) | no | no | 0 of 0 | 1,053 / 433 | $0.0014 | 6.1 |  |
| r-20261225-001 | test | B1 r2 | answered | gateway / no_clear_fault (low) | no | no | 0 of 0 | 1,053 / 406 | $0.0013 | 2.1 |  |
| r-20261225-001 | test | B2 | answered | order / unknown (low) | wrong service | - | 0 of 0 | 0 / 0 | $0.0000 | 0.0 |  |

## Misses and failures

| run | system | split | what | detail | answered | truth |
|---|---|---|---|---|---|---|
| r-20261223-002 | B1 | test | miss | wrong category | payment / config_error (high) | payment / deployment_regression |
| r-20261223-002 | B1 | test | miss | wrong category | payment / unknown (high) | payment / deployment_regression |
| r-20261223-002 | B2 | test | miss | wrong service | order / unknown (low) | payment / deployment_regression |
| r-20261223-003 | A0 | test | miss | wrong service | gateway / unknown (low) | order / memory_exhaustion |
| r-20261223-003 | B1 | test | miss | wrong category | order / dependency_unavailable (high) | order / memory_exhaustion |
| r-20261223-003 | B1 | test | miss | wrong category | order / dependency_unavailable (high) | order / memory_exhaustion |
| r-20261223-003 | B2 | test | miss | wrong service | gateway / unknown (low) | order / memory_exhaustion |
| r-20261223-004 | B1 | test | miss | wrong service | payment / network_latency (high) | order / config_error |
| r-20261223-004 | B1 | test | miss | wrong service | payment / unknown (high) | order / config_error |
| r-20261224-001 | A0 | test | miss | wrong service | order / unknown (low) | inventory / pod_failure |
| r-20261224-001 | B2 | test | miss | wrong service | order / unknown (low) | inventory / pod_failure |
| r-20261224-002 | A0 | test | miss | wrong service | gateway / unknown (low) | payment / network_latency |
| r-20261224-002 | B1 | test | miss | wrong service | order / unknown (low) | payment / network_latency |
| r-20261224-002 | B1 | test | miss | wrong service | order / unknown (low) | payment / network_latency |
| r-20261224-002 | B2 | test | miss | wrong service | gateway / unknown (low) | payment / network_latency |
| r-20261224-003 | A0 | test | miss | wrong service | gateway / unknown (low) | order / memory_exhaustion |
| r-20261224-003 | B1 | test | miss | wrong category | order / dependency_unavailable (high) | order / memory_exhaustion |
| r-20261224-003 | B1 | test | miss | wrong category | order / dependency_unavailable (high) | order / memory_exhaustion |
| r-20261224-003 | B2 | test | miss | wrong service | gateway / unknown (low) | order / memory_exhaustion |
| r-20261224-004 | B1 | test | miss | wrong category | payment / config_error (high) | payment / deployment_regression |
| r-20261224-005 | B1 | test | miss | wrong service | payment / dependency_unavailable (medium) | order / config_error |
| r-20261224-005 | B1 | test | miss | wrong service | payment / unknown (high) | order / config_error |
| r-20261224-006 | A0 | test | miss | wrong service | order / unknown (low) | inventory / pod_failure |
| r-20261224-006 | B1 | test | miss | wrong category | inventory / deployment_regression (high) | inventory / pod_failure |
| r-20261224-006 | B1 | test | miss | wrong category | inventory / deployment_regression (high) | inventory / pod_failure |
| r-20261224-006 | B2 | test | miss | wrong service | order / unknown (low) | inventory / pod_failure |
| r-20261225-001 | RT | test | miss | wrong service | order / network_latency (low) | payment / network_latency |
| r-20261225-001 | A0 | test | miss | wrong service | order / unknown (low) | payment / network_latency |
| r-20261225-001 | B1 | test | miss | wrong service | gateway / no_clear_fault (low) | payment / network_latency |
| r-20261225-001 | B1 | test | miss | wrong service | gateway / no_clear_fault (low) | payment / network_latency |
| r-20261225-001 | B2 | test | miss | wrong service | order / unknown (low) | payment / network_latency |

## Earlier attempts replaced by --resume

| run | system | status | reason | calls |
|---|---|---|---|---|
| r-20261224-004 | B1 | not_run_quota | not run (quota): quota | 0 |
| r-20261224-004 | B1 | not_run_quota | not run (quota): quota | 0 |
| r-20261224-004 | RT | not_run_quota | quota | 1 |
| r-20261224-005 | B1 | not_run_quota | not run (quota): quota | 0 |
| r-20261224-005 | B1 | not_run_quota | not run (quota): quota | 0 |
| r-20261224-005 | RT | not_run_quota | not run (quota): quota | 0 |
| r-20261224-005 | RT | not_run_quota | not run (quota): quota | 0 |
| r-20261224-006 | B1 | not_run_quota | not run (quota): quota | 0 |
| r-20261224-006 | B1 | not_run_quota | not run (quota): quota | 0 |
| r-20261224-006 | RT | not_run_quota | not run (quota): quota | 0 |
| r-20261224-006 | RT | not_run_quota | not run (quota): quota | 0 |
| r-20261225-001 | B1 | not_run_quota | not run (quota): quota | 0 |
| r-20261225-001 | B1 | not_run_quota | not run (quota): quota | 0 |
| r-20261225-001 | RT | not_run_quota | not run (quota): quota | 0 |
| r-20261225-001 | RT | not_run_quota | not run (quota): quota | 0 |

## Excluded at capture, not scored

None.

## B1's limitation

B1 sees only the ERROR/CRITICAL log lines the bundle kept (at most 500 per service) plus the alert list: no metrics, traces, Kubernetes events, topology or change history; truncation drops older lines; cost grows with log volume; its line references are not verified. In this set, 4 of 12 bundles give it 2 lines or fewer.

## Threats to validity

- Small n: one run moves a rate by many points (10 runs). No significance is claimed.
- Synthetic application.
- Our own ground truth.
- The model is not deterministic.
- Answers per run: RT 2, A0 1, B1 2, B2 1. Every answer counts in a rate, and answers to the same run are not independent, so repeating does not make the sample larger.
- RT and B1 on Flash-Lite, not the configured Flash.
- Latency on a bundle is pipeline latency, not time saved for a person.
- B1 sees only the ERROR/CRITICAL lines the bundle kept (1 of 10 bundles give it 2 lines or fewer).
- B2 is judged fairly only on "right service" (M1b). It names the loudest service and cannot name a cause: its category is always "unknown". Every metric that needs a category or a confidence is n/a for it, not 0.

## Prompts

- RT: [investigate_v3](../../../backend/app/ai/prompts/investigate_v3.md)
- B1: [b1_rawlog_v2](../../systems/b1_rawlog_v2.md)
- No prompt, fixed rules: [A0 a0_rules_v3, B2 b2_loudest_v1](../../../docs/eval/a0-b2-baselines.md)
