# Evaluation metrics

The definitions are the blueprint's (pp. 68–71). "How we compute it" records the choices
`eval/score.py` makes where the blueprint is silent or the data forces one. Owner: TG.

## Rules for reading any number

- About 10 test runs: one run moves accuracy by 10 points. Counts always stand next to a
  percentage ("7 of 10 (70%)"). No significance is claimed.
- Every miss is reported: one row per run, none removed, and the list of misses is never
  collapsed or filtered.
- Dev/test split: per fault type the first run is dev and the second is test; dev, test and
  all are reported and labelled. The tuning run `r-20261204-001` is not in the set.

## Accuracy

| Metric | Definition |
|---|---|
| M1 top-1 | The rank-1 hypothesis has the right service **and** an accepted category |
| M1b | The rank-1 service is right, category ignored |
| M2 top-3 | The true (service, category) pair is among the top 3 |

Top-k = (1/N) Σ 1[(s\*, c\*) ∈ top_k(i)].

How we compute it:

- N counts runs that have a cause. A category is accepted when it is exactly one of the
  ground truth's `categories`.
- A degraded, failed, not-run or missing job is a miss, shown with its status. A degraded
  RT job shows the scorer's first candidate as "rule-based (not scored)".
- With k above 1 every answer counts: N is runs times answers. The report says how many
  answers per run each system gave. A0 and B2 give one whatever k is. Two answers to one run
  are not independent, so k = 2 does not double the sample.
- In the set `v2` every run with a cause is test. Its recordings existed while the prompt was
  being tuned, but nobody opened them. In `core`, dev and test are ordered by `injected_at` per `scenario_id`, over runs that have a bundle.
  The harmless-change control has a cause, so it counts in "all" but in neither dev nor
  test: all = dev + test + 1.

### Systems without a model

A0 and B2 are defined in [a0-b2-baselines.md](a0-b2-baselines.md). Their cost and tokens are
0, not unknown, and they cite nothing (M5 is n/a).

**B2 is judged fairly only on M1b.** It cannot name a cause, so M1, M2, M6 and the no-cause
control are n/a for it, and a run with the right service is not listed as a miss.

## M5: evidence citation correctness

Share of citations that exist (automatic) and support the claim (a human-graded sample on a
3-level rubric). Target: **hallucinated citations shown = 0**. Hallucinated citation rate =
cited IDs not in the pack / cited IDs, before verification.

How we compute it:

- Rate: the model's own citations whose ID is not in what the system was given, over its own
  citations. Citations the verifier added are not counted. For B1 the "pack" is its prompt.
- Shown (RT): citations the answer shows, other than those the verifier dropped, whose ID is
  not in the pack. Any number above 0 is flagged at the top of the report.
- "Invented IDs anywhere" is the verifier's count, which also covers IDs written in prose. It
  is not a share of citations and is listed separately.
- Human sample: 20 of RT's own rank-1 citations of items that exist, chosen with a fixed
  seed. Rubric: **supports** (the item states the claim), **partly** (it states part of it, or
  the claim goes further), **does not support**. B1's citations are not graded.

## M6: false positive rate

On control runs, a cause asserted with medium or high confidence. Target 0 of 2.

- **No-cause control** (`root_cause_service` null, category `no_clear_fault`): a false positive
  is a rank-1 category other than `no_clear_fault` or `unknown` at medium or high. Correct is
  category `no_clear_fault` or `unknown` at any level, or any category at level low. The answer schema forces at least one hypothesis with a real
  service, so the service is ignored.
- **Harmless-change control** (a change that did not cause the incident, then a real cause):
  a false positive is a rank-1 hypothesis blaming the harmless change's service at medium or
  high, unless its category is `unknown` or `no_clear_fault`. It also counts in M1 and M2.
- **`unknown` is scored the same way for every system, whatever its confidence:** correct on a
  run with no cause, wrong on a run with a cause (M1 and M2), never a false positive. RootTrace's
  verifier always lowers `unknown` to low, while B1 keeps the model's own label, so judging it
  by confidence would favour RootTrace. Naming the harmless change's service still counts
  against "left alone" below. Changed on Dec 25, before any answer on `v2`; version 1's report
  is the same under both rules, because no system answered `unknown` on its two controls.
- Harmless change left alone: no `likely_causal` verdict on it, a verdict given
  (`coincidental` or `insufficient_evidence`), rank 1 is not its service, and no proposed
  action targets that service (`<service>-config` counts as `<service>`). The rank-1 condition
  is needed because the verifier records `insufficient_evidence` for any change the model did
  not list, including one it blamed. B1 and B2 are given no change history and A0 gives no
  verdicts: theirs are "n/a".
- A control that got no answer is not a false positive and not correct; the number
  unanswered is printed next to M6.

## M10: tokens per investigation

Input, output and thinking tokens; pack size against raw window size.

- Mean, median and max over answered jobs. "Not reported" means Gemini sent no count.
- Per run: RT's pack estimate and actual input beside B1's actual input. B1's input stands
  for the raw window: it is the compact rendering of the ERROR/CRITICAL lines the bundle
  kept, not every line of the window.

## M11: cost per investigation

List-price equivalent. Cost = Σ over calls of (T_in·p_in + (T_out + T_think)·p_out) / 10⁶.
The free tier billed 0.

- A call that failed reports no usage and adds nothing. A job's cost is **unknown**, never 0,
  when no call answered or an answering call has no price. Mean, median, max and total cover
  the known ones, and the unknown count is printed.
- Calls of answers replaced by `--resume` are included.

## M12: API failure rate

Failed Gemini calls / all calls; retries; degraded investigations.

- "All calls" are requests actually sent. Failed: HTTP error, timeout, transport error or an
  answer that does not match the schema. Retries: attempt above 1. Calls stopped before
  sending (circuit open, quota) are counted apart.
- Calls of answers replaced by `--resume` are included, and those answers are listed.
- RT and B1 both get 3 attempts per run.
- Re-run rule: transient API errors are re-run for every system; every replaced attempt is
  reported. Transient means the job's last request, after the client's attempt budget, ended
  in HTTP 429, 500, 503 or 504, a timeout or a connection error (no HTTP status: reset,
  refused, DNS, TLS, read error). A job stopped by a quota and a crashed job are also run
  again. Invalid output after any repair attempt, a refused prompt (canary or redaction
  check) and a rejected request are results: they stay and are scored. So is any other HTTP
  error.
- Injected calls (robustness tests) are counted apart and never in M12.

## R3: Gemini unavailable

The S7 bundle replayed with the client forced to return 429: degraded mode, clearly
labelled, no crash, at most 3 attempts. See `eval/README.md`.

## Controls

- **C1:** no cause, a plausible manual alert. Expected: no confident root cause.
- **C2:** a harmless catalog rollout, then network delay on payment 2 minutes later.
  Expected: payment / `network_latency` at rank 1 and the catalog change marked coincidental.

## Threats to validity

Printed in every report: small n; synthetic application; our own ground truth; model
non-determinism; k = 1 in eval v1; RT and B1 on Flash-Lite, not the configured Flash; bundle
latency is pipeline latency, not human time; B1 sees only the ERROR/CRITICAL lines the bundle
kept (4 of 12 bundles give it 2 lines or fewer).
