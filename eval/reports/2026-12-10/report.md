# Evaluation report: 20261208-gemini-3.5-flash-lite-3f798fe

Hackathon prototype. Nothing here is a claim of significance.

|  |  |
|---|---|
| Evaluation | 20261208-gemini-3.5-flash-lite-3f798fe |
| Report date | 2026-12-10 |
| Git | 3f798fe, ef22e02, 06997f6 |
| k | 1 |
| B1 token cap | 210,000 |
| RT model | gemini-3.5-flash-lite |
| RT prompt | investigate_v1 (a04c24ed8502) |
| B1 model | gemini-3.5-flash-lite |
| B1 prompt | b1_rawlog_v1 (63b2d0cee319) |

## Summary

Accuracy counts runs with a cause. A degraded, failed or not-run job is a miss. Cost is the list-price equivalent; the free tier billed 0.

| Metric | RT | B1 |
|---|---|---|
| M1 top-1, test | 3 of 5 (60%) | 0 of 5 (0%) |
| M1 top-1, dev | 3 of 5 (60%) | 1 of 5 (20%) |
| M1 top-1, all | 6 of 11 (55%) | 1 of 11 (9%) |
| M1b service, test | 4 of 5 (80%) | 3 of 5 (60%) |
| M1b service, dev | 4 of 5 (80%) | 3 of 5 (60%) |
| M1b service, all | 8 of 11 (73%) | 6 of 11 (55%) |
| M2 top-3, test | 3 of 5 (60%) | 0 of 5 (0%) |
| M2 top-3, dev | 3 of 5 (60%) | 1 of 5 (20%) |
| M2 top-3, all | 6 of 11 (55%) | 1 of 11 (9%) |
| M5 cited IDs not in its input, before verification | 0 of 42 (0%) | 0 of 24 (0%) |
| M5 invented citations shown (target 0) | 0 | n/a: unverified |
| M5 invented IDs anywhere in the answers | 0 | n/a |
| M5 graded by a person: item supports the claim | supports 16 of 20 (80%), partly 4, no 0 (20 of 20 sampled graded) | not graded (B1) |
| M6 false positives on controls (target 0) | 1 of 2 (50%) | 1 of 2 (50%) |
| M10 input tokens: mean / median / max | 11,260 / 11,574 / 13,974 | 59,126 / 68,890 / 124,312 |
| M10 output tokens: mean / median / max | 788 / 768 / 1,037 | 581 / 578 / 771 |
| M10 thinking tokens: mean / median / max | not reported | not reported |
| M11 cost per investigation: mean / median / max | $0.0053 / $0.0052 / $0.0068 | $0.0192 / $0.0221 / $0.0392 |
| M11 cost, total of the known | $0.0642; 0 unknown | $0.2303; 0 unknown |
| M12 failed Gemini calls | 27 of 39 (69%) | 1 of 13 (8%) |
| M12 retries | 19 | 1 |
| M12 calls blocked before sending | 0 | 0 |
| M12 degraded investigations | 0 | 0 |
| M12 failed runs | 0 | 0 |
| M12 not run (quota) | 0 | 0 |
| M12 no answer file | 0 | 0 |
| Injected calls (not in M12) | 0 | 0 |
| Latency s: mean / median / max | 19.8 / 3.4 / 106.8 | 3.9 / 4.0 / 5.9 |

## Controls

- RT: no-cause control correct 1 of 1 (100%); harmless change left alone 0 of 1 (0%)
- B1: no-cause control correct 0 of 1 (0%); harmless change left alone 0 of 1 (0%)

| run | system | status | rank 1 | truth | result | note |
|---|---|---|---|---|---|---|
| r-20261207-001 | RT | answered | order / dependency_unavailable (low) | no_clear_fault | correct |  |
| r-20261207-001 | B1 | answered | payment / dependency_unavailable (medium) | no_clear_fault | FALSE POSITIVE |  |
| r-20261207-002 | RT | answered | catalog / deployment_regression (medium) | payment / network_latency; harmless change on catalog | no, FALSE POSITIVE, harmless change BLAMED | harmless change marked likely_causal; rank 1 blames the harmless change's service; an action targets the harmless change's service |
| r-20261207-002 | B1 | answered | catalog / pod_failure (low) | payment / network_latency; harmless change on catalog | no, harmless change BLAMED | rank 1 blames the harmless change's service; an action targets the harmless change's service; verdicts n/a (no change history) |

## Input size per run (M10)

