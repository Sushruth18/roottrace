# Round 2 Q&A fact sheet: evaluation, Gemini, verification, safety, failure handling

- **Date:** 2026-12-11. **main:** `ffb7cde`. Owner: TG. Updated after the judge drill (67 of 102).
- **Sources:** `eval/reports/2026-12-10/report.md` (the report), `docs/eval/eval-v1-summary.md` (the summary), `docs/eval/m13-canaries-2026-12-10.md` (M13), `docs/eval/r3-2026-12-10.md` (R3), `docs/ai/freeze-2026-12-08.md` (freeze), `docs/ai/model-decision-2026-12-07.md` (model decision). Paths are from the repo root; `report.md:23` means line 23 of the report.
- **Rules:** answer the question asked. Say which of designed / built / tested / measured applies. Quote only numbers in this sheet. Under pressure: **concede in a clause → one limiting fact → what's next.**

## Say it out loud: 12 numbers to know cold

| # | Number | Source |
|---|---|---|
| 1 | 12 core runs = 5 dev + 5 test + 2 controls; M1 is over the 11 with a cause | `eval/runs.yaml:3-15`; summary `:10`; `report.md:19`, `:25` |
| 2 | M1 top-1, test: RT 3 of 5, B1 0 of 5 (one run = 20 points) | `report.md:23`; summary `:47` |
| 3 | M1 top-1, all: RT 6 of 11, B1 1 of 11 | `report.md:25` |
| 4 | M1b service only, all: RT 8 of 11, B1 6 of 11 | `report.md:28` |
| 5 | M5 cited IDs not in the input: RT 0 of 42 (B1 0 of 24) | `report.md:32` |
| 6 | M5 human-graded: 16 of 20 support, 4 of 20 partly, 0 of 20 no | `report.md:35` |
| 7 | M6 confident cause on a control: RT 1 of 2, B1 1 of 2 | `report.md:36` |
| 8 | M10 median input tokens: RT 11,574, B1 68,890 | `report.md:37` |
| 9 | M11 mean cost per investigation: RT $0.0053, B1 $0.0192 (list price; free tier billed 0) | `report.md:19`, `:40` |
| 10 | M12 failed calls: RT 27 of 39, B1 1 of 13; on Dec 10 RT 9 of 9 succeeded | `report.md:42`; summary `:49` |
| 11 | M13 planted canaries: 16 of 16 reachable placements removed, 0 leaked | M13 `:107-109`, `:155` |
| 12 | R3 forced 429: 3 attempts, backoff 2.16 s then 4.16 s; re-run at 69 s refused, 0 calls sent | R3 `:27-28`, `:50` |

## Corrections (from the drill)

| Claim I made | Correct version | Source |
|---|---|---|
| "Network delay and memory exhaustion read as pod failure" | Only memory exhaustion was read as pod_failure (right service, wrong category: `r-20261206-008`, `-009`). The network delay was a **wrong-service** miss: RT named order twice (`r-20261205-003`, `r-20261206-005`) and catalog once (`r-20261207-002`) | `report.md:115`, `:120`, `:123`, `:125`, `:129` |
| "Never ground truth or secrets" | Secrets are redacted **by pattern**. A real secret logged without recognisable context would not be caught | M13 `:144-149` |
| "Slow runs were Dec 8 503s" | The three slow RT runs are the three answers from Dec 8. `r-20261206-009` had no 503: one 39.5 s call. Mostly slow model responses that day, not backoff | `report.md:101`, `:103`, `:105`; `eval/answers/20261208-gemini-3.5-flash-lite-3f798fe/RT/r-20261206-009.r1.json` (`calls`: attempt 1, `ok`, 39,451 ms) |
| "6 of 11" (unlabelled), "scored on 11 of the runs" (unexplained) | "6 of 11 across all runs with a cause"; the no-fault control is scored by M6 instead | `report.md:19`, `:25`; `docs/eval/metrics.md:26-32` |

## Decisions for the team (not an answer)

**Does the 1-line degraded-banner text fix count as Sev-0 if the demo could hit degraded mode?**

