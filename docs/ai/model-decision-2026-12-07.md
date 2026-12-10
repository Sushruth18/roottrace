# Gemini model decision, 2026-12-07

Owner: TG. This replaces the model table and the Flash-Lite figure of 500 requests per day
in `docs/model-check-2026-11-29.md`.

## Decision

| Use | Config key | Model |
|---|---|---|
| Live and demo investigations; the confirmatory Flash run | `RT_MODEL_INVESTIGATE` | `gemini-3.6-flash` |
| Development, **eval v1**, fallback | `RT_MODEL_LIGHT` | `gemini-3.5-flash-lite` |

`RT_GEMINI_FALLBACK=true`. `gemini-3.8-flash` keeps its limits table but is not used.

## What failed on Dec 5

- **Demo PC, live run** (`docs/integration/2026-12-05-s7-live.md`, client timeout 90 s):
  `gemini-3.8-flash` and 3.7 were reported hanging or returning 503/504. One investigation
  ended degraded, "gemini 504 after 3 attempts" (one 503, two 504). No 3.7 call is in the
  call log. `gemini-3.6-flash` answered all 3 calls made to it; the two on the incident took
  8.9 s and 9.8 s with 13.6k and 15.3k input tokens.
- **Dev machine** (`docs/ai/prompt-log.md`, client timeout 30 s): `gemini-3.8-flash` returned
  504 after 28.3 s on the 14k-token dev pack. A server deadline set by the timeout is the
  likely cause; not confirmed. Its two answers that day were to requests of about 1.1k tokens.

This is a handful of calls. It supports "3.6 answered when 3.8 did not", not a comparison of
answer quality. `gemini-3.6-flash` has not been run on the dev bundle.

## Limits

Source: AI Studio Rate Limit page, **free tier**, TG's project, read **2026-12-07 23:09 IST**.

| Model | Published RPM / RPD / input TPM | Enforced: rpm / rpd / demo reserve |
|---|---|---|
| `gemini-3.6-flash` | 5 / 20 / 250,000 | 4 / 20 / 5 |
| `gemini-3.5-flash-lite` | 15 / 50 / 250,000 | 14 / 50 / 0 |
| `gemini-3.8-flash` (not used) | 5 / 20 / 250,000 | 4 / 20 / 5 |

- **Limits are per Google project, so the demo PC's key may differ. SK must check his.**
- The client counts attempts from the call log of the machine it runs on. It does not see
  calls made from another machine with the same project.
- Every HTTP attempt counts, including failures and retries. The quota day resets at midnight
  Pacific (1:30 pm IST).
- Input tokens per minute are not enforced by the client. Large requests (the raw-log
  baseline) must be paced by the caller.

## Budget

- **Eval v1 on Flash-Lite: 24 calls** (12 bundles, RootTrace and the raw-log baseline, once
  each) out of 50 per day. There is little room for re-runs: 26 calls are left, so one full
  re-run leaves 2. Retries, dev runs, `make ai-smoke` and fallback calls come out of the same 50.
- **`gemini-3.6-flash`: 15 normal calls per day** after the 5-call demo reserve, so the
  confirmatory Flash run spreads over **Dec 8–10**.
- **The demo reserve cannot be used yet.** Nothing in the app passes
  `use_demo_reserve=True`. After 15 attempts in a day, a live investigation ends degraded
  ("quota"), and the fallback does not run for a quota block. Decide before the demo.

## Prices

USD per 1M tokens; thinking tokens are billed as output. Source: Google pricing page,
2026-12-07.

| Model | Input | Output |
|---|---|---|
| `gemini-3.6-flash` | 1.50 | 7.50 |
| `gemini-3.5-flash-lite` | 0.30 | 2.50 |
| `gemini-3.8-flash` | blank (`est_cost_usd` is null) | blank |

Google applies an introductory **$0.75 / $3.75** to `gemini-3.6-flash` through Dec 31, 2026.
We report the standard list price, as the list-price equivalent. Our calls run on the free
tier.

For scale: the Dec 5 live call (13,619 in, 1,201 out) is about $0.029 on `gemini-3.6-flash`;
a Flash-Lite dev run (14,235 in, 940 out) is about $0.0066. Neither reported thinking tokens.

## Fallback and timeout

With the fallback on, one call goes to the light model after the investigate model times out,
fails in transport, or answers 408, 429, 500, 503 or 504. It does not run for a quota block,
invalid output, a rejected request, or a circuit already open at the start.

It also needs time: it is skipped unless the time already spent, plus 30 s, plus
`RT_GEMINI_TIMEOUT_MS`, fits in 240 s.

| Timeout | The investigate model must have failed within |
|---|---|
| 30 s (default) | 180 s |
| 90 s (used on Dec 5) | **120 s: two timed-out attempts already skip the fallback** |

## To do on the demo PC (SK)

- Read the AI Studio limits for that key and compare them with the table above.
- Drop the uncommitted `gemini-3.6-flash` edit in `backend/app/ai/limits.toml` before pulling.
- In `.env`: `RT_MODEL_INVESTIGATE=gemini-3.6-flash`, `RT_GEMINI_FALLBACK=true`, and check
  `RT_GEMINI_TIMEOUT_MS` against the table above.

## Re-checked Dec 10

Source: AI Studio Rate Limit page (free tier) and Google's pricing page, read by TG on Thu 2026-12-10.

| Model | Listed | Published RPM / RPD / input TPM, Dec 7 | Dec 10 | Price in / out per 1M, Dec 7 | Dec 10 |
|---|---|---|---|---|---|
| `gemini-3.6-flash` | yes | 5 / 20 / 250,000 | 5 / 20 / 250,000 (no change) | 1.50 / 7.50 (intro 0.75 / 3.75 until Dec 31) | 1.50 / 7.50 (intro 0.75 / 3.75 until Dec 31) (no change) |
| `gemini-3.5-flash-lite` | yes | 15 / 50 / 250,000 | 15 / 50 / 250,000 (no change) | 0.30 / 2.50 | 0.30 / 2.50 (no change) |
| `gemini-3.8-flash` (not used) | not re-checked | 5 / 20 / 250,000 | not re-checked | blank | not re-checked |

- No change: no published limit went down, so `backend/app/ai/limits.toml` is unchanged (rpm one under the published limit, demo reserves kept).
- `backend/app/ai/prices.toml` is unchanged. Eval v1 cost is reported at the Dec 7 list prices, which are also the Dec 10 prices.
- `.env` on TG's machine: `RT_MODEL_INVESTIGATE=gemini-3.6-flash` (fixed on Dec 10 from `gemini-3.8-flash`; the R3 investigations recorded 3.8 from the old value, see `docs/eval/r3-2026-12-10.md`), `RT_MODEL_LIGHT=gemini-3.5-flash-lite`.
