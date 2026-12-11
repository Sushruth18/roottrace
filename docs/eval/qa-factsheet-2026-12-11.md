# Round 2 Q&A fact sheet: evaluation, Gemini, verification, safety, failure handling

- **Date:** 2026-12-11. **main:** `ffb7cde`. Owner: TG.
- **Sources:** `eval/reports/2026-12-10/report.md` (the report), `docs/eval/eval-v1-summary.md` (the summary), `docs/eval/m13-canaries-2026-12-10.md` (M13), `docs/eval/r3-2026-12-10.md` (R3), `docs/ai/freeze-2026-12-08.md` (freeze), `docs/ai/model-decision-2026-12-07.md` (model decision). Paths are from the repo root; `report.md:23` means line 23 of the report.
- **Rules:** answer the question asked. Say which of designed / built / tested / measured applies. Quote only numbers in this sheet. Admit the limit, then say what mitigates it.

## 1. Numbers card

| What | Value | Source |
|---|---|---|
| Systems | RT (RootTrace) and B1 (one call on raw ERROR/CRITICAL log lines + alerts) | `report.md:12-15`; `eval/systems/b1_rawlog.py:1-5` |
| Model (both) | `gemini-3.5-flash-lite` | `report.md:12`, `:14` |
| Core runs | 12: 5 dev, 5 test, 2 controls | `eval/runs.yaml:3-15`; summary `:10` |
| Runs with a cause (M1 denominator) | 11 (all = dev + test + the harmless-change control) | `report.md:19`, `:25`; `docs/eval/metrics.md:26-32` |
| k | 1 (one answer per run per system) | `report.md:10` |
| Git | `3f798fe` (frozen), `ef22e02`, `06997f6` (resume passes) | `report.md:9` |
| M1 top-1, test | RT 3 of 5, B1 0 of 5 | `report.md:23` |
| M1 top-1, all | RT 6 of 11, B1 1 of 11 | `report.md:25` |
| M1b service only, test / all | RT 4 of 5 / 8 of 11; B1 3 of 5 / 6 of 11 | `report.md:26`, `:28` |
| M2 top-3, test / all | RT 3 of 5 / 6 of 11; B1 0 of 5 / 1 of 11 | `report.md:29`, `:31` |
| One test run is worth | 20 points (n = 5); no significance claimed | summary `:47`; `report.md:3`, `:159` |
| Misses and failures table | 20 rows: 16 miss, 2 false_positive, 2 harmless_change | `report.md:110-133` |
| …of which 503-degraded / not run | 0 / 0 (final answers: all 24 answered) | `report.md:45-47`; manifest `counts_by_status` |
| Earlier attempts replaced by `--resume` | 9 RT: 8 × "gemini 503 after 3 attempts", 1 not run (quota) | `report.md:135-147` |
| M5 cited IDs not in the input, before verification | RT 0 of 42, B1 0 of 24 | `report.md:32` |
| M5 invented citations shown | RT 0 (B1 unverified) | `report.md:33-34` |
| M5 human-graded sample | supports 16 of 20, partly 4, no 0 | `report.md:35`; `eval/reports/2026-12-10/m5_grading.csv` |
| M6 confident cause on a control | RT 1 of 2, B1 1 of 2 | `report.md:36`; controls `:52-61` |
| M10 input tokens (mean / median / max) | RT 11,260 / 11,574 / 13,974; B1 59,126 / 68,890 / 124,312 | `report.md:37` |
| M10 output tokens | RT 788 / 768 / 1,037; B1 581 / 578 / 771 | `report.md:38` |
| M10 thinking tokens | NOT MEASURED (not reported by the API) | `report.md:39` |
| M11 cost per investigation (list-price equivalent; free tier billed 0) | RT $0.0053 / $0.0052 / $0.0068; B1 $0.0192 / $0.0221 / $0.0392 | `report.md:19`, `:40` |
| M11 total, all 12 runs | RT $0.0642, B1 $0.2303 | `report.md:41` |
| M12 failed Gemini calls | RT 27 of 39, B1 1 of 13 | `report.md:42` |
| M12 retries | RT 19, B1 1 | `report.md:43` |
| Latency (mean / median / max) | RT 19.8 / 3.4 / 106.8 s; B1 3.9 / 4.0 / 5.9 s (pipeline latency, not time saved for a person) | `report.md:50`, `:165` |
| M13 slide line | "Planted canaries: 16 of 16 placements removed before Gemini (RT and B1). Canaries in stored packs: 0. gitleaks over full history: 0 findings." | M13 `:155` |
| gitleaks | 62 commits, 0 findings (that run used the default log options) | M13 `:126-128` |
| R3 forced 429 (dev bundle) | 3 attempts; backoff 2.16 s then 4.16 s; 0 real calls; reason in the API | R3 `:27-33` |
| R3 breaker | re-run at 69 s: "circuit open", 0 sent; after 120 s: 1 probe, then refused (half-open, by design) | R3 `:50-53` |
| Stand-by (demo check on the dev bundle, not an eval result) | 2 calls (1 real 503 + 1 ok), `done` in 22.3 s, payment / deployment_regression / high (0.985), 6 of 6 citations verified | R3 `:73-75`, `:83` |
| Models and limits, re-checked Dec 10 (published, free tier) | `gemini-3.6-flash` 5 RPM / 20 RPD / 250,000 TPM; `gemini-3.5-flash-lite` 15 / 50 / 250,000; both listed, no change from Dec 7 | model decision `:97-105` |
| Enforced limits | 3.6-flash rpm 4, rpd 20, reserve 5; flash-lite rpm 14, rpd 50, reserve 0 | `backend/app/ai/limits.toml` |
| Flash accuracy | NOT MEASURED (no Flash eval run) | freeze `:71` |
| Calibration (Brier) | NOT MEASURED | (no doc) |