- **Recommendation: YES if the demo makes live Flash calls; NO if it only shows an investigation that's already finished.** Owners: SU (the fix), TG + SU (the decision). The "only Sev-0 after the freeze" rule is the team's Dec 11 brief, not in a committed doc: VERIFY.
- **Evidence the demo can hit degraded mode:**
  - Flash allows 15 normal attempts a day after the 5-call demo reserve, and the reserve can't be used yet. After 15 attempts "a live investigation ends degraded ('quota'), and the fallback does not run for a quota block" (model decision `:52-56`, `:78-80`). Rehearsals draw from the same quota day, which resets at 1:30 pm IST (model decision `:42-43`).
  - Flash returned a real 503 in the stand-by test (1 of 2 calls; R3 `:73`). With `RT_GEMINI_FALLBACK=true` (`.env.example:12`) a 503 after the Flash attempts gets one Flash-Lite call, which lowers but doesn't remove the risk.
- **What a judge would see:** "ranking below is rule-based only" with no ranking below. No false diagnosis: the status is "degraded" and the hypotheses area says "No hypotheses generated yet" (R3 `:30`, `:103`).
- **Size of the fix:** the text at `frontend/src/components/incident/DiagnosisTab.tsx:80` (1 line), or rendering `candidates`, which is about 15 lines (R3 `:103`).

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
| M5 sample | 20 of RT's rank-1 citations, seeded (SAMPLE = 20, SEED = 2026) | `eval/score.py:68-69`, `:455-458` |
| M5 inter-rater agreement | NOT MEASURED (one grader) | summary `:131` |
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
| Scorer's first pick vs Gemini's, per run | NOT MEASURED (not recorded for answered runs) | `eval/systems/rt.py:174-184` |
| Models and limits, re-checked Dec 10 (published, free tier) | `gemini-3.6-flash` 5 RPM / 20 RPD / 250,000 TPM; `gemini-3.5-flash-lite` 15 / 50 / 250,000; both listed, no change from Dec 7 | model decision `:97-105` |
| Enforced limits | 3.6-flash rpm 4, rpd 20, reserve 5; flash-lite rpm 14, rpd 50, reserve 0 | `backend/app/ai/limits.toml` |
| Flash accuracy | NOT MEASURED (no Flash eval run) | freeze `:71` |
| Calibration (Brier) | NOT MEASURED | (no doc) |
| Cost at scale | NOT MEASURED | (no doc) |

## 2. Status card

Levels: designed → built → tested on fixtures (unit tests) → tested live (real Gemini or a real stack) → measured (a number in a committed report or doc).

