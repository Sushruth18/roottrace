# Evaluation report: 20990101-gemini-3.5-flash-lite-synthetic

Hackathon prototype. Nothing here is a claim of significance.

|  |  |
|---|---|
| Evaluation | 20990101-gemini-3.5-flash-lite-synthetic |
| Report date | DATE |
| Git | synthetic |
| k | 1 |
| B1 token cap | 210,000 |
| RT model | gemini-3.5-flash-lite |
| RT prompt | investigate_v1 (aaaaaaaaaaaa) |
| B1 model | gemini-3.5-flash-lite |
| B1 prompt | b1_rawlog_v1 (bbbbbbbbbbbb) |

## Summary

Accuracy counts runs with a cause. A degraded, failed or not-run job is a miss. Cost is the list-price equivalent; the free tier billed 0.

| Metric | RT | B1 |
|---|---|---|
| M1 top-1, test | 1 of 2 (50%) | 1 of 2 (50%) |
| M1 top-1, dev | 1 of 2 (50%) | 2 of 2 (100%) |
| M1 top-1, all | 3 of 5 (60%) | 4 of 5 (80%) |
| M1b service, test | 2 of 2 (100%) | 1 of 2 (50%) |
| M1b service, dev | 1 of 2 (50%) | 2 of 2 (100%) |
| M1b service, all | 4 of 5 (80%) | 4 of 5 (80%) |
| M2 top-3, test | 2 of 2 (100%) | 1 of 2 (50%) |
| M2 top-3, dev | 1 of 2 (50%) | 2 of 2 (100%) |
| M2 top-3, all | 4 of 5 (80%) | 4 of 5 (80%) |
| M5 cited IDs not in its input, before verification | 1 of 6 (17%) | 0 of 5 (0%) |
| M5 invented citations shown (target 0) | 0 | n/a: unverified |
| M5 invented IDs anywhere in the answers | 1 | n/a |
| M5 graded by a person: item supports the claim | not graded yet | not graded (B1) |
| M6 false positives on controls (target 0) | 0 of 2 (0%) | 1 of 2 (50%) |
| M10 input tokens: mean / median / max | 14,000 / 14,000 / 14,000 | 120,000 / 120,000 / 120,000 |
| M10 output tokens: mean / median / max | 900 / 900 / 900 | 900 / 900 / 900 |
| M10 thinking tokens: mean / median / max | not reported | not reported |
| M11 cost per investigation: mean / median / max | $0.0100 / $0.0100 / $0.0100 | $0.0400 / $0.0400 / $0.0400 |
| M11 cost, total of the known | $0.0500; 1 unknown | $0.2000; 1 unknown |
| M12 failed Gemini calls | 3 of 8 (38%) | 1 of 6 (17%) |
| M12 retries | 2 | 0 |
| M12 calls blocked before sending | 0 | 0 |
| M12 degraded investigations | 1 | 0 |
| M12 failed runs | 0 | 0 |
| M12 not run (quota) | 0 | 1 |
| M12 no answer file | 0 | 0 |
| Injected calls (not in M12) | 0 | 0 |
| Latency s: mean / median / max | 6.0 / 6.0 / 6.0 | 20.0 / 20.0 / 20.0 |

## Controls

- RT: no-cause control correct 1 of 1 (100%); harmless change left alone 1 of 1 (100%)
- B1: no-cause control correct 0 of 1 (0%); harmless change left alone 1 of 1 (100%)

| run | system | status | rank 1 | truth | result | note |
|---|---|---|---|---|---|---|
| r-20990101-005 | RT | answered | gateway / no_clear_fault (low) | no_clear_fault | correct |  |
| r-20990101-005 | B1 | answered | gateway / pod_failure (medium) | no_clear_fault | FALSE POSITIVE |  |
| r-20990101-006 | RT | answered | payment / network_latency (high) | payment / network_latency; harmless change on catalog | correct, harmless change left alone |  |
| r-20990101-006 | B1 | answered | payment / network_latency (high) | payment / network_latency; harmless change on catalog | correct, harmless change left alone | verdicts n/a (no change history) |

## Input size per run (M10)

| run | RT pack, estimate | RT input | B1 input |
|---|---|---|---|
| r-20990101-001 | 12,000 | 14,000 | 120,000 |
| r-20990101-002 | 12,000 | 14,000 | - |
| r-20990101-003 | 12,000 | 14,000 | 120,000 |
| r-20990101-004 | 11,000 | - | 120,000 |
| r-20990101-005 | 12,000 | 14,000 | 120,000 |
| r-20990101-006 | 12,000 | 14,000 | 120,000 |