## 2. Status card

Levels: designed → built → tested on fixtures (unit tests) → tested live (real Gemini or a real stack) → measured (a number in a committed report or doc).

| Capability | Level | Evidence |
|---|---|---|
| Evidence pack + redaction | measured | `backend/app/ai/evidence_pack.py:1-29` (redaction always on, `:20-25`); tests `backend/app/ai/tests/test_evidence_pack.py`, `test_redaction.py`; size M10 `report.md:37`, `:64-79`; secrets M13 |
| RCA scorer (candidates) | built, tested on fixtures | `backend/app/rca/` (74 tests pass); weights `backend/app/rca/config.py:18-20`. Its accuracy on its own is NOT MEASURED (B2 not built) |
| Gemini structured call | tested live, measured | JSON schema output, no tools: `backend/app/ai/gemini_client.py:125-135`; M12 `report.md:42-43` |
| Verifier V1–V6 | measured (V1 only) | `backend/app/ai/verifier.py:1-9`; V1 `:765-770`, V6 `:871-903`; M5 `report.md:32-35`. The accuracy of rules V2–V5 is NOT MEASURED separately |
| Confidence formula | built, tested on fixtures | `backend/app/ai/confidence.py:3`, levels `:12-13`; calibration NOT MEASURED |
| Degraded mode + breaker | tested live (injected 429, dev bundle) | `backend/app/ai/llm_policy.py:78-124` (threshold 3, open 120 s, `:90`); R3 `:27-53` |
| B1 baseline | measured | `eval/systems/b1_rawlog.py`; `report.md` |
| Harness / score / report | built, tested (127 eval tests), used for eval v1 | `eval/run_eval.py`, `eval/score.py`, `eval/report.py`; `eval/README.md:12-97` |
| M5 grading | measured | 20 of 20 rows graded (`m5_grading.csv`); drafted by a model, TG made the final grade on every row (summary `:131`) |
| Canary redaction | measured (planted test, offline) | M13 `:84-118`, `:155`; guard `backend/app/ai/prompting.py:33-42` |
| R3 (forced 429) | measured (dev bundle) | R3 `:27-53`. Fault modes built: `429`, `503`, `invalid_json`, `timeout` (`backend/app/ai/faults.py:27`); only 429 was run live |
| Auto-retry of degraded runs (`retry_degraded`) | designed only (stub) | `backend/app/workers/handlers.py:128-134` raises `NotImplementedError`; nothing enqueues it |
| `gemini-3.8-flash` table in `limits.toml` / `prices.toml` | not used in eval; not configured for demo in `.env.example` | `.env.example:8`, `:10` name 3.6-flash and 3.5-flash-lite; no code path names 3.8 (only a comment, `backend/app/ai/llm_config.py:54`). Demo PC `.env`: VERIFY WITH TEAM (SK) |
| B2 (scorer-only baseline), A0, A1 | not built, not measured | polish week |
| k = 3, Brier / calibration | not measured | polish week |
| R1, R2, R4 (incl. prompt injection) | not run | polish week |
| Flash confirmatory run | not run | freeze `:71` |
| Cost-growth study | not done | polish week |

