# Prompt log: the investigate system instruction

v0 to v2 were tuned only on dev run `r-20261204-001`; v3 follows from the misses of eval v1
and of the practice rounds (below). Every rule is generic: none names a service,
version or category to prefer, or anything about one run. (The list of the seven
services in the first line is the system's topology, the same for every investigation.)
Full texts: `backend/app/ai/prompts/`. Rerun with `python -m app.ai.devrun`.

## Versions

`sha256` is of the system instruction as sent.

| Version | Date | sha256 | What changed | Why |
|---|---|---|---|---|
| investigate_v0 | 2026-12-02 (baseline runs 2026-12-05) | `14d88370bc0c2cd83f59598a4b53bfddc72098347d7a1338b4212f03875d22bb` | blueprint rules | starting point |
| investigate_v1 | 2026-12-05 | `a04c24ed8502e8752c240d5c413c7e033e5d1190840bcaa4d174f885bad42cab` | rules 5, 9, 11 rewritten; 13 to 16 added: a data gap per missing signal or noted limitation; a cited item for each link of the mechanism and each symptom service; say when to leave missing_evidence empty; state only what items show; IDs in prose; what counts as a contradiction; uncertainty must name a way to be wrong | v0 cited nothing for the symptom services, overstated a ratio as "all", mentioned evidence it did not cite, left missing_evidence and data_gaps empty and reported no uncertainty |
| investigate_v2 | 2026-12-05 | `ad558f39b36a0cff2afbe9dbc9a5ae68d1b9590f383453f04cf9d2d4cf6f5314` | rule 5: one entry per limitation, none merged or skipped; rule 14: every ID in prose must also be a listed citation that states the sentence | v1 wrote two IDs only in prose, one of them under a sentence the item does not state, and listed one data gap |
| investigate_v3, first text | 2026-12-25 | `fc1fc5905b72c36af5e27185d6813971fc3a8aee4e86460b153fb533f0b76508` | v1 plus rule 17 (how to read the time lost between caller and service, its median, and a negative value) and rule 18 (a pod status item is a state, its time is the latest termination) | the pack now holds two kinds of item that v1 does not explain |
| investigate_v3, second text | 2026-12-25 | `cdc144ac6500b8d3afa9ac24b870ac7cf247552518624fef528b1b3e5808d865` | the first text plus one line for each of the 11 categories; the rules are the same | neither the prompt nor the schema said what a category means (practice round A) |
| investigate_v3, current text | 2026-12-25 | `795210d6e269e58f1f1bb0e55ff97966cf57bdca4473d67cfe6f900c885eaea1` | the second text plus rule 19: a second hypothesis when another service also shows a clear anomaly, with evidence for and against it; never a made-up one | every answer so far had exactly one hypothesis |

The version name stayed `investigate_v3` for all three texts, so tell them apart by the sha256,
which every answer file stores.

The raw-log baseline got the same two additions. `b1_rawlog_v2`, sha256
`1d8a1f91d2fbe2057410daaaf1431e63bc96d29fdd7fa1d6d58315c0056cc0aa`, is `b1_rawlog_v1` plus the
category block and rule 14, which is rule 19 with "own log lines" for "own items". Its
`deployment_regression` line leaves out "It needs a change item for that service.", because the
baseline gets no change history. An earlier text of the same day (`6a797f5c...`) still had that
sentence; it was never sent to Gemini. A test lists these differences and fails on any other.

## Practice rounds

One row per round on the practice runs, including rounds that got worse. Model
gemini-3.5-flash-lite, one answer per run. "Right" is service and category, of the 11 runs
with a cause.

| Round | Date | Prompt | Right | Right service | No-fault control | Against the round before |
|---|---|---|---|---|---|---|
| eval v1, for comparison | Dec 8 and 10 | investigate_v1 | 6 of 11 | 8 of 11 | right | |
| A (`.local/practice/a`) | Dec 25 | investigate_v3, first text | 8 of 11 | 9 of 11 | right (order / dependency_unavailable, low) | **better:** r-20261206-005, r-20261206-008, r-20261206-009. **Worse:** r-20261205-002 |
| B (`.local/practice/b`) | Dec 25 | investigate_v3, second text | 10 of 11 | 10 of 11 | right (payment / cpu_saturation, low) | **better:** r-20261205-002, r-20261205-003. **Worse:** none |
| C (`.local/practice/c`) | Dec 25 | investigate_v3, current text | 10 of 11 | 10 of 11 | right (payment / unknown, low) | **better:** r-20261207-002. **Worse:** r-20261205-003 |

These are practice runs that the prompt, the pack and the verifier were tuned on. The numbers
show what changed between rounds; they are **not a result to quote**.

No round as a whole has got worse so far. B1 was not run in any of the three rounds.

**What changed before round A:** the pack got the time lost between services and the pod
status; the prompt got rules 17 and 18. Round A ran before the verifier's network check moved
to medians, so its right answer on r-20261206-005 is stored as `unsupported`, 0.365. The same
answer and citations pass today's verifier with 0.86.

**What round A got wrong:**

| Run | Answer | Right | Cited the new items? | Relied on |
|---|---|---|---|---|
| r-20261205-003 | order / unknown (high) | payment / network_latency | yes: time lost for payment, and a trace with 2,469 ms lost before payment | order's p95 latency |
| r-20261207-002 | catalog / deployment_regression (medium, unsupported) | payment / network_latency | no, although payment's item was in the pack | the catalog release, one failed probe, one refused connection |
| r-20261205-002 | inventory / deployment_regression (low, unsupported) | inventory / pod_failure | yes: the pod status, CrashLoopBackOff | the right facts under the wrong category; it cited no change |

**What changed after round A** (used in round B):

1. What each category means, in both prompts.
2. The summary of a time-lost item is a sentence with the numbers: who calls whom, the median
   time lost, and the service's own work, before and during.
3. The candidates note says that T does not include time lost between services.

**What round B got wrong:** r-20261207-002. It answered catalog / pod_failure (low,
unsupported); right is payment / network_latency.

- It relied on three items from one normal rollout of catalog: the release (15:48:47), one
  failed readiness probe on the new pod 11 s later, and one refused connection at 15:49:03,
  when the old pod was stopped. The symptoms began at 15:52.
- The verifier rejected it on V2: `pod_failure` needs a crash loop, a back-off or a restart,
  and there is none. Its rollback was blocked.
- The deciding item was in the pack and not cited: time lost from order to payment, median
  2.1 to 868.9 ms, with payment's own work flat (49.2 to 52.6 ms).
- Three things pointed away from it. The scorer ranked catalog above payment, only because of
  that one probe (K = 1). None of the four traces shows the slow connection: three are from
  15:43 to 15:44, before it began, and one of those has 3,908 ms lost before catalog. And the
  only new error line in the pack names catalog.

**What changed after round B** (from an audit of the code; used in round C):

1. An `unknown` answer is never `evidence_verified`. `unknown` and `unsupported` answers are at
   most low and carry no action.
2. V3 no longer takes the time of a restart, back-off or OOMKilled event as the cause's start.
3. A probe that fails only within 2 minutes after a rollout of the same service is no platform
   signature. No weight changed. This also removes catalog's K on r-20261207-002; the rule was
   asked for by the audit, not for that run.
4. Redaction also covers `pwd`, `DB_PASS`, `private_key`, `Authorization: Basic` and AWS access
   key IDs.
5. Rule 19 of the prompt.

After these changes the verifier accepts the right answer in all 11 practice runs with a
cause. The citations are those of round B, and for r-20261207-002 payment's time-lost item.

**What round C got wrong:** r-20261205-003, which round B had right. It answered order /
network_latency (low, unsupported); right is payment / network_latency. It cited payment's
time-lost item and a trace that shows the same, so it had the right connection and category
but named the caller instead of the service reached over it. The verifier rejected it.

**Rule 19 in round C:** only r-20261207-002 got two hypotheses: payment / network_latency
first (verified, 0.86) and catalog / deployment_regression second (unsupported, 0.435). The
other 11 answers have one. With one answer per run, a run that flips between rounds can be
chance.

**What changed after round C:** the raw-log baseline got the same rule, for fairness. Nothing
in RootTrace changed.

**How far to trust this.** The category lines use general meanings and name no service,
version or number (a test checks it). But they were written after round A's misses, and
three of them (deployment_regression, network_latency, pod_failure) speak to exactly those
misses. A better score on the practice runs therefore proves little: only the sealed set v2
can show whether it helps. The v2 recordings existed while the prompt was being tuned, but
nobody opened them.

## Known and not fixed before the freeze

Found in the review of Dec 25. That review also led to four fixes made before the freeze:
`unknown` is scored alike for every system, the baseline's `deployment_regression` line, the
note on v2 in `eval/runs.yaml`, and no action on a `no_clear_fault` answer.

| No. | What | Where | When it matters |
|---|---|---|---|
| 5 | A reviewer cannot correct an `unknown` answer. It is always `unsupported`, and the only verdict allowed on that is "reject", so the real cause cannot be recorded | `backend/app/reviews/service.py`, `ALLOWED_VERDICTS` | live app; medium |
| 6 | Redaction misses `aws_secret_access_key=...`, a password inside escaped JSON, and `Basic ...` without the word "Authorization" | `backend/app/ai/redaction.py` | before any real logs are used; medium. Not new |
| 7 | A `network_latency` answer can pass while citing an item that says nothing about the network: V2 looks at the time lost that rca measured, not at what was cited | `backend/app/ai/verifier.py`, `_network_latency` | an answer can look better supported than it is; medium. Not new |
| 8 | Scoring the 12 practice runs again would label some of them "test", although `investigate_v3` was tuned on them | `eval/score.py`, `_splits` | never publish an `investigate_v3` result on `core`; low |
| 9 | A failed probe within 2 minutes after a rollout is no platform signature. If the live app investigates that early, a bad release loses this signal in the ranking; the event stays in the pack. From reading the code, not reproduced | `backend/app/rca/signatures.py`, `_pod_starting` | live app; low |

## Runs

All on `r-20261204-001`, 2026-12-05, one HTTP request each, thinking tokens not
reported, cost unknown (no price configured).

| Time (UTC) | Version | Model | Result | Tokens in / out | Latency |
|---|---|---|---|---|---|
| 13:04:38 | v0 | gemini-3.5-flash-lite | ok | 13,988 / 699 | 3.9 s |
| 13:05:47 | v0 (repeat) | gemini-3.5-flash-lite | ok | 13,988 / 687 | 3.3 s |
| 13:06:02 | v1 | gemini-3.5-flash-lite | ok | 14,235 / 1,012 | 7.6 s |
| 13:09:17 | v2 | gemini-3.5-flash-lite | ok | 14,285 / 1,151 | 5.0 s |
| 13:10:05 | v1 (repeat, final) | gemini-3.5-flash-lite | ok | 14,235 / 940 | 4.5 s |
| 13:10:27 | v1 | gemini-3.8-flash | **HTTP 504, no answer, not retried** | none | 28.3 s |

## Results

In every answered run: one hypothesis, `payment / deployment_regression`, symptoms
gateway and order, `evidence_verified`, 0.985 high, V1 to V6 passed, change verdict
coverage 1 of 1 (`likely_causal`), rollback proposed, no invented or dropped ID, no
contradicting citation, no unsupported hypothesis. This is what the model said, not a
judgement that it is right.

| Measure | v0 | v0 repeat | v1 | v1 repeat | v2 |
|---|---|---|---|---|---|
| Supporting citations | 3 | 3 | 4 | 4 | 6 |
| of which yes / partly / no | 3/0/0 | 2/1/0 | 4/0/0 | 3/1/0 | 6/0/0 |
| IDs in prose, yes / partly / no | 1/1/0 | 0/2/0 | 6/3/1 | 7/2/0 | 5/5/0 |
| IDs only in prose (mechanism, causality) | 0 | 0 | 2 | 5 | 3 |
| Mechanism sentences with an ID | 0 of 2 | 0 of 2 | 3 of 3 | 3 of 3 | 2 of 2 |
| Symptom services with a cited item | 0 of 2 | 0 of 2 | 2 of 2 | 2 of 2 | 2 of 2 |
| Overstatements | 1 | 0 | 0 | 0 | 0 |
| missing_evidence entries | 0 | 0 | 1 | 0 | 1 |
| data_gaps entries | 0 | 0 | 1 | 1 | 5 |
| Evidence requests | 0 | 0 | 1 | 1 | 1 |
| Uncertainty names a way to be wrong | no | no | yes | yes | yes |
| Output tokens | 699 | 687 | 1,012 | 940 | 1,151 |

The yes / partly / no marks and the overstatement counts were judged by Claude and are
to be reviewed by TG.

### Against repeat-to-repeat noise

| Change | Repeat spread | Verdict |
|---|---|---|
| v0 to v1: symptom services covered, 0 to 2 | none (0, 0 and 2, 2) | beyond noise |
| v0 to v1: IDs in the mechanism | none | beyond noise |
| v0 to v1: evidence requests 0 to 1; uncertainty names a way | none | beyond noise |
| v0 to v1: output tokens, about +40% | 12 (v0), 72 (v1) | beyond noise (a cost) |
| v0 to v1: missing_evidence | v1 gave 1 and 0 | **within noise** |
| v0 to v1: data_gaps | an earlier v0 run that day had 1 | **within noise** |
| v0 to v1: claim accuracy, overstatements | v0 itself varied | **within noise** |
| v1 to v2: data_gaps 1 to 5 | none (1, 1) | beyond the v1 spread; one v2 sample |
| v1 to v2: supporting citations 4 to 6 | none (4, 4) | beyond the v1 spread; one v2 sample |
| v1 to v2: IDs only in prose, "no" rows | 2 and 5; 1 and 0 | **within noise** |

## Choice of the final version

Rule set by TG before the v2 run: keep v2 only if it had fewer prose-only IDs than v1,
no "no" row, more data_gaps entries and no invented ID, with output tokens up by about
20% at most. v2 had 3 prose-only IDs against v1's 2, so **v1 is final** (the other
conditions held; output was +14% on the first v1 run).