| Capability | Level | Evidence |
|---|---|---|
| Evidence pack + redaction | measured | `backend/app/ai/evidence_pack.py:1-29` (redaction always on, `:20-25`; deterministic, `:7-8`); tests `backend/app/ai/tests/test_evidence_pack.py`, `test_redaction.py`; size M10 `report.md:37`, `:64-79`; secrets M13 |
| RCA scorer (candidates) | built, tested on fixtures | `backend/app/rca/` (74 tests pass); weights `backend/app/rca/config.py:18-20`; candidates carry a service and scores, no fault category (`backend/app/rca/types.py:240-252`). Its accuracy on its own is NOT MEASURED (B2 not built) |
| Gemini structured call | tested live, measured | JSON schema output, no tools: `backend/app/ai/gemini_client.py:125-135`; M12 `report.md:42-43` |
| Verifier V1–V6 | measured (V1 only) | `backend/app/ai/verifier.py:1-9`; V1 `:765-770`, V2 `:455-462`, V6 `:871-903`; M5 `report.md:32-35`. The accuracy of rules V2–V5 is NOT MEASURED separately |
| Confidence formula | built, tested on fixtures | `backend/app/ai/confidence.py:3`, levels `:12-13`; the penalty applies only to a verified contradiction (`:94-96`); calibration NOT MEASURED |
| Degraded mode + breaker | tested live (injected 429, dev bundle) | `backend/app/ai/llm_policy.py:78-124` (threshold 3, open 120 s, `:90`); R3 `:27-53` |
| B1 baseline | measured | `eval/systems/b1_rawlog.py`; `report.md` |
| Harness / score / report | built, tested (127 eval tests), used for eval v1 | `eval/run_eval.py`, `eval/score.py`, `eval/report.py`; `eval/README.md:12-97` |
| M5 grading | measured | 20 of 20 rows graded (`m5_grading.csv`); seeded sample (`eval/score.py:68-69`); drafted by a model, TG made the final grade on every row (summary `:131`) |
| Canary redaction | measured (planted test, offline) | M13 `:84-118`, `:155`; guard `backend/app/ai/prompting.py:33-42` |
| R3 (forced 429) | measured (dev bundle) | R3 `:27-53`. Fault modes built: `429`, `503`, `invalid_json`, `timeout` (`backend/app/ai/faults.py:27`); only 429 was run live |
| Auto-retry of degraded runs (`retry_degraded`) | designed only (stub) | `backend/app/workers/handlers.py:128-134` raises `NotImplementedError`; nothing enqueues it |
| `gemini-3.8-flash` table in `limits.toml` / `prices.toml` | not used in eval; not configured for demo in `.env.example` | `.env.example:8`, `:10` name 3.6-flash and 3.5-flash-lite; no code path names 3.8 (only a comment, `backend/app/ai/llm_config.py:54`). Demo PC `.env`: VERIFY WITH TEAM (SK) |
| Fresh-clone re-score of the committed answers | not done | VERIFY: run tonight (answer o) |
| B2 (scorer-only baseline), A0, A1 | not built, not measured | polish week |
| k = 3, Brier / calibration | not measured | polish week |
| R1, R2, R4 (incl. prompt injection) | not run | polish week |
| Flash confirmatory run | not run | freeze `:71` |
| Cost-growth study | not done | polish week |

## 3. Answers

Each answer has: **Say** (under 40 words), **Detail**, **If they push**, **Source**.

**a. How do you know the diagnosis is right?**
- **Say:** "On 5 held-out test runs, RootTrace put the right service and category first in 3 of 5; the raw-log baseline on the same model got 0 of 5. With 5 runs, one run is 20 points, so we claim no significance."
- **Detail:** across all 11 runs with a cause: 6 of 11 vs 1 of 11. Service only: 4 of 5 vs 3 of 5 on test. Every miss is in the report. "Dev" means the first run of each fault type, not tuning data: the prompt was tuned only on `r-20261204-001`, outside the set.
- **If they push** ("so it works?"): "It works on our 11 synthetic incidents, k = 1, one model. That's evidence, not proof; k = 3 and more runs are polish week."
- **Source:** `report.md:23-31`, `:3`; summary `:37-47`; `docs/eval/metrics.md:12-13`; `eval/runs.yaml:16-17`.

**b. Why is B1 a fair baseline? Isn't it rigged?**
- **Say:** "Fair point: 4 of 12 bundles gave B1 two log lines or fewer. But RootTrace's three test wins came on bundles where B1 read 88,682 to 124,312 tokens. A stronger scorer-only baseline is next week."
- **Detail:**
  - Parity: same model, output schema, thinking level, output cap, 3-attempt budget and redaction (`b1_rawlog.py:3-4`, `:72`; freeze `:27`, `:55`).
  - Limit: ERROR/CRITICAL lines only (at most 500 per service) plus alerts; no metrics, traces, k8s events or changes (`report.md:155`).
  - The thin bundles (B1 input 654, 690, 836, 732 tokens) are `r-20261205-003`, `r-20261206-005`, `r-20261207-001`, `r-20261207-002`. RT also missed both network-delay runs among them.
  - RT's test wins `r-20261206-003`, `-004`, `-007` had B1 inputs of 124,312, 90,966 and 88,682.
  - Not a strawman: B1 named the right service in 6 of 11.
- **If they push** ("why not a stronger baseline?"): "The scorer alone (B2) is the stronger one; it isn't built yet. It's first for polish week."
- **Source:** `report.md:28`, `:70`, `:72-75`, `:78-79`, `:93`, `:95`, `:99`, `:155`.