| run | RT pack, estimate | RT input | B1 input |
|---|---|---|---|
| r-20261205-001 | 11,101 | 13,974 | 124,297 |
| r-20261205-002 | 9,094 | 11,910 | 91,117 |
| r-20261205-003 | 5,784 | 8,445 | 654 |
| r-20261206-002 | 9,437 | 12,335 | 89,093 |
| r-20261206-003 | 10,168 | 13,035 | 124,312 |
| r-20261206-004 | 9,425 | 12,189 | 90,966 |
| r-20261206-005 | 5,839 | 8,517 | 690 |
| r-20261206-007 | 9,254 | 12,049 | 88,682 |
| r-20261206-008 | 8,136 | 10,959 | 49,098 |
| r-20261206-009 | 8,380 | 11,239 | 49,036 |
| r-20261207-001 | 6,881 | 9,660 | 836 |
| r-20261207-002 | 8,044 | 10,802 | 732 |

## Every run

| run | split | system | status | rank 1 (level) | correct | top 3 | invented / cited | tokens in / out | cost | latency s | degraded or failure |
|---|---|---|---|---|---|---|---|---|---|---|---|
| r-20261205-001 | dev | RT | answered | payment / deployment_regression (high) | correct | yes | 0 of 4 | 13,974 / 1,037 | $0.0068 | 3.8 |  |
| r-20261205-001 | dev | B1 | answered | payment / deployment_regression (high) | correct | yes | 0 of 3 | 124,297 / 771 | $0.0392 | 5.2 |  |
| r-20261205-002 | dev | RT | answered | inventory / pod_failure (high) | correct | yes | 0 of 4 | 11,910 / 663 | $0.0052 | 2.8 |  |
| r-20261205-002 | dev | B1 | answered | inventory / deployment_regression (high) | no | no | 0 of 3 | 91,117 / 667 | $0.0290 | 5.9 |  |
| r-20261205-003 | dev | RT | answered | order / cpu_saturation (medium) | no | no | 0 of 3 | 8,445 / 620 | $0.0041 | 2.9 |  |
| r-20261205-003 | dev | B1 | answered | order / unknown (low) | no | no | 0 of 0 | 654 / 328 | $0.0010 | 1.8 |  |
| r-20261206-002 | dev | RT | answered | order / config_error (high) | correct | yes | 0 of 3 | 12,335 / 878 | $0.0059 | 3.6 |  |
| r-20261206-002 | dev | B1 | answered | payment / dependency_unavailable (high) | no | no | 0 of 3 | 89,093 / 579 | $0.0282 | 4.0 |  |
| r-20261206-003 | test | RT | answered | payment / deployment_regression (high) | correct | yes | 0 of 3 | 13,035 / 906 | $0.0062 | 3.4 |  |
| r-20261206-003 | test | B1 | answered | payment / config_error (high) | no | no | 0 of 3 | 124,312 / 693 | $0.0390 | 5.0 |  |
| r-20261206-004 | test | RT | answered | inventory / pod_failure (high) | correct | yes | 0 of 5 | 12,189 / 876 | $0.0058 | 3.4 |  |
| r-20261206-004 | test | B1 | answered | inventory / deployment_regression (high) | no | no | 0 of 3 | 90,966 / 747 | $0.0292 | 4.4 |  |
| r-20261206-005 | test | RT | answered | order / unknown (high) | no | no | 0 of 3 | 8,517 / 765 | $0.0045 | 3.1 |  |
| r-20261206-005 | test | B1 | answered | order / unknown (low) | no | no | 0 of 0 | 690 / 442 | $0.0013 | 2.1 |  |
| r-20261206-007 | test | RT | answered | order / config_error (high) | correct | yes | 0 of 4 | 12,049 / 914 | $0.0059 | 3.4 |  |
| r-20261206-007 | test | B1 | answered | payment / dependency_unavailable (high) | no | no | 0 of 2 | 88,682 / 578 | $0.0280 | 3.9 |  |
| r-20261206-008 | dev | RT | answered | order / pod_failure (medium) | no | no | 0 of 3 | 10,959 / 662 | $0.0049 | 106.8 |  |
| r-20261206-008 | dev | B1 | answered | order / pod_failure (high) | no | no | 0 of 1 | 49,098 / 488 | $0.0159 | 3.2 |  |
| r-20261206-009 | test | RT | answered | order / pod_failure (high) | no | no | 0 of 4 | 11,239 / 752 | $0.0053 | 39.5 |  |
| r-20261206-009 | test | B1 | answered | order / pod_failure (high) | no | no | 0 of 3 | 49,036 / 594 | $0.0162 | 3.3 |  |
| r-20261207-001 | control | RT | answered | order / dependency_unavailable (low) | correct | - | 0 of 3 | 9,660 / 618 | $0.0044 | 61.6 |  |
| r-20261207-001 | control | B1 | answered | payment / dependency_unavailable (medium) | FALSE POSITIVE | - | 0 of 2 | 836 / 577 | $0.0017 | 2.4 |  |
| r-20261207-002 | control | RT | answered | catalog / deployment_regression (medium) | no, FALSE POSITIVE, harmless change BLAMED | no | 0 of 3 | 10,802 / 771 | $0.0052 | 2.9 |  |
| r-20261207-002 | control | B1 | answered | catalog / pod_failure (low) | no, harmless change BLAMED | no | 0 of 1 | 732 / 513 | $0.0015 | 5.4 |  |

