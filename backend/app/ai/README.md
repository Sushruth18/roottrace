# app/ai (TG)

Gemini client, redaction, evidence pack. Package `app.ai`; run everything from `backend/`.
See `backend/README.md` ("TG's AI code") for dependencies, settings and tests.

| Module | Does |
|---|---|
| `gemini_client.py` | The only module that imports the Google GenAI SDK. `GeminiClient.generate()`: attempt budget, circuit breaker, rpm bucket, daily cap, one `llm_calls` record per HTTP attempt |
| `llm_config.py`, `llm_policy.py`, `llm_calls.py` | Settings (env + repo-root `.env`), limits/prices, policy, call records |
| `redaction.py`, `canaries.py` | Secret redaction; planted fake secrets and `scan_for_canaries()` |
| `pack_inputs.py`, `evidence_pack.py` | Typed collector/scorer inputs and `build_pack()` |
| `prompts/investigate_v0.md` | System instruction v0 (blueprint rules; TG tunes it on Dec 5) |
| `scripts/` | Dev tools: `show_pack`, `build_fixture_from_live`, `investigate_live`, older live checks |

## Fixtures

| File | What |
|---|---|
| `s7_minimal_pack.json`, `s7_example_answer.json` | Hand-made pack and answer (TG). Corrected Dec 2 to match the live app: payment takes USD, EUR, GBP, INR and 1.5.0 fails on USD; payment has no database |
| `s7_pack_input.json` | Hand-made `PackInputs` shaped like S7 (`make rt-pack`) |
| `s7_live_inputs_2026-12-02.json`, `s7_live_pack_2026-12-02.json` | Built from the live stores for the Dec 2 run (below) |
| `s7_live_answer_<model>_2026-12-02.json` | Validated Gemini answers on the live pack (synthetic data; for mocks) |

The hand-made pack has top-level `alerts` and `dependencies`; the builder follows the blueprint
(Phase 5) and puts alerts inside `incident`, with edges under `topology`.

## Rebuild the live pack fixture

`scripts/build_fixture_from_live.py` is a **fixture builder**, not the product's collectors (SK)
or scorer (rca/, TG). It reads Prometheus, Loki, Jaeger and `kubectl get` in namespace `shop`
(all read-only), redacts every telemetry string, builds the pack and saves inputs and pack. It
reads nothing from `eval/` or `.local/`: pass the window yourself.

```bash
cd backend
uv run python -m app.ai.scripts.build_fixture_from_live \
    --start 2026-12-02T14:36:11Z --end 2026-12-02T14:46:45Z --tag 2026-12-02
```

Run it soon after the run: Jaeger keeps only the last 56,000 traces (about 65 minutes at
14 req/s; nothing after a restart) and Kubernetes keeps events about an hour. Missing stores are marked `missing` in coverage, never
filled in. Metric baselines, median/MAD z-scores, onsets and the candidate order are a fixture
approximation, and the pack's `notes` and candidates label say so.

## Smoke call

```bash
make ai-smoke                  # RT_MODEL_LIGHT, one attempt
make ai-smoke ROLE=investigate # RT_MODEL_INVESTIGATE, one attempt
```

Uses `GeminiClient.generate()` only. Before sending it scans the exact payload (system
instruction + pack) for canary secrets, leak words and run IDs, and aborts on any hit
(`no_clear_fault` and `fault_category`, the schema's own identifiers, are exempt). It prints
the validation result, the deterministic checks and the `llm_calls` records
(`.cache/llm_calls.jsonl`). `--save` writes the answer fixture.

## Results, Dec 2 (live pack, prompt v0)

Window 14:36:11-14:46:45 UTC. Pack: 21 evidence items (2 changes, 12 metrics, 6 log templates,
1 version split), about 2,600 tokens by the local estimate. Traces and k8s events were already
gone (see above).

| | gemini-3.5-flash-lite | gemini-3.8-flash |
|---|---|---|
| Result | valid `InvestigationResult`, 1 attempt | HTTP 503, 1 attempt, not retried |
| Tokens in / out / thinking | 5,097 / 757 / not reported | none |
| Latency | 3.7 s | 3.2 s to the 503 |
| Rank 1 | payment / deployment_regression (high) | - |
| Symptoms | gateway, order | - |
| Invented citations | 0 of 5 cited (E-C-001, E-C-002, E-L-003, E-M-001, E-V-001) | - |
| Changes | both covered: rollout to 1.5.0 `likely_causal`, rollback `coincidental` | - |
| Proposed action | rollback_deployment -> payment (risk low) | - |

gemini-3.8-flash has still not completed a structured call.