**c. What did you miss, and why?**
- **Say:** "Two fault types, in both systems. The payment network delay: we named the wrong service three times. Memory exhaustion: right service, called a pod failure, twice. We saw it after the freeze, didn't tune for it, and it's next."
- **Detail:** RT has 5 misses in 11:
  - dev `r-20261205-003` (order / cpu_saturation; truth payment / network_latency);
  - test `r-20261206-005` (order / unknown; same truth);
  - dev `r-20261206-008` and test `r-20261206-009` (order / pod_failure; truth memory_exhaustion);
  - the harmless-change control `r-20261207-002` (catalog / deployment_regression; truth payment / network_latency again).

  B1 missed the same two fault types.
- **If they push** ("and the 503s?"): "A degraded or not-run job counts as a miss. Google's 503s degraded 8 RT runs on Dec 8 and 1 wasn't run; all 9 were re-run under a rule frozen before the eval and are listed in the report. The final 24 answers include 0 degraded."
- **Source:** `report.md:19`, `:45-47`, `:114-133`, `:135-147`; summary `:129`.

**d. Your eval ran on Flash-Lite, but the demo uses Flash. Isn't that inconsistent?**
- **Say:** "Yes, and the report says so. Flash's free tier allows 20 calls a day; eval v1 needed 24 plus re-runs, so both systems ran on Flash-Lite. The Flash run moved to polish week."
- **Detail:** both systems used the same model, so the comparison of pipelines is fair. We have no Flash accuracy number.
- **If they push** ("so the demo model is untested?"): "For accuracy, yes. Flash passed a demo check on the dev bundle, which isn't an eval result."
- **Source:** `report.md:164`; freeze `:71`; model decision `:47-56`, `:103`; R3 `:73-83`.

**e. How do you stop hallucinated evidence? Who checked the citations?**
- **Say:** "Gemini can only cite IDs from the pack we give it; the verifier drops any that aren't there. It cited 42 and invented 0. Whether each item supports its claim we checked by hand: 16 of 20 yes, 4 partly, 0 no."
- **Detail:**
  - V1 checks that the IDs exist. V2–V6 check the claim against the evidence and block an action on an unsupported hypothesis.
  - "Verified" means consistent with the cited evidence, not true.
  - M5 method: a seeded sample of 20 of RT's rank-1 citations (SAMPLE = 20, SEED = 2026). The rule is "does the cited item alone show the claim?", with "partly" where it needs other evidence. A model drafted the grades and TG made the final grade on every row. The graded CSV is committed.
- **If they push** ("isn't that the model grading itself?" / "one grader?"): "A model drafted, I decided every row against a fixed rule, and the sheet is committed for anyone to regrade. One grader is a real limit; inter-rater agreement is not measured."
- **Source:** `backend/app/ai/verifier.py:1-9`, `:680-698`, `:765-770`, `:956`; `report.md:32-35`; `eval/score.py:68-69`, `:455-458`; summary `:131`.

**f. What exactly does Gemini see, and how big is it?**
- **Say:** "A redacted evidence pack, 11,574 tokens at the median: alerts, topology, coverage, our scorer's top 5 as a prior, and evidence items with IDs. It never sees ground truth or the cluster; secrets are redacted by pattern."
- **Detail:**
  - RT input tokens: mean 11,260, max 13,974.
  - Not sent: ConfigMap values (replaced by tags unless allow-listed), span attributes and status messages, change annotation values, alert annotations.
  - No tools in the request.
- **If they push** ("can a secret get through?"): "Yes, one logged without recognisable context. Our planted test removed 16 of 16 reachable canaries with 0 leaks, and a final check refuses any payload with a known canary."
- **Source:** `backend/app/ai/evidence_pack.py:3-25`; `report.md:37`; M13 `:100-109`, `:144-149`; `backend/app/ai/gemini_client.py:128-134`; `backend/app/ai/prompting.py:33-42`.

**g. Why do you need Gemini at all if you have a scorer? Isn't it just copying the scorer?**
- **Say:** "Fair: we haven't measured the scorer alone. But it ranks services only; it can't name a fault type or a mechanism, and our top-1 metric needs both. The scorer-only baseline, B2, is first for polish week."
- **Detail:**
  - Scorer candidates carry a service, component scores, a score, an onset and flags; there's no category.
  - Category, mechanism and citations come from Gemini.
  - The scorer's first pick isn't recorded for answered runs: `rule_based_ranking` is filled only when a run degrades.
  - The scorer is deterministic and the bundles are committed, so the comparison can be recomputed offline with no Gemini call. That's B2.
