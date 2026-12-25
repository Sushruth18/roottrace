# Evaluation

How we test whether Hypocenter (code name RootTrace) names the right cause, and what the
first evaluation found. Numbers are from [eval/eval-v1-summary.md](eval/eval-v1-summary.md),
report dated 2026-12-10. Metric definitions: [eval/metrics.md](eval/metrics.md). How to run
it: [eval/README.md](../eval/README.md).

## Method

1. **Inject and record.** The batch driver (`chaos/batch.py`, plans in `chaos/batches/`)
   injects one fault at a time into ShopLite with `chaos/inject.py`, under steady load, with
   a quiet baseline first. While the alerts fire, it records a frozen bundle of every
   telemetry query and answer (`eval/bundles/<run_id>.json.gz`). The injector writes what
   it did to `eval/ground_truth/<run_id>.json`, which is sealed.
2. **Answer.** `eval/run_eval.py` runs each system on each bundle with the same model and
   the same output schema (`InvestigationResult`). It does not read the ground truth.
   - **RT** is Hypocenter's full pipeline: collect, score, evidence pack, Gemini, verify.
   - **B1** is the baseline: one Gemini request on the bundle's ERROR and CRITICAL log lines
     and the alert list, with nothing verified ([eval/b1-baseline.md](eval/b1-baseline.md)).
3. **Score.** After every answer is stored, `eval/score.py`, the only code that reads the
   ground truth, compares them and writes the report, with every miss in it.

Both systems get up to 3 attempts per run from the same client. A run is repeated with
`--resume` only after a transient API error (429, 500, 503, 504, timeout, connection
error), by the same rule for both systems. Bundles never contain the words fault, chaos,
scenario, inject, canary or ground truth, or a run ID; a leak scan checks each one.

## Eval v1

- Model: `gemini-3.5-flash-lite` for both systems.
- 12 bundles: 5 dev, 5 held-out test, 2 controls (C1: no fault; C2: a harmless catalog
  release next to a real payment network delay).
- k = 1: each system answered each bundle once.
- Code and prompts frozen at `3f798fe` before the run (prompt `investigate_v1` for RT,
  `b1_rawlog_v1` for B1).

| Metric | RT | B1 |
|---|---|---|
| M1 right service and category first, test | 3 of 5 (60%) | 0 of 5 (0%) |
| M1, dev | 3 of 5 (60%) | 1 of 5 (20%) |
| M1, all 11 runs with a cause | 6 of 11 (55%) | 1 of 11 (9%) |
| M1b right service first, test / dev / all | 4 of 5 / 4 of 5 / 8 of 11 (73%) | 3 of 5 / 3 of 5 / 6 of 11 (55%) |
| M2 right answer in the top 3, all | 6 of 11 (55%) | 1 of 11 (9%) |
| M6 confident cause on a control (target 0) | 1 of 2 | 1 of 2 |
| M6 no-fault control answered correctly | 1 of 1 | 0 of 1 |
| M6 harmless change left alone | 0 of 1 | 0 of 1 |
| M5 cited IDs not in its input | 0 of 42 | 0 of 24 |
| M5 human-graded citations: supports / partly / does not support | 16 / 4 / 0 of 20 | not graded |
| M10 median input tokens | 11,574 | 68,890 |
| M11 median cost per investigation, list price | $0.0052 | $0.0221 |
| M12 calls sent / failed | 39 / 27 | 13 / 1 |

All 27 failed RT calls were Google 503s on Dec 8. On Dec 10, RT made 9 of 9 successful calls.
9 RT attempts from Dec 8 were replaced under the `--resume` rule, and every replaced attempt
is listed in the report.

### Every RT miss

