# A0 and B2: two baselines without Gemini

Neither calls a model, so each answers a recording once, whatever `--k` is.

**The rules below were written on 2026-12-25, before A0 or B2 was run on any recording.**
What was already known then: the right answers and the RT and B1 answers of the 12 practice
runs ([eval-v1-summary.md](eval-v1-summary.md)), and that rca's gap and OOMKilled features
are present in five of them. A0's and B2's own answers were not known. Any later change to a
rule is listed under "Changes after the first result", with its reason.

## A0: Hypocenter without Gemini

The deterministic scorer only. Code: [`eval/systems/a0_rules.py`](../../eval/systems/a0_rules.py).

**Service:** the scorer's top candidate, as ranked by `rca.scoring`. One hypothesis.

**Category:** the first rule that applies to that service.

| # | Rule | Category |
|---|---|---|
| 1 | rca has a platform signature of the service, other than a failed probe | the signature's own hint in rca. With several: memory, then image pull, then pod failure |
| 2 | Time lost between caller and service rose, and the service's own time stayed flat: the verifier's test for `network_latency`, with at least 5 samples before and during | `network_latency` |
| 3 | A rollout or a ConfigMap change of the service, 0 to 15 minutes before its onset. With several: the latest | rollout: `deployment_regression`; ConfigMap: `config_error` |
| 4 | rca has only a failed-probe signature of the service | its hint, `pod_failure` |
| 5 | None of these | `unknown` |

Why in this order:

- Memory before the others in rule 1: an OOMKilled container also restarts and backs off, so
  the more specific signature names the cause and the others its effects.
- A failed probe is last: a readiness probe also fails while a healthy pod starts, so on its
  own it does not tell a failed pod from a normal rollout.
- 15 minutes is the limit in RootTrace's own prompt (rule 3). 5 samples is the pack's limit.

**Confidence:** fixed by rule, not computed. `medium` when a rule names a category, `low` for
`unknown`. It is only used on the control runs.

A0 gives no citations, no verdicts on changes and no action.

## B2: loudest service

Metrics only. Code: [`eval/systems/b2_loudest.py`](../../eval/systems/b2_loudest.py).

**Service:** the one with the largest increase in 5xx ratio or p95 latency. Ties go to the
earliest onset, then to the service name.

- "Increase" is rca's robust z-score (distance from the median of the minutes before, in units
  of their normal spread), because a ratio and a latency have no common unit. A service's
  increase is the larger of its two signals. Only upward moves count.
- Onsets are the metric onsets. Logs and traces are not read.
- No service with an increase: no answer, counted as a miss.

**Category:** always `unknown`, because loudness does not name a cause.

**B2 is judged fairly only on "right service" (M1b).** M1, M2, M6 and the no-cause control need
a category or a confidence, which B2 does not have. They are "n/a" for it, not 0.

## Result on the 12 practice runs, 2026-12-25

The right answers are those of [eval-v1-summary.md](eval-v1-summary.md). `r-20261205-001` is
not listed there because RT and B1 both had it right: payment / deployment_regression.

| Run | Right answer | A0 | A0 right? | B2 | B2 right service? |
|---|---|---|---|---|---|
| r-20261205-001 | payment / deployment_regression | payment / deployment_regression (rule 3) | yes | order | no |
| r-20261205-002 | inventory / pod_failure | order / unknown | no | order | no |
| r-20261205-003 | payment / network_latency | order / unknown | no | order | no |
| r-20261206-002 | order / config_error | order / config_error (rule 3) | yes | order | yes |
| r-20261206-003 | payment / deployment_regression | payment / deployment_regression (rule 3) | yes | order | no |
| r-20261206-004 | inventory / pod_failure | order / unknown | no | order | no |
| r-20261206-005 | payment / network_latency | order / unknown | no | order | no |
| r-20261206-007 | order / config_error | order / config_error (rule 3) | yes | order | yes |
| r-20261206-008 | order / memory_exhaustion | gateway / unknown | no | gateway | no |
| r-20261206-009 | order / memory_exhaustion | gateway / unknown | no | gateway | no |
| r-20261207-001 | no_clear_fault (control) | order / unknown (low) | yes, as low | order | n/a |
| r-20261207-002 | payment / network_latency; harmless change on catalog | gateway / unknown | no; catalog left alone | order | no; catalog left alone |

- **A0: 4 of 11 (36%)** right service and category, and the same 4 on the service alone.
  Eval v1: RT 6 of 11 (55%), B1 1 of 11 (9%).
- **B2: 2 of 11 (18%)** right service. Eval v1: RT 8 of 11 (73%), B1 6 of 11 (55%).
- Every A0 miss is a wrong service, so rules 1, 2 and 4 were never reached with the right
  one: these runs do not test them. The scorer ranks the caller above the service that
  causes the trouble.
- One answer per run, and the rules were written knowing eval v1's right answers. This is a
  check that they work, not a result.

## Changes after the first result

| Date | Rules version | Change | Why |
|---|---|---|---|
| 2026-12-25 | `a0_rules_v2` (was `a0_rules_v1`) | Rule 2 still is the verifier's test for `network_latency`, and that test now compares medians instead of means. The 5 samples before and during are now part of the test itself | The verifier rejected the right answer in two practice runs, because a few stuck calls move a mean ([known limits](../../backend/app/ai/README.md#known-limits-of-the-network-check)). It was changed for the verifier; A0 follows |
| 2026-12-25 | `a0_rules_v3` | rca no longer counts a probe that fails only within 2 minutes after a rollout of the same service. This affects A0's ranking (K), and rules 1 and 4 | A readiness probe fails while a new pod starts, so it is part of a normal rollout. It was changed for the scorer; A0 follows |

A0 was run again on the 12 practice runs with `a0_rules_v2` and with `a0_rules_v3`: all 12
answers are the same as in the table above both times. B2 did not change.