- **If they push** ("show me a run where Gemini overruled the scorer and was right"): "I can't from the eval data: it wasn't recorded. It's an offline recompute, and that's the B2 baseline."
- **Source:** `backend/app/rca/types.py:240-252`; `eval/systems/rt.py:174-184`; `backend/app/ai/evidence_pack.py:4-8`; commit `04db820` ("deterministic candidate scoring engine").

**h. What happens when Gemini is down or rate-limited?**
- **Say:** "We forced 429s on a replay: 3 attempts, 2.16 and 4.16 seconds apart, then 'degraded' with the reason in the API. A breaker then refused our re-run at 69 seconds; nothing was sent."
- **Detail:**
  - Breaker: 3 failures open it for 120 s, then one probe; a failed probe reopens it (as designed).
  - With fallback on, one Flash-Lite call follows a 408, 429 or 5xx, but not a quota block (the forced-fault test turns the fallback off).
  - Evidence and the scorer's candidates are kept and returned by the API.
  - There's no automatic retry (see u).
- **If they push** ("your banner says there's a ranking and there isn't"): "You're right, that banner is wrong: it promises a ranking the screen doesn't show. It shows no false diagnosis: the status says 'degraded'. The API has the reason and candidates; it's a small UI fix."
- **Source:** R3 `:27-53`, `:30`, `:57-65`, `:103`; `backend/app/ai/llm_policy.py:83`, `:90`, `:120-124`; model decision `:78-80`; `.env.example:12`; `backend/app/ai/investigator.py:250-261`, `:571-582`.

**i. How do you keep secrets out of Gemini?**
- **Say:** "Redaction is always on before anything enters the pack, and a final check refuses any payload holding a known canary. We planted 4 canary secrets in 7 places each: all 16 that could reach a prompt were removed, 0 leaked."
- **Detail:**
  - B1 is redacted too. gitleaks: 0 findings in 62 commits.
  - Limits: the eval inputs held 0 canaries, so eval v1 itself proves nothing about redaction; the planted test is the evidence. Canary #4 (`password_pair`) is not seeded in ShopLite.
  - For `pg_url_password` and `password_pair`, the payload check catches them only because it knows the canary values; a real secret logged without context would not be caught.
  - Prompts were checked by rebuilding them offline.
- **If they push:** "That's a known gap: detecting secrets without context is a v2 item."
- **Source:** M13 `:107-118`, `:126-128`, `:131-151`, `:155`; `backend/app/ai/prompting.py:33-42`; `backend/app/ai/investigator.py:479-491`; `eval/systems/b1_rawlog.py:72`, `:131`.

**j. Could you have tuned on the test set? You built everything yourselves.**
- **Say:** "The prompt was tuned on one bundle outside the eval set. Ground truth was written by the fault injector and committed by a teammate before the run. I froze 16 files by hash; they still match."
- **Detail:**
  - The injector writes the ground truth at injection time; SK committed it on Dec 6 (`641c280`) and Dec 7 (controls, `d6ee046`).
  - Frozen at 19:23 IST Dec 8; the freeze doc was committed as `3f798fe` at 20:00:16 IST; the eval started 14:30:54Z (20:00:54 IST).
  - Ground truth is read only by `eval/score.py`, after all answers exist.
  - Tests fail if the investigator, rca or harness source mentions ground truth.
- **If they push** ("and the grader?"): "The citation grades are mine, one grader: a stated limit, and the sheet is committed for regrading."
- **Source:** `docs/ai/prompt-log.md:3`; `eval/runs.yaml:16-17`; `chaos/inject.py:1329-1356`; `git log -- eval/ground_truth` (`641c280`, `d6ee046`, author Sushruth = SK per `.github/CODEOWNERS:8-10`); freeze `:5`, `:12-28`, `:45`, `:67`; `backend/app/ai/tests/test_investigator.py:481`; `backend/app/rca/tests/test_source_scan.py:16`; `eval/tests/test_run_eval.py:494`; summary `:131`.