## 3. Answers

Each answer has: **Say** (under 15 s), **Detail**, **If they push**, **Source**.

**a. How do you know the diagnosis is right?**
- **Say:** "On 5 held-out test runs, RootTrace put the right service and category first in 3 of 5; the raw-log baseline on the same model got 0 of 5. With 5 runs, one run is 20 points, so we claim no significance."
- **Detail:** across all 11 runs with a cause: 6 of 11 vs 1 of 11. Service only: 4 of 5 vs 3 of 5 on test. Every miss is in the report.
- **If they push** ("so it works?"): "It works on our 11 synthetic incidents, k = 1, one model. That's evidence, not proof; k = 3 and more runs are polish week."
- **Source:** `report.md:23-31`, `:3`; summary `:37-47`.

**b. Why is B1 a fair baseline? What is its limitation?**
- **Say:** "Same model, same output schema, same thinking level and output cap, same 3-attempt budget, same redaction. The only difference is the input: raw error logs instead of our evidence pack."
- **Detail:** B1 sees only the ERROR/CRITICAL lines the bundle kept (at most 500 per service) plus alerts: no metrics, traces, k8s events or change history. In 4 of 12 bundles that is 2 lines or fewer. Token cap 210,000.
- **If they push** ("a strawman?"): "It isn't trivial: it got the service right in 6 of 11. The stronger baseline, the scorer alone (B2), is not built yet."
- **Source:** `eval/systems/b1_rawlog.py:1-5`, `:72`; freeze `:27`, `:55`; `report.md:11`, `:155`.

**c. What did you miss, and why?**
- **Say:** "Every miss is in the report. RT missed 2 test runs and 2 dev runs. All four are two fault types: a payment network delay and memory exhaustion that read as a pod failure. The baseline missed those too."
- **Detail:** RT misses: `r-20261206-005` (order / unknown, truth payment / network_latency), `r-20261206-009` (order / pod_failure, truth memory_exhaustion), and on dev `r-20261205-003`, `r-20261206-008`. These weak spots were not tuned after the freeze.
- **If they push** ("and the 503s?"): "A degraded or not-run job counts as a miss. Google's 503s degraded 8 RT runs on Dec 8 and 1 was not run; all 9 were re-run under the frozen `--resume` rule, and the replaced attempts are listed in the report. The final 24 answers include 0 degraded."
- **Source:** `report.md:19`, `:110-133`, `:135-147`; summary `:129`.

**d. Your eval ran on Flash-Lite, but the demo uses Flash. Isn't that inconsistent?**
- **Say:** "Yes, and the report says so. The free tier gives us 20 Flash calls a day. Eval v1 needed 24 calls plus re-runs, so it ran on Flash-Lite. The Flash confirmatory run moved to polish week."
- **Detail:** both systems used the same model, so the comparison is fair. We have no Flash accuracy number.
- **If they push** ("so the demo model is untested?"): "Flash answered our stand-by check on the dev bundle, but that's a demo check, not an eval result."
- **Source:** `report.md:164`; freeze `:71`; model decision `:47-56`, `:103`; R3 `:73-83`.

**e. How do you stop hallucinated evidence?**
- **Say:** "Gemini can only cite evidence IDs from the pack we give it. The verifier drops any ID that isn't in the pack and scrubs it from the text. In eval v1 that happened 0 times in 42 citations."
- **Detail:** V1 checks that the IDs exist. V2–V6 check the claim against the evidence and block an action on an unsupported hypothesis. A person graded 20 sampled citations: 16 support the claim, 4 partly, 0 not.
- **If they push** ("does verified mean true?"): "No. 'Verified' means the cited evidence exists and is consistent with the claim, not that the claim is true. That's written in the verifier itself."
- **Source:** `backend/app/ai/verifier.py:1-9`, `:680-698`, `:765-770`, `:956`; `report.md:32-35`.

