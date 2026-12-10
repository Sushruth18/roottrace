# Gemini model check (2026-11-29)

Owner: TG. Limits last read **2026-12-01**.

## Models in use

From `.env.example`. Code reads these from config and never hard-codes them.

| Config key | Model ID | Use |
|---|---|---|
| `RT_MODEL_INVESTIGATE` | `gemini-3.8-flash` | Investigations (demo, eval) |
| `RT_MODEL_LIGHT` | `gemini-3.5-flash-lite` | Development, light calls |

## Rate limits

Source: AI Studio Rate Limit page, read 2026-12-01. **Free tier.** The account's
"PRO" badge is the Gemini app subscription and does not raise API limits.

| Model | RPM | RPD | Input TPM |
|---|---|---|---|
| `gemini-3.8-flash` | 5 | 20 | about 250K |
| `gemini-3.5-flash-lite` | 15 | 500 | about 250K |

- The daily quota resets at midnight Pacific (1:30 pm IST).
- **Every HTTP attempt counts, including failed ones.** AI Studio Usage shows one
  `gemini-3.8-flash` request on 2026-11-30 with input tokens and 0 output tokens.
  That is the failed 503 attempt, so it appears to count against RPD. Budget
  every attempt, including retries.

## Budget

- `gemini-3.8-flash`: 20/day, minus 5 kept back for the demo, leaves **15/day for testing**.
- Develop on `gemini-3.5-flash-lite` (500/day).

## Structured-output check

Script: `backend/app/ai/scripts/check_structured_output.py`. It makes at most 2 calls:
first the raw schema, then the flattened schema once if the raw one is rejected.

| Model | Result | Evidence |
|---|---|---|
| `gemini-3.5-flash-lite` | **Passed**: raw schema accepted, reply validated | PR #2 body (merged 2026-11-30) |
| `gemini-3.8-flash` | **Untested**: HTTP 503 (high demand) on the first call | PR #2 body |

PR #2 records this result:

> Verified: raw schema accepted by gemini-3.5-flash-lite (in 2559 / out 900, 4.0s,
> rank-1 payment/deployment_regression, citations valid).
> Stubbed / pending: Flash untested (503 high-demand on first call)

No other log of the script's output exists; the PR #2 body is the only record.

## Next check

- [ ] Retry `gemini-3.8-flash` once with the structured-output script in the next
      session and record the result here. It costs 1–2 of the 15 daily test requests.

## Re-check schedule

Model IDs, limits and the schema check must be re-checked before each of these:

- [ ] Confirmatory eval (Dec 8–10)
- [ ] Round 2 (Dec 12)
- [ ] Finale (Dec 28–29)

Superseded by docs/ai/model-decision-2026-12-07.md (re-checked Dec 10).