**k. How confident is the confidence score?**
- **Say:** "A fixed formula, not the model's guess: mostly verified-evidence share and agreement with our scorer. It isn't calibrated; read it as a ranking signal, not a probability. Calibration is polish week."
- **Detail:** c = 0.45 verified share + 0.25 scorer agreement + 0.15 coverage + 0.15 model label − 0.30 for a verified contradiction. Low below 0.45, high above 0.70.
- **If they push** ("your false positive was 'unsupported' yet medium: why?"): "The formula subtracts 0.30 only for a verified contradiction; 'unsupported' isn't one, so it stayed 0.56, medium. Capping unsupported at low changes the frozen verifier and confidence code, so it's polish week. The verifier did block its rollback."
- **Source:** `backend/app/ai/confidence.py:3`, `:12-13`, `:29-43`, `:94-96`; freeze `:12-28`; `backend/app/ai/verifier.py:887-889`; `report.md:129-131`.

**l. The catalog deploy 2 minutes before: how do you not blame it?**
- **Say:** "Designed: the scorer gives a recent change only 10% weight, decaying over 5 minutes, and Gemini must give every change a verdict. Measured: on our one harmless-change control, RootTrace did blame the catalog change. That's in the report."
- **Detail:** on `r-20261207-002`, RT ranked catalog / deployment_regression at medium (0.56) and marked the change `likely_causal`. The verifier marked that hypothesis `unsupported` and V6 blocked the proposed catalog rollback. Medium confidence still counts as a false positive.
- **If they push:** "The verifier stopped the action, not the wrong answer. One control run is too few; more controls are polish week."
- **Source:** `backend/app/rca/config.py:20`, `:70-71`; `report.md:58-60`, `:129-131`; `eval/answers/20261208-gemini-3.5-flash-lite-3f798fe/RT/r-20261207-002.r1.json`; `backend/app/ai/verifier.py:887-889`.

**m. Prompt injection in logs?**
- **Say:** "Worst case is a wrong hypothesis: the model has no tools and returns only our JSON schema. Any rollback must pass the verifier and a human approval. We haven't run an injection test yet."
- **Detail:**
  - Suspicious text is flagged in the pack.
  - V6 allows only `rollback_deployment` on the suspected service, never delete or scale to 0, and blocks on an unsupported hypothesis.
  - Only `backend/executor/` writes to Kubernetes, with an HMAC approval token bound to the action hash.
  - Designed and unit-tested, not attack-tested.
- **If they push** ("which rule detects injection?"): "None; that's a gap. A claim needs category-specific evidence (V2). If it's unsupported, V6 blocks the action, and even an allowed rollback needs a human and a signed executor token. An injection test is planned, not run."
- **Source:** `backend/app/ai/gemini_client.py:128-134`; `backend/app/ai/evidence_pack.py:13-15`, `:27-29`; `backend/app/ai/verifier.py:455-462`, `:641-662`, `:887-889`; `CLAUDE.md:35`.

**n. Cost per incident, and at scale?**
- **Say:** "We pay per incident, not per alert: the alert storm becomes one investigation. On Flash-Lite that measured $0.0053 mean at list price. We haven't done a scale study; that's polish week."
- **Detail:** the raw-log baseline cost $0.0192 mean. All 12 runs cost $0.0642 equivalent; the free tier billed 0. One Flash call in the stand-by check cost $0.0299 at list price (dev bundle, one call).
- **If they push** ("at 1,000 incidents a day?"): "NOT MEASURED; planned for polish week."
- **Source:** `CLAUDE.md:5`; `report.md:19`, `:40-41`; R3 `:73`.

