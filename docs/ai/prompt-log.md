# Prompt log: the investigate system instruction

Tuned only on dev run `r-20261204-001`. Every rule is generic: none names a service,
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

Candidate for the Dec 8 freeze: **investigate_v1**