**f. What exactly does Gemini see, and how big is it?**
- **Say:** "A redacted evidence pack: incident and alerts, service topology, data coverage, the scorer's top 5 candidates labelled as a heuristic prior, and evidence items with IDs. That's about 11,600 tokens at the median."
- **Detail:** RT input tokens: mean 11,260, median 11,574, max 13,974. It never sees ground truth, raw secrets, ConfigMap values (replaced by tags unless allow-listed), span attributes or status messages, change annotation values or alert annotations. It has no tool access.
- **If they push** ("why not send everything?"): "B1 does send raw logs: median 68,890 tokens and up to 124,312."
- **Source:** `backend/app/ai/evidence_pack.py:3-25`; `report.md:37`, `:64-79`; M13 `:100-106`; `backend/app/ai/gemini_client.py:128-134`.

**g. Why do you need Gemini at all if you have a scorer?**
- **Say:** "Honest answer: we haven't measured the scorer alone (B2); that's planned for polish week. What we have measured is that RootTrace with Gemini beats raw logs with Gemini on the same model."
- **Detail:** Gemini writes the mechanism, picks the category and cites evidence. The scorer ranks services only. In degraded mode the scorer's first candidate is kept, labelled "rule-based (not scored)".
- **If they push:** "Say: not measured yet; planned for polish week."
- **Source:** `docs/eval/metrics.md:28-29`; `backend/app/ai/evidence_pack.py:4-5`.

**h. What happens when Gemini is down or rate-limited?**
- **Say:** "We forced 429s: 3 attempts with 2 and 4 second backoff, then the investigation ended 'degraded' with the reason in the API. A re-run 69 seconds later was refused by the circuit breaker, so nothing was sent."
- **Detail:** breaker: 3 failures open it for 120 s; then one probe. A failed probe reopens it (as designed). Evidence and the scorer's candidates are kept and returned by the API. Today the UI banner is generic: it doesn't show the reason, and the candidates aren't rendered yet (SU, Sev-1).
- **If they push** ("does it recover itself?"): see u.
- **Source:** R3 `:27-53`, `:57-65`, `:103`; `backend/app/ai/llm_policy.py:83`, `:90`; `backend/app/ai/investigator.py:571-582`.

**i. How do you keep secrets out of Gemini?**
- **Say:** "Redaction is always on before anything enters the pack, and a final check refuses any payload holding a known canary. We planted 4 canary secrets in 7 places each: all 16 that could reach a prompt were removed, 0 leaked. gitleaks: 0 findings."
- **Detail:** B1 is redacted too. Limits: the eval inputs held 0 canaries, so eval v1 itself proves nothing about redaction; the planted test is the evidence. Canary #4 (`password_pair`) is not seeded in ShopLite. For `pg_url_password` and `password_pair` the payload check catches them only because it knows the canary values; a real secret logged without context would not be caught. Prompts were checked by rebuilding them offline.
- **If they push:** "That's a known gap: context-free secret detection is a v2 item."
- **Source:** M13 `:107-118`, `:126-128`, `:131-151`, `:155`; `backend/app/ai/prompting.py:33-42`; `backend/app/ai/investigator.py:479-491`; `eval/systems/b1_rawlog.py:72`, `:131`.

**j. Could you have tuned on the test set?**
- **Say:** "No. The prompt was tuned on one dev bundle, r-20261204-001, which is not in the eval set. We froze 16 files by hash before the eval started, and they still match. Ground truth was committed two days earlier and is only read by the scorer."
- **Detail:** frozen at 19:23 IST Dec 8; the freeze doc was committed as `3f798fe` at 20:00:16 IST; the eval started 14:30:54Z (20:00:54 IST). Ground truth committed Dec 6 (`641c280`). Tests fail if the investigator, rca or harness source mentions ground truth.
- **If they push** ("you wrote the ground truth"): "Yes, it's our own ground truth on injected faults; that's a stated threat."
- **Source:** `docs/ai/prompt-log.md:3`; `eval/runs.yaml:16-17`; freeze `:5`, `:12-28`, `:67`; `backend/app/ai/tests/test_investigator.py:481`; `backend/app/rca/tests/test_source_scan.py:16`; `eval/tests/test_run_eval.py:494`; `report.md:161`.