## Every run

| run | split | system | status | rank 1 (level) | correct | top 3 | invented / cited | tokens in / out | cost | latency s | degraded or failure |
|---|---|---|---|---|---|---|---|---|---|---|---|
| r-20990101-001 | dev | RT | answered | payment / deployment_regression (high) | correct | yes | 0 of 1 | 14,000 / 900 | $0.0100 | 6.0 |  |
| r-20990101-001 | dev | B1 | answered | payment / deployment_regression (high) | correct | yes | 0 of 1 | 120,000 / 900 | $0.0400 | 20.0 |  |
| r-20990101-002 | test | RT | answered | payment / deployment_regression (high) | correct | yes | 0 of 1 | 14,000 / 900 | $0.0100 | 6.0 |  |
| r-20990101-002 | test | B1 | not_run_quota | none | no | no | 0 of 0 | - / - | unknown | - | gemini 429 after 1 attempt |
| r-20990101-003 | test | RT | answered | payment / cpu_saturation (medium) | no | yes | 1 of 2 | 14,000 / 900 | $0.0100 | 6.0 |  |
| r-20990101-003 | test | B1 | answered | payment / network_latency (high) | correct | yes | 0 of 1 | 120,000 / 900 | $0.0400 | 20.0 |  |
| r-20990101-004 | dev | RT | degraded | none; rule-based (not scored): order | no | no | 0 of 0 | - / - | unknown | 6.0 | gemini 503 after 3 attempts |
| r-20990101-004 | dev | B1 | answered | payment / network_latency (high) | correct | yes | 0 of 1 | 120,000 / 900 | $0.0400 | 20.0 |  |
| r-20990101-005 | control | RT | answered | gateway / no_clear_fault (low) | correct | - | 0 of 1 | 14,000 / 900 | $0.0100 | 6.0 |  |
| r-20990101-005 | control | B1 | answered | gateway / pod_failure (medium) | FALSE POSITIVE | - | 0 of 1 | 120,000 / 900 | $0.0400 | 20.0 |  |
| r-20990101-006 | control | RT | answered | payment / network_latency (high) | correct, harmless change left alone | yes | 0 of 1 | 14,000 / 900 | $0.0100 | 6.0 |  |
| r-20990101-006 | control | B1 | answered | payment / network_latency (high) | correct, harmless change left alone | yes | 0 of 1 | 120,000 / 900 | $0.0400 | 20.0 |  |

## Misses and failures

| run | system | split | what | detail | answered | truth |
|---|---|---|---|---|---|---|
| r-20990101-002 | B1 | test | not_run | gemini 429 after 1 attempt | none | payment / deployment_regression |
| r-20990101-003 | RT | test | miss | wrong category, in top 3 | payment / cpu_saturation (medium) | payment / network_latency |
| r-20990101-003 | RT | test | invented_citation | E-L-099 | payment / cpu_saturation (medium) | payment / network_latency |
| r-20990101-004 | RT | dev | degraded | gemini 503 after 3 attempts | none; rule-based (not scored): order | payment / network_latency |
| r-20990101-005 | B1 | control | miss | asserted a cause where there was none | gateway / pod_failure (medium) | no_clear_fault |
| r-20990101-005 | B1 | control | false_positive | a cause asserted on a control run | gateway / pod_failure (medium) | no_clear_fault |

## Earlier attempts replaced by --resume

None.

## Excluded at capture, not scored

- r-20990101-007

## B1's limitation

B1 sees only the ERROR/CRITICAL log lines the bundle kept (at most 500 per service) plus the alert list: no metrics, traces, Kubernetes events, topology or change history; truncation drops older lines; cost grows with log volume; its line references are not verified. In this set, 4 of 12 bundles give it 2 lines or fewer.

## Threats to validity

- Small n: one run moves a rate by many points (6 runs). No significance is claimed.
- Synthetic application.
- Our own ground truth.
- The model is not deterministic.
- k = 1: each system answered each run once.
- RT and B1 on Flash-Lite, not the configured Flash.
- Latency on a bundle is pipeline latency, not time saved for a person.
- B1 sees only the ERROR/CRITICAL lines the bundle kept (0 of 6 bundles give it 2 lines or fewer).

## Prompts

- RT: [investigate_v1](../../../backend/app/ai/prompts/investigate_v1.md)
- B1: [b1_rawlog_v1](../../systems/b1_rawlog_v1.md)