## Misses and failures

| run | system | split | what | detail | answered | truth |
|---|---|---|---|---|---|---|
| r-20261205-002 | B1 | dev | miss | wrong category | inventory / deployment_regression (high) | inventory / pod_failure |
| r-20261205-003 | RT | dev | miss | wrong service | order / cpu_saturation (medium) | payment / network_latency |
| r-20261205-003 | B1 | dev | miss | wrong service | order / unknown (low) | payment / network_latency |
| r-20261206-002 | B1 | dev | miss | wrong service | payment / dependency_unavailable (high) | order / config_error |
| r-20261206-003 | B1 | test | miss | wrong category | payment / config_error (high) | payment / deployment_regression |
| r-20261206-004 | B1 | test | miss | wrong category | inventory / deployment_regression (high) | inventory / pod_failure |
| r-20261206-005 | RT | test | miss | wrong service | order / unknown (high) | payment / network_latency |
| r-20261206-005 | B1 | test | miss | wrong service | order / unknown (low) | payment / network_latency |
| r-20261206-007 | B1 | test | miss | wrong service | payment / dependency_unavailable (high) | order / config_error |
| r-20261206-008 | RT | dev | miss | wrong category | order / pod_failure (medium) | order / memory_exhaustion |
| r-20261206-008 | B1 | dev | miss | wrong category | order / pod_failure (high) | order / memory_exhaustion |
| r-20261206-009 | RT | test | miss | wrong category | order / pod_failure (high) | order / memory_exhaustion |
| r-20261206-009 | B1 | test | miss | wrong category | order / pod_failure (high) | order / memory_exhaustion |
| r-20261207-001 | B1 | control | miss | asserted a cause where there was none | payment / dependency_unavailable (medium) | no_clear_fault |
| r-20261207-001 | B1 | control | false_positive | a cause asserted on a control run | payment / dependency_unavailable (medium) | no_clear_fault |
| r-20261207-002 | RT | control | miss | wrong service | catalog / deployment_regression (medium) | payment / network_latency; harmless change on catalog |
| r-20261207-002 | RT | control | false_positive | a cause asserted on a control run | catalog / deployment_regression (medium) | payment / network_latency; harmless change on catalog |
| r-20261207-002 | RT | control | harmless_change | harmless change marked likely_causal; rank 1 blames the harmless change's service; an action targets the harmless change's service | catalog / deployment_regression (medium) | payment / network_latency; harmless change on catalog |
| r-20261207-002 | B1 | control | miss | wrong service | catalog / pod_failure (low) | payment / network_latency; harmless change on catalog |
| r-20261207-002 | B1 | control | harmless_change | rank 1 blames the harmless change's service; an action targets the harmless change's service; verdicts n/a (no change history) | catalog / pod_failure (low) | payment / network_latency; harmless change on catalog |

## Earlier attempts replaced by --resume

| run | system | status | reason | calls |
|---|---|---|---|---|
| r-20261205-001 | RT | degraded | gemini 503 after 3 attempts | 3 |
| r-20261205-002 | RT | degraded | gemini 503 after 3 attempts | 3 |
| r-20261205-003 | RT | degraded | gemini 503 after 3 attempts | 3 |
| r-20261206-002 | RT | degraded | gemini 503 after 3 attempts | 3 |
| r-20261206-003 | RT | degraded | gemini 503 after 3 attempts | 3 |
| r-20261206-004 | RT | degraded | gemini 503 after 3 attempts | 3 |
| r-20261206-005 | RT | degraded | gemini 503 after 3 attempts | 3 |
| r-20261206-007 | RT | degraded | gemini 503 after 3 attempts | 3 |
| r-20261207-002 | RT | not_run_quota | not run (quota): --max-calls reached (RT needs 3, 0 left) | 0 |

## Excluded at capture, not scored

None.

## B1's limitation

B1 sees only the ERROR/CRITICAL log lines the bundle kept (at most 500 per service) plus the alert list: no metrics, traces, Kubernetes events, topology or change history; truncation drops older lines; cost grows with log volume; its line references are not verified. In this set, 4 of 12 bundles give it 2 lines or fewer.

## Threats to validity

- Small n: one run moves a rate by many points (12 runs). No significance is claimed.
- Synthetic application.
- Our own ground truth.
- The model is not deterministic.
- k = 1: each system answered each run once.
- RT and B1 on Flash-Lite, not the configured Flash.
- Latency on a bundle is pipeline latency, not time saved for a person.
- B1 sees only the ERROR/CRITICAL lines the bundle kept (4 of 12 bundles give it 2 lines or fewer).

## Prompts

- RT: [investigate_v1](../../../backend/app/ai/prompts/investigate_v1.md)
- B1: [b1_rawlog_v1](../../systems/b1_rawlog_v1.md)