**k. How confident is the confidence score?**
- **Say:** "It's a fixed formula, not the model's own guess: mostly verified-evidence share and agreement with the scorer. It is not calibrated: we haven't measured Brier or calibration yet."
- **Detail:** c = 0.45 verified share + 0.25 scorer agreement + 0.15 coverage + 0.15 model label − 0.30 for a verified contradiction. Low below 0.45, high above 0.70.
- **If they push:** "Say: not measured yet; planned for polish week (k = 3 and a Brier score)."
- **Source:** `backend/app/ai/confidence.py:3`, `:12-13`, `:29-43`.

**l. The catalog deploy 2 minutes before: how do you not blame it?**
- **Say:** "Designed: the scorer gives a recent change only 10% weight, decaying over 5 minutes, and Gemini must give every change a verdict. Measured: on our one harmless-change control, RootTrace did blame the catalog change. That's in the report."
- **Detail:** on `r-20261207-002`, RT ranked catalog / deployment_regression at medium (0.56) and marked the change `likely_causal`. The verifier marked that hypothesis `unsupported` and V6 blocked the proposed catalog rollback. But medium confidence still counts as a false positive.
- **If they push:** "The verifier stopped the action, not the wrong answer. One control run is too few; more controls are polish week."
- **Source:** `backend/app/rca/config.py:20`, `:70-71`; `report.md:58-60`, `:129-131`; `eval/answers/20261208-gemini-3.5-flash-lite-3f798fe/RT/r-20261207-002.r1.json`; `backend/app/ai/verifier.py:887-889`.

**m. Prompt injection in logs?**
- **Say:** "Designed defences: structured JSON output only, no tools, a closed evidence set, suspicious text flagged in the pack, the verifier, and actions that need human approval through a separate executor. We haven't run an injection test (R4)."
- **Detail:** the model can't act. The worst case is a wrong hypothesis, which the verifier and a human review.
- **If they push:** "Say: not measured yet; planned for polish week."
- **Source:** `backend/app/ai/gemini_client.py:128-134`; `backend/app/ai/evidence_pack.py:13-15`, `:27-29`; `backend/app/ai/verifier.py:641-662`; `CLAUDE.md` (only `backend/executor/` writes to Kubernetes, with an HMAC approval token).

**n. Cost per incident, and at scale?**
- **Say:** "About half a cent per investigation at Flash-Lite list price: $0.0053 mean, against $0.0192 for the raw-log baseline. All 12 runs cost $0.0642 equivalent; the free tier billed 0. We haven't done a cost-growth study."
- **Detail:** about 11,600 input tokens at the median. One Flash call in the stand-by check cost $0.0299 at list price (dev bundle, one call).
- **If they push** ("at 1,000 incidents a day?"): "Say: not measured yet; planned for polish week."
- **Source:** `report.md:19`, `:40-41`; R3 `:73`.

**o. Can a judge reproduce this?**
- **Say:** "Yes: the bundles, the answers, the frozen code and the report are in the repo, with the commands in eval/README. Ground truth is committed too and only the scorer reads it."
- **Detail:** plan only: `uv run --project backend python eval/run_eval.py --systems RT,B1 --runs core --dry-run`. Score: `eval/score.py --answers eval/answers/<eval_id> --ground-truth eval/ground_truth`. Re-running Gemini needs a key and gives non-deterministic answers.
- **If they push** ("tried on a fresh clone?"): VERIFY WITH TEAM. A fresh-clone test and re-scoring the committed answers were not run as part of this audit.
- **Source:** `eval/README.md:12-20`, `:84-97`; `report.md:162`.

