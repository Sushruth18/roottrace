# Eval v1 summary: RootTrace (RT) vs raw-log baseline (B1)

Eval `20261208-gemini-3.5-flash-lite-3f798fe`, report dated 2026-12-10
([report](../../eval/reports/2026-12-10/report.md), [results.json](../../eval/reports/2026-12-10/results.json)).
Hackathon prototype on a synthetic application; nothing here is a claim of significance.

## 1. Setup

- **RT** is RootTrace: it collects metrics, logs, traces, Kubernetes events and changes, scores candidates, builds an evidence pack, asks the model and verifies the answer. **B1** is one model request on the bundle's ERROR/CRITICAL log lines plus the alert list ([b1-baseline.md](b1-baseline.md)).
- Both use the same model (`gemini-3.5-flash-lite`), the same output schema (`InvestigationResult`), the same 12 frozen bundles (5 dev, 5 test, 2 controls), k = 1, and up to 3 attempts per run for both RT and B1 (frozen budgets; B1's one 503 was retried within its job).
- Frozen at c2-freeze `3f798fe`. Prompts: RT `investigate_v1` (a04c24ed8502), B1 `b1_rawlog_v1` (63b2d0cee319) ([freeze doc](../ai/freeze-2026-12-08.md)).
- Started Dec 8. Google returned 503s: 8 RT runs were degraded and B1 did not start. Resumed Dec 10 in two passes, at `ef22e02` and `06997f6`, under the frozen `--resume` rule. The 16 frozen files are byte-identical at all three shas.

## 2. Headline

| Metric | RT | B1 |
|---|---|---|
| M1 top-1 (service and category), test | 3 of 5 (60%) | 0 of 5 (0%) |
| M1 top-1, dev | 3 of 5 (60%) | 1 of 5 (20%) |
| M1 top-1, all | 6 of 11 (55%) | 1 of 11 (9%) |
| M1b service only, test / dev / all | 4 of 5 (80%) / 4 of 5 (80%) / 8 of 11 (73%) | 3 of 5 (60%) / 3 of 5 (60%) / 6 of 11 (55%) |
| M2 top-3, test / dev / all | 3 of 5 (60%) / 3 of 5 (60%) / 6 of 11 (55%) | 0 of 5 (0%) / 1 of 5 (20%) / 1 of 11 (9%) |
| M6 confident cause on a control (C1: rank 1 other than no_clear_fault at medium or high; C2: rank 1 blames the harmless change's service at medium or high) (target 0) | 1 of 2 (50%) | 1 of 2 (50%) |
| M6 no-cause control correct | 1 of 1 (100%) | 0 of 1 (0%) |
| M6 harmless change left alone | 0 of 1 (0%) | 0 of 1 (0%) |
| M5 cited IDs not in its input, before verification | 0 of 42 (0%) | 0 of 24 (0%) |
| M5 invented citations shown (target 0) | 0 | n/a: unverified |
| M5 human-graded sample: supports / partly / does not support | 16 of 20 (80%) / 4 of 20 (20%) / 0 of 20 (0%) | not graded |
| M10 median input tokens | 11,574 | 68,890 |
| M11 median cost per investigation (list-price equivalent; the free tier billed 0) | $0.0052 | $0.0221 |
| M12 calls sent | 39 | 13 |
| M12 failed calls | 27 of 39 (69%) | 1 of 13 (8%) |
| M12 retries | 19 | 1 |
| M12 degraded investigations (final answers) | 0 | 0 |
| M12 re-runs (earlier attempts replaced by `--resume`) | 9 | 0 |

M12 context: all 27 failed RT calls were Google 503s on Dec 8; on Dec 10 RT made 9 of 9 successful calls and B1 12 of 13 (one 503).

## 3. Every miss

Copied from the report's "Misses and failures" table, with none removed. "Detail" is the reason the report gives.

| Run | System | Split | What | Detail | Answered | Truth |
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

## 4. For the presenter

1. On the 5 held-out test runs, RootTrace put the right service and category first in 3 of 5 (60%), and the raw-log baseline on the same model in 0 of 5 (0%); across all 11 runs with a cause it was 6 of 11 (55%) against 1 of 11 (9%).
2. RootTrace used a median of 11,574 input tokens and $0.0052 per investigation at list price, against 68,890 tokens and $0.0221 for the baseline, and 0 of its 42 citations pointed at evidence that was not in its input.
3. It is not solved: on the no-fault control the baseline asserted a cause and RootTrace did not; on the harmless-change control RootTrace blamed the catalog change instead of the payment delay; and with one answer per run on 5 test runs a single run moves the test score by 20 points, so we claim no significance.

## 5. Notes and caveats

Threats to validity, from the report:

- Small n: one run moves a rate by many points (12 runs). No significance is claimed.
- Synthetic application.
- Our own ground truth.
- The model is not deterministic.
- k = 1: each system answered each run once.
- RT and B1 on Flash-Lite, not the configured Flash.
- Latency on a bundle is pipeline latency, not time saved for a person.
- B1 sees only the ERROR/CRITICAL lines kept by the bundle (4 of 12 bundles give it 2 lines or fewer).

Also:

- Eval v1 is on Flash-Lite only; there is no Flash run before Round 2.
- Known weak spots (not tuned after the freeze): the payment network delay (both runs, both systems) and memory exhaustion read as pod_failure (both runs, both systems).
- 9 RT attempts from Dec 8 were replaced: 8 degraded by Google 503s, and 1 not run because the call budget ran out. 1 B1 job needed a second attempt after a 503, which is the frozen harness behaviour. Every replaced attempt is listed in the report.
- M5 grades were drafted by a model; TG made the final grade on every row. Rule: each claim is graded on what the cited item alone shows, and graded partly where the claim needs other evidence.
- The eval inputs contained no canaries, so eval v1 says nothing about redaction on its own. Redaction was tested by planting canaries ([m13-canaries-2026-12-10.md](m13-canaries-2026-12-10.md)).