| Run | Split | Answered | Truth |
|---|---|---|---|
| r-20261205-003 | dev | order / cpu_saturation (medium) | payment / network_latency |
| r-20261206-005 | test | order / unknown (high) | payment / network_latency |
| r-20261206-008 | dev | order / pod_failure (medium) | order / memory_exhaustion |
| r-20261206-009 | test | order / pod_failure (high) | order / memory_exhaustion |
| r-20261207-002 | control | catalog / deployment_regression (medium) | payment / network_latency, harmless change on catalog |

On r-20261207-002, RT also marked the harmless catalog change as likely causal and
suggested an action on catalog. B1's misses (13 rows) are in the summary.

Weak spots, not tuned after the freeze: the payment network delay (both runs, both
systems) and memory exhaustion read as pod_failure (both runs, both systems).

## Robustness and safety checks (2026-12-10)

From [eval/m13-canaries-2026-12-10.md](eval/m13-canaries-2026-12-10.md) and
[eval/r3-2026-12-10.md](eval/r3-2026-12-10.md), on dev bundle `r-20261204-001`, which is in
no result.

| Check | Result |
|---|---|
| Planted canary secrets removed before Gemini | 16 of 16 removed, 0 leaked |
| Forced HTTP 429: at most 3 attempts | 3 attempts, backoff 2.16 s then 4.16 s, investigation `degraded` with the reason |
| Circuit breaker opens after failures | yes: the next run sent 0 calls |
| No crash | API and worker stayed up |
| `/api/health` shows the breaker state | **failed**: always "closed", because the breaker lives in the worker |
| UI banner shows the degraded reason | **failed** on that day |
| Nothing AI-written shown green | **failed** on that day: verified citation chips were green |

The three failures are the result of that day. All three have changed since. Checked in the
code and its tests on 2026-12-24; the live test itself was not repeated:

- **Banner:** it shows the backend's reason (`DiagnosisTab.tsx`, `DiagnosisTab.test.mjs`).
  Without a reason it falls back to "Gemini unavailable — ranking below is rule-based only.",
  but the UI does not show that ranking.
- **Citation chips:** a verified chip is green only in its border and check icon, and the ID
  is in the normal text colour, as `frontend/DESIGN.md` allows (`CitationChip.tsx`,
  `CitationChip.test.mjs`).
- **`/api/health`:** the worker reports its breaker state every 15 s and the API returns it:
  closed, open or half_open, or "unknown" without a recent report (`backend/app/api/health.py`,
  `backend/tests/test_api.py`). Forced failures (`RT_GEMINI_FAULT`) use a separate breaker
  (`_FAULT_BREAKER` in `backend/app/ai/investigator.py`), so repeating this test would still
  show "closed".

## Live run

On 2026-12-13 (INC-0017), with the `gemini-3.6-flash` model, a bad payment release raised 4
alerts. Hypocenter ranked payment / deployment_regression first at high confidence (0.985)
with 4 of 4 citations verified, and a person confirmed it. The fault was run twice that
day; after the second round a person approved the rollback, and recovery was verified.
This is one run, not part of the scored evaluation. Source: `frontend/src/landing/inc0017.ts`.

## Limits

- **One attempt per test.** k = 1. The model is not deterministic, and a rerun could score
  differently. With 5 test runs, one run moves the test score by 20 points. No significance
  is claimed.
- **Small and synthetic.** 12 bundles from our own shop, with faults and ground truth we
  wrote ourselves.
- **Not the demo model.** Eval v1 ran on Flash-Lite. `docs/eval/` has no scored run on
  `gemini-3.6-flash` (TODO: update if a later run is scored).
- **Only one fault has a working fix.** The evaluation scores the diagnosis. Of the faults
  tested, only the bad release (S7) can be fixed from Hypocenter, by rollback.
- **B1 sees little in some bundles:** 4 of 12 bundles give it 2 error lines or fewer.
- **Latency on a bundle is pipeline time,** not time saved for a person.
- **Human grades:** M5 grades were drafted by a model; TG made the final grade on every row.
- **Redaction:** the eval inputs held no canaries, so eval v1 says nothing about redaction.
  The planted-canary test is the evidence for that.