**p. What did you (TG) personally build?**
- **Say:** "The AI side and the evaluation: the Gemini client with bounded retries and a breaker, the redactor, the evidence pack, the RCA scorer, the verifier and confidence, the investigator, and the eval harness, scoring and report."
- **Detail (from git):** `6158ead` schema and structured output; `d156d83` Gemini client; `8d1118b` redactor with canaries; `04db820` RCA scoring engine; `72e9cb4` verifier V1–V6, confidence, degraded mode, investigator; `1b10e05` prompt tuning on the dev run; `c865632`, `ef11f07`, `fb8d685`, `bd5e0b0` harness, scoring, report, re-run rule, parity test; `3f798fe` freeze; Dec 10 eval results, M13 and R3.
- **Hard problem:** Google 503s on Dec 8 degraded 8 runs. I kept the freeze: a re-run rule decided before the eval, applied the same way to RT and B1. Every replaced attempt is kept as `.prev-N` and listed in the report.
- **Source:** `git log --author=Tejas`; `eval/answer.py:135-147`; `report.md:135-147`.

**q. What's the weakest part of the evaluation?**
- **Say:** "Small n: 5 test runs, one answer each, one model, a synthetic app, our own ground truth on injected faults. That's why we report counts, every miss, and claim no significance."
- **Detail:** mitigations: a dev/test split, a freeze before the eval, ground truth isolated by tests, a same-model baseline, a human-graded citation sample.
- **Source:** `report.md:157-166`.

**r. "You have 12 core runs; why is M1 over 11?"**
- **Say:** "M1 counts runs that have a cause. One control, r-20261207-001, has no fault, so there's no right answer to rank. It's scored by M6 instead: RT said low confidence there, which counts as correct; B1 asserted a cause."
- **Detail:** the harmless-change control (`r-20261207-002`) does have a cause, so it counts in "all" but in neither dev nor test: 11 = 5 + 5 + 1.
- **Source:** `report.md:19`, `:54-59`; `docs/eval/metrics.md:26-32`; `eval/runs.yaml:14-15`.

**s. "27 of 39 RT calls failed?"**
- **Say:** "Google returned 503s on the free tier on Dec 8. Each run had the frozen 3-attempt budget, so 8 runs used all 3 and degraded, and 1 wasn't run when the call budget ran out. All 9 were re-run on Dec 10 under the frozen resume rule, and every replaced attempt is in the report."
- **Detail:** 8 × 3 = 24 failed calls in the replaced attempts, plus 3 failed calls inside the 3 runs that did answer on Dec 8. On Dec 10 RT made 9 of 9 successful calls.
- **Correction:** B1 does **not** have a 1-attempt budget. RT and B1 both get 3 attempts. B1 made 13 calls because it ran on Dec 10: 12 jobs + 1 retry after one 503.
- **Source:** `report.md:42-43`, `:135-147`; summary `:10`, `:49`; freeze `:26-27`, `:55`.

**t. "RT latency max 106.8 s but median 3.4 s?"**
- **Say:** "The three slow runs are the three RT answers from Dec 8, during Google's 503 spell: 106.8, 61.6 and 39.5 seconds. The nine Dec 10 answers took 2.8 to 3.8 seconds. This is pipeline latency on a bundle, not time saved for a person."
- **Detail:** from the committed answer files: `r-20261206-008` had one 503 after 30.5 s, then a 73.4 s successful call. `r-20261207-001` had two 503s (8.0 s, 1.8 s), then a 44.9 s call. `r-20261206-009` had one 39.5 s call. So it's mostly slow model responses that day, not our backoff. Make no time-to-diagnosis claim.
- **Source:** `report.md:50`, `:81-108`, `:165`; `eval/answers/20261208-gemini-3.5-flash-lite-3f798fe/RT/`.

**u. "Do degraded investigations retry automatically?"**
- **Say:** "No. A person re-runs the investigation with one click (an API call). The circuit breaker stops us burning quota while Gemini is down. Automatic retry is designed but not built: polish week."
- **Detail:** `retry_degraded` raises `NotImplementedError` and nothing enqueues it. Re-run: `POST /api/incidents/{id}/investigations`. Breaker: 3 failures, then 120 s.
- **Source:** `backend/app/workers/handlers.py:128-134`, `:169`; `backend/app/api/investigations.py:42-43`; `backend/app/ai/llm_policy.py:90`.