The v1 repeat then gave 5 prose-only IDs. The measure that decided the choice moves
that much between identical runs, so these runs do not show that v1 is better than v2.
v2 stays in the repository as the alternative.

## Investigate model

gemini-3.8-flash returned 504 after 28.3 s with the client timeout at 30 s
(`RT_GEMINI_TIMEOUT_MS`, the default). A server deadline set by that timeout is the
likely cause; not confirmed. This model has so far answered only much smaller requests
(about 1,100 input tokens, against about 14,000 here).

## Pack check (listed for later; the pack was not changed)

| What an answer needed or missed | Seen in | Possible change |
|---|---|---|
| Code diff of the new version | missing_evidence or evidence requests of v1 and v2 | needs a collector; not small |
| Request payloads | named in uncertainty (v2, v1 repeat) | not collected |
| HTTP status codes: log templates mask them, so a 500 or 502 survives only in example lines | the v1 and v2 statements citing log items | small: keep the code after "HTTP" |
| CPU and memory are unavailable, but the pack does not say so | no run listed them as a gap | small: put the investigator's data gaps in the pack notes |
| Error log counts are capped at 500 and read as exact | all three log items | small: a note |
| Metric onsets (1-minute grid, 16:11:00) are 66 s after the first error log (16:09:54) | v2 states the spike started at 16:11 | note the resolution |
| No citable summary of where error traces originate | "originating in payment spans" rests on one trace | needs a new evidence item; not small |
| 17 Kubernetes events (about 3,200 estimated tokens) never cited; 15 of 18 metrics never cited | all five answers | trim candidates, after other incidents are checked |

Nothing was trimmed for the token budget; per-type caps left out 21 traces and 5
events. The pack is estimated at 11,216 tokens; the v0 request, which also carries the
instruction and schema, counted 13,988.

## Limitations

- S7 carries a descriptive commit annotation, so it is the easy case. The annotation is
  intended (part of the blueprint scenario; real deploys carry commit messages).
- One dev run plus repeats is a small sample: two runs each of v0 and v1, one of v2.
- Prompts get a cross-check on the S6 dev bundle before the Dec 8 freeze.
- The investigate model has not answered on this pack with any version.
- Claude wrote the prompt edits and judged the citation rows, and was not blind to the
  run. TG reviews both.
- Status and confidence were identical in every answered run, so they cannot tell these
  prompt versions apart.

Frozen for eval v1 on Dec 8: **investigate_v1**. In use since 2026-12-25:
**investigate_v3**.