**o. Can a judge reproduce this?**
- **Say:** "Yes. Clone the repo, run uv sync, then one score command. It re-scores our saved answers with no API key and the numbers come out identical."
- **Detail:**
  - On Fri Dec 11 TG cloned the repo fresh from origin into a new folder, with no `.env` and no Gemini key, and ran `uv sync --project backend`, then:
    `uv run --project backend python eval/score.py --answers eval/answers/20261208-gemini-3.5-flash-lite-3f798fe --ground-truth eval/ground_truth --out .local/rescore --m5-graded eval/reports/2026-12-10/m5_grading.csv`
  - Result: `results.json` was identical to `eval/reports/2026-12-10/results.json` apart from `generated_at`. `report.md` differed only in the "Report date" row and two prompt-link lines (their relative paths depend on the output folder).
  - There is no separate `report.py` command: `score.py` writes the report itself.
  - `--m5-graded` must be passed, otherwise the M5 human-graded row shows "not graded yet".
  - Limit: this **re-scores** the saved answers; it does not regenerate them. Regenerating needs Gemini calls (24 answers, free-tier quota). Say "re-scores", never "re-runs".
  - Ground truth in the repo was written by the injector and committed by SK (see answer j). The scorer reads it; the answers don't.
- **If they push** ("Could you reproduce the answers themselves?"): "Not bit-for-bit: model output varies and the free tier has 503s. What we freeze and publish is the prompts, the bundles, the answers and the scoring, so the scoring is exactly repeatable and the answers are inspectable. Re-running the model is possible with a key; k = 3 repetitions are planned for polish week."
- **Source:** report header `report.md:1-15` (evaluation ID `:7`, git `:9`); `eval/README.md:7` (score writes the report), `:13` (run from the repo root), `:88-97` (score commands; `--m5-graded` at `:97`); the fresh-clone re-score, Dec 11 (TG's run, not in a committed file).

**p. What did you (TG) personally build, and what would you stake your name on?**
- **Say:** "I built the AI and evaluation side: the Gemini client, redactor, RCA scorer, verifier, confidence, investigator, and the eval harness, scoring and report. I hardened the evidence pack SK built. I'd stake my name on the eval's honesty."
- **Detail (git, per file):**
  - Sole author: `redaction.py`, `rca/scoring.py`, `verifier.py`, `confidence.py`, `investigator.py`, `eval/run_eval.py`, `eval/score.py`, `eval/report.py`, `eval/systems/b1_rawlog.py`.
  - Shared: `gemini_client.py` (4 of 5 commits), `llm_policy.py` (1 of 2), and `evidence_pack.py` (built by SK in `de27d7d`, hardened in `72e9cb4`).
  - Hard problem: Google 503s on Dec 8 degraded 8 runs. I kept the freeze: a re-run rule decided before the eval, the same for RT and B1, with every replaced attempt kept as `.prev-N` and listed in the report.
- **If they push** ("which result?"): "In 42 citations Gemini invented 0 evidence IDs, and the eval behind every number was frozen before it ran, with every miss in the report."
- **Source:** `git log --format=%an -- <file>` (`de27d7d` author Sushruth = SK per `.github/CODEOWNERS:8-10`); commits `d156d83`, `8d1118b`, `04db820`, `72e9cb4`, `c865632`, `ef11f07`, `fb8d685`, `bd5e0b0`, `3f798fe`; `eval/answer.py:135-147`; `report.md:32`, `:110-147`; freeze `:5`.

**q. What's the weakest part? Isn't this 12 runs on a toy app?**
- **Say:** "It's small and synthetic, so we claim evidence, not a rate. But it's real Kubernetes, Prometheus, Loki and Jaeger with injected faults, sealed ground truth, and every miss reported. More runs and k = 3 are next."
- **Detail:**
  - Six ShopLite services plus Postgres on a kind cluster, with telemetry from Prometheus, Loki and Jaeger in every bundle. Faults are injected by `chaos/inject.py` (Chaos Mesh objects live in a namespace RootTrace can't read).
  - Stated threats: small n, synthetic app, our own ground truth, a non-deterministic model, k = 1, Flash-Lite only.
  - Mitigations: a dev/test split, a freeze before the run, ground truth isolated by tests, a same-model baseline, a human-graded citation sample.
- **If they push** ("your own ground truth"): "Written by the injector at injection time and committed by a teammate; our code is tested not to read it."
- **Source:** `CLAUDE.md:25`, `:27`, `:29`, `:84`; `chaos/inject.py:1329-1356`; `report.md:157-166`.

**r. "You have 12 core runs; why is M1 over 11?"**
- **Say:** "M1 counts runs that have a cause. One control, r-20261207-001, has no fault, so there's no right answer to rank. It's scored by M6 instead: RT said low confidence there, which counts as correct; B1 asserted a cause."
- **Detail:** the harmless-change control (`r-20261207-002`) does have a cause, so it counts in "all" but in neither dev nor test: 11 = 5 + 5 + 1.
- **Source:** `report.md:19`, `:54-59`; `docs/eval/metrics.md:26-32`; `eval/runs.yaml:14-15`.

**s. "27 of 39 RT calls failed?" and "Isn't re-running re-rolling?"**
- **Say:** "Those were Google's free-tier 503s on Dec 8, not our errors. Each run used its 3 attempts, then ended degraded instead of guessing. We re-ran those 9 under a frozen rule; on Dec 10, 9 of 9 calls succeeded."
- **Detail:**
  - 8 × 3 = 24 failed calls in the replaced attempts, plus 3 failed calls inside the 3 runs that did answer on Dec 8.
  - B1 also has a 3-attempt budget. It made 13 calls because it ran on Dec 10: 12 jobs + 1 retry after one 503.
- **If they push** ("so you re-rolled until it worked?"): "Re-rolling retries answers you don't like. Our rule, frozen before the eval, re-runs only jobs that got *no* answer because of an outage or quota; any answer, right or wrong, stays. Ground truth was read after every answer existed."
- **Source:** `report.md:42-43`, `:135-147`; summary `:10`, `:49`; freeze `:26-27`, `:41-45`, `:55`.

**t. "RT latency max 106.8 s but median 3.4 s?"**
- **Say:** "It's pipeline latency on a replay, not time-to-diagnosis, which we haven't measured. The nine Dec 10 runs took 2.8 to 3.8 seconds. The tail is three Dec 8 runs, when Google's responses were slow."
- **Detail:** from the committed answer files:
  - `r-20261206-008`: one 503 after 30.5 s, then a 73.4 s successful call.
  - `r-20261207-001`: two 503s (8.0 s, 1.8 s), then a 44.9 s call.
  - `r-20261206-009`: no 503, one 39.5 s call.

  So it was mostly slow model responses, not our backoff. Make no time-to-diagnosis claim.
- **Source:** `report.md:50`, `:81-108`, `:165`; `eval/answers/20261208-gemini-3.5-flash-lite-3f798fe/RT/`.

**u. "Do degraded investigations retry automatically?"**
- **Say:** "No. A person re-runs the investigation with one click (an API call). The circuit breaker stops us burning quota while Gemini is down. Automatic retry is designed but not built: polish week."
- **Detail:** `retry_degraded` raises `NotImplementedError` and nothing enqueues it. Re-run: `POST /api/incidents/{id}/investigations`. Breaker: 3 failures, then 120 s.
- **Source:** `backend/app/workers/handlers.py:128-134`, `:169`; `backend/app/api/investigations.py:42-43`; `backend/app/ai/llm_policy.py:90`.

**v. "RT flagged a cause on 1 of 2 controls; isn't that a false alarm?"**
- **Say:** "Two runs aren't a rate, but that miss is real: it blamed the deploy at medium, 0.56. The verifier marked it unsupported and blocked the rollback. On the no-fault control it stayed low while the baseline asserted a cause."
- **Detail:** it didn't stop the medium-confidence answer or the `likely_causal` verdict on the change. Nothing acts without a human. It's a prototype, not production.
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
- "Never secrets" or "secrets can't reach Gemini" (redaction is pattern-based: M13 `:144-149`).
- "An unsupported hypothesis can't be medium" (it can: `confidence.py:94-96`; the drill's false positive was unsupported at 0.56).
- "Network delay was read as pod failure" (it was a wrong-service miss: `report.md:115`, `:120`, `:129`).
- "A fresh clone reproduces the report" (unless it was done tonight: answer o).
- "Reproducible end to end" or "we re-ran the eval" (we re-score the saved answers; we don't claim identical model outputs: answer o).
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