**v. "RT flagged a cause on 1 of 2 controls; isn't that a false alarm?"**
- **Say:** "Yes, one. On the no-fault control RT stayed at low confidence (correct); the baseline asserted a cause. On the harmless-change control RT blamed the catalog deploy at medium. That's the false positive."
- **Detail:** the verifier marked that hypothesis unsupported and blocked the proposed catalog rollback (V6), so nothing would run without a person. It didn't stop the medium-confidence answer or the `likely_causal` verdict on the change.
- **Source:** `report.md:36`, `:54-60`, `:127-133`; `backend/app/ai/verifier.py:887-889`.

**w. "B1 used ~5× more input tokens but cost less per call?"**
- **Say:** "It's the other way round: B1 cost more. $0.0192 mean per investigation against $0.0053 for RootTrace. B1 reads raw logs, a median of 68,890 input tokens; RootTrace reads an evidence pack, median 11,574."
- **Detail:** each investigation is one successful call, so per call is the same picture. B1 is cheap only where a bundle kept few error lines: 654–836 tokens on 4 bundles.
- **Source:** `report.md:37`, `:40`, `:64-79`.

**x. "Test split: RT 3 of 5 vs B1 0 of 5: so RT is better?"**
- **Say:** "Better on these 5 runs, not significantly: one run is 20 points. RT was also 3 of 5 on dev, and the prompt was tuned only on r-20261204-001, which is not in the eval set."
- **Source:** `report.md:23-24`; summary `:47`; `eval/runs.yaml:16-17`; `docs/ai/prompt-log.md:3`.

**y. The stand-by result.**
- **Say:** "That's a demo check on the dev bundle, not an eval result: Flash diagnosed payment / deployment_regression at high, 0.985, with 6 of 6 citations verified, after one real 503 and a retry."
- **Source:** R3 `:73-75`, `:83`.

## 4. Never say

- "autonomous", "production-ready", "self-healing".
- "auto-retry" or "it retries degraded investigations by itself" (it doesn't: `handlers.py:134`).
- "calibrated" or "the confidence is a probability" (Brier not measured).
- "significantly better", "beats B1 significantly", "RT is 3× better" or any ratio on n = 5.
- Any Flash accuracy number. The stand-by is one demo check, not an accuracy result.
- "B1 has a 1-attempt budget" (both have 3: freeze `:27`, `:55`).
- "Verified means correct" (it means consistent with cited evidence: `verifier.py:6-7`).
- "We tested prompt injection" (R4 not run).
- "Eval v1 proves redaction works" (its inputs held 0 canaries; the planted test is the evidence).
- "The UI shows the rule-based ranking / the failure reason when Gemini is down" (it doesn't yet: R3 issue 1).
- Any time-to-diagnosis or MTTR saving (latency is pipeline latency on a bundle).
- Any number not in this sheet.

## 5. Mismatches

`docs/eval/eval-v1-summary.md` agrees with the report on every value, so it was not edited.

| Location | Value shown | Report value | Owner |
|---|---|---|---|
| `frontend/src/mocks/s7.ts:697-723` (shown only with `VITE_USE_MOCKS=true`) | mock eval `20261207-mock-s7-core`: RT top-1 test 4 of 5, dev 5 of 5, all 10 of 11; service test 5 of 5 | RT top-1 test 3 of 5, dev 3 of 5, all 6 of 11; service test 4 of 5 (`report.md:23-26`) | SU |
| `docs/eval/metrics.md:8-9` | "About 10 test runs: one run moves accuracy by 10 points" | 5 test runs (`report.md:23`): one run = 20 points (summary `:47`) | TG (doc only; not edited under this freeze) |
| UI degraded banner, `frontend/src/components/incident/DiagnosisTab.tsx:80` | "ranking below is rule-based only" (no ranking is rendered) | n/a (claim, not a number); R3 `:30`, `:103` | SU |
| Team prompt for question s | "B1 made fewer calls (1 attempt budget)" | B1 budget is 3; 13 calls = 12 jobs + 1 retry (`report.md:42-43`; freeze `:27`, `:55`) | TG (talk track only) |

No slides or demo-script files are in the repo, so they were not checked.
