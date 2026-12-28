# app/ai (TG)

Gemini client, redaction, evidence pack. Package `app.ai`; run everything from `backend/`.
See `backend/README.md` ("TG's AI code") for dependencies, settings and tests.

| Module | Does |
|---|---|
| `gemini_client.py` | The only module that imports the Google GenAI SDK. `GeminiClient.generate()`: attempt budget, circuit breaker, rpm bucket, daily cap, one `llm_calls` record per HTTP attempt |
| `llm_config.py`, `llm_policy.py`, `llm_calls.py` | Settings (env + repo-root `.env`), limits/prices, policy, call records |
| `redaction.py`, `canaries.py` | Secret redaction; planted fake secrets and `scan_for_canaries()` |
| `pack_inputs.py`, `evidence_pack.py` | Typed collector/scorer inputs and `build_pack()` |
| `prompting.py` | `PROMPT_VERSION`, `load_prompt()`, `CONTENTS_PREFIX`, `payload_problems()` (canaries, leak words, run IDs) |
| `verifier.py` | Rules V1-V6 on a Gemini answer: `verify(result, pack, rca_output, scoring_start=...)`. Pure |
| `confidence.py` | Final confidence with frozen weights: `compute()`. Pure |
| `investigator.py` | `investigate()`: collect -> score -> pack -> Gemini -> verify, called by MS's runner |
| `rca_adapter.py`, `pack_collect.py` | `RawTelemetry` -> scorer inputs (and the baseline rule), pack inputs, coverage, data gaps |
| `devrun.py`, `bundle_alerts.py` | One dev investigation of a practice recording, with the evaluation's alert list. `DEV_RUNS` holds the 13 practice runs; any other recording is refused before it is opened |
| `llm_db_sink.py` | `llm_calls` rows, combined with the JSONL log |
| `prompts/` | System instructions v0 to v3; `PROMPT_VERSION` says which is sent ([log](../../../docs/ai/prompt-log.md)) |
| `scripts/` | Dev tools: `show_pack`, `build_fixture_from_live`, `investigate_live`, older live checks |

## Evidence pack rules (`build_pack`)

`build_pack` never fails on size. Tokens are estimated as characters / 2.3
(`CHARS_PER_TOKEN`; Dec 3: real input tokens were 1.71-1.73 times the old chars/4 estimate).

| When | What goes, in order |
|---|---|
| above ~12,000 (samples only) | log examples 2 -> 1; slow traces; log examples 1 -> 0; error traces beyond 2 per error-origin service (the deepest error span; the root's service if none) |
| still above 24,000 | whole metric, log, trace, k8s event items: lowest score, then oldest. Kept: the strongest of each type per service, and k8s events about a rollout, OOMKilled, CrashLoopBackOff or a config change |
| still above 24,000 | returned with `over_budget=True` and `data_gaps: ["evidence trimmed; pack still over the 24K budget"]` |

Never trimmed: alerts, changes, coverage, candidates, version splits, notes, the time lost
between services, pod statuses. `trimmed`
counts dropped items per type, plus `log_examples` for cut lines. The investigator must
add `data_gaps` to its own.

- Changes older than 30 min before the first alert are left out and counted in a note,
  "N older changes omitted" ("1 older change omitted").
- Span errors follow telemetry `Span.is_error`: `SpanStep.is_error` true (own status ERROR)
  or HTTP status >= 500. 4xx spans are not errors for that reason; they are counted in
  the trace item's `client_errors`. A collector that leaves `is_error` unset loses
  ERROR spans whose HTTP code is below 500.
- Redaction covers evidence, incident, notes, candidate label and note, and queries.
  `suspicious_items` holds flagged evidence IDs; `suspicious_sections` names other
  flagged pack sections. `suspicious_sections` and `data_gaps` appear only when non-empty.
- Ties are broken by item content, so input order never changes the bytes. `notes` keep
  the order given.

### Time lost between services, and pod status

Added Dec 25: five practice runs were missed because the deciding evidence was recorded but
not in the pack. The new items keep the shape of the metric and k8s_event items, so the
database, the API contract and the page did not change.

| Item | Holds | Source |
|---|---|---|
| metric "`<caller>` calls `<service>`: median time lost between caller and service per call ...", one per called service. The summary gives the medians before and during, and the service's own work | `callers`; `baseline` and `window` with `mean`, `median`, `samples`; `window.max` | means and counts from `rca.edge_gaps`; the rest from the same traces. Own work is the median self time, as `self_ms` in a trace: without database calls |
| `lost_from_caller_ms` on a span of a trace item | the same measure for that one call | the trace |
| k8s_event "`<reason>` on Pod/... (pod status)", one per rca signature read from a pod status | `source: pod_status`, `reason`, `exit_code`, `restart_count`, `last_at`, `last_message` | `rca.platform_signatures`, which ignores a termination from before the scoring start |

- Healthy connections are included: they show which one is not the problem. Fewer than 5
  samples before or during (`MIN_GAP_SAMPLES`): no item.
- The median stands next to the mean because one stuck call of 2 s moves the mean of 50.
- A negative value means that the caller stopped waiting before the service was done.
- The summary states numbers and no conclusion. Prompt rule 17 names these items by the words
  "time lost between caller and service", so keep them in it.
- The candidates note says that T does not include this time: in a slow-network incident T
  points at the caller. The score itself is unchanged.
- The gap items have rank score 0 and their own list, so they never take one of a service's
  three metric places.
- A pod status item has **no `at`**. V3 reads `at` as when the cause began, and Kubernetes
  keeps only the latest termination: with several restarts the right answer would fail V3.
- Its text never says "restart", which V2 looks for in `pod_failure`.

## Investigator (decisions)

`investigate(*, investigation_id, incident_id, source, report_step, sessions,
settings) -> None`. Never add a `session` parameter: the runner would hold one
transaction open around the whole run. Steps: collecting, scoring (also builds the
pack), gemini, verifying, then done or degraded. Anything unrecoverable raises and the
runner records `failed`. Every write is its own short session.

- **`RT_ENV=test` never reaches Gemini:** with the real client the investigator raises
  before doing anything. Tests install a fake client.
- **Window:** live, 45 min before the first alert to now (30 min baseline plus the
  15 min incident lookback); replay, the bundle's window.
- **Baseline:** when metric data reaches 30 min before the incident window (first
  alert - 15 min), scoring starts there and the real 30 min are used. Shorter data
  (older bundles) is a deviation from the blueprint: scoring starts at min(first alert
  - 5 min, earliest change in the window - 1 min), the earlier points are the baseline
  and the data gap says "short baseline: N min (target 30)". Fewer than 5 earlier
  traces: no baseline traces.
- **Degraded:** `gemini <code> after N attempts`, `gemini timeout after N attempts`,
  `circuit open` (nothing sent), `quota`, `invalid output`, `gemini rejected the
  request (<code>)`. Evidence and candidates are kept; no hypotheses.
- **Fallback:** off unless `RT_GEMINI_FALLBACK=true`. One call on `RT_MODEL_LIGHT`
  after the primary's attempts fail, through its own circuit breaker (the shared one is
  open by then), and only if the step stays under 240 s. Not on circuit open at the
  start, quota or invalid output.
- **Prompt check:** a canary or run ID in the exact payload fails the investigation
  before anything is sent or stored; a leak word only logs a warning.
- **Replay changes** are inserted into `change_events` with the bundle's IDs and
  `namespace="replay"`, so the watcher and live reads ignore them.
- **`investigations.result`** is not the answer "as received": it is the cleaned
  answer (`VerifiedResult.result`) plus `prompt_version` and a `verifier` section
  (per rank: rules, contradictions, `confidence_breakdown`, blocked-action reason;
  `hallucinated_dropped` = unique invented IDs anywhere, `dropped_unique` = those from
  citation fields). Degraded: `{"degraded_reason": ...}`. No raw response and no
  invented ID is stored; the JSONL log holds counts and timings only.
- Columns named `hallucinated_dropped`, `degraded_reason` (investigations) and
  `confidence_breakdown` (hypotheses) are written as soon as the models have them.

### Gemini health

`gemini_client.circuit_state(now=None)` -> `{"state": "closed" | "open" |
"half_open", "open_until": ...}`. The breaker is per process: calls run in the worker,
so the same function in the API process always says closed.

## Forced Gemini failures (R3 and the demo)

`faults.py` replaces the transport, so retries, backoff, the repair attempt and the breaker
run for real, and nothing is sent. Modes: `429`, `503`, `invalid_json`, `timeout`.

**In the running app: replay only.** Set both in the worker's environment, not in `.env`:

```bash
RT_TELEMETRY_SOURCE=bundle:<run_id> RT_GEMINI_FAULT=429 make rt-worker
```

Then start an investigation. It ends degraded, "gemini 429 after 3 attempts (injected fault
for robustness test)", with the evidence and the rule-based ranking kept.

**To switch it off:** stop the worker and start it again without `RT_GEMINI_FAULT`
(`unset RT_GEMINI_FAULT` if it was exported).

- With live telemetry the variable is ignored, with a warning in the worker log.
- The breaker counts failed attempts, so the first forced investigation opens it: others in
  the next 2 minutes degrade with "circuit open (...)". This breaker is only for forced
  failures; real calls have their own.
- The fallback model is not used (it would be a further attempt).
- The calls appear in the incident's call log with 0 tokens and 0 cost, which is how they are
  told apart (`llm_calls` has no `injected` column) and left out of the daily cap. They are
  never written to the JSONL ledger.

## Verifier and confidence (decisions)

`verify(result, pack, rca_output, *, scoring_start, catalog=None, policy=None)` returns
a `VerifiedResult`. `scoring_start` is the window start `rca_output` was computed with
(`Baseline.scoring_start`); it is required. No I/O, no database, no clock. "Verified" means the evidence exists
and is consistent with the claim, not that the claim is true. It never sets a human or
remediation state, and executes nothing.

### Rules

| Rule | Check | On failure |
|---|---|---|
| V1 | Every ID is in the pack (exact match) | Dropped, counted once in `hallucinated_dropped`, removed from free text as `[removed ID]` |
| V2 | The claim type fits the category (table below) | Unsupported |
| V3 | Cause onset <= symptom onset + 60 s (which symptom onset: see Choices). A restart, back-off or OOMKilled event gives no cause onset: Kubernetes reports it after the failure | Contradiction, Unsupported |
| V4 | The service has an anomaly of its own: A > 0.3 (z > 3), O > 0, self-time rose or K; for `network_latency` also the client-server gap, by the same test as V2. "Self-time rose" is on means, as in rca's T | Contradiction, Unsupported |
| V5 | `deployment_regression` with both versions: new error share >= 2x old (or old <= 0.5% and new above it) | Contradiction, Unsupported. On success the V item is added as support |
| V6 | Rank-1 action: in the catalog, targets the suspected service, passes policy | Action blocked; status unchanged. An unsupported answer and `no_clear_fault` carry no action at all |

A hypothesis is `unsupported` when no supporting citation survives V1, or V2, V3, V4
or V5 fails, and always when its category is `unknown`, which names no cause to verify;
otherwise `evidence_verified`. An `unsupported` answer is at most `low` (score 0.449; the
breakdown still shows the uncapped parts) and carries no action. A rule that cannot be judged returns
`None` (not applicable). Contradictions the model lists count when the item belongs to
the suspected service or a symptom service; they lower the score but do not change the
status.

### V2 table

V2 rules for categories the blueprint doesn't name are ours. An item belongs to a
service when its `service` is that service; a trace also does when any span is. Only
supporting citations that passed V1 count.

| Category | Passes when | Whose rule |
|---|---|---|
| `deployment_regression` | C rollout with a changed image, or a K `ScalingReplicaSet`/rollout event, of the service | blueprint |
| `memory_exhaustion` | K OOMKilled event or pod status, or a memory M item with z > 3 (the pack has no limits, so saturation means abnormal growth) | blueprint |
| `config_error` | C ConfigMap change, or a C rollout that lists a changed env variable, or an L template with a `CONFIG_LOG_KEYWORDS` word | blueprint; env rollout added for env-only changes |
| `network_latency` | rca, by medians: the client-server gap into the service rose by max(5 ms, 20%), with at least 5 calls before and during, and no operation's own time rose by that much. A T item alone has no baseline | blueprint; medians and 5 calls ours (Dec 25) |
| `pod_failure` | K CrashLoopBackOff, BackOff or restart event | blueprint |
| `cpu_saturation` | CPU M item with z > 3 | ours |
| `dependency_unavailable` | K failure event, scale to 0, or a direct caller's L item naming the service as refused, unavailable or unknown host (the one exception to "belongs") | ours |
| `database_connectivity` | L connection error of a service that calls postgres (`telemetry/topology.yaml`); for `postgres` also a direct caller's database connection error, or a K failure event. A service without a database never passes | ours |
| `database_slow_query` | L slow-query or statement-timeout item, or a T item whose largest self-time is a database span of the service | ours |
| `no_clear_fault` | not applicable (V3, V4, V5 neither); carries no action | ours |
| `unknown` | not applicable (V3 and V4 still run); always `unsupported` | ours |

`CONFIG_LOG_KEYWORDS`: timeout(s), timed out, config, configuration, env, environment
variable, setting(s), invalid value, missing value. Whole words; `_` and digits are
boundaries.

### Choices

- Cause onset (V3): the earliest of the cited items of the service. Changes use their
  time. Events, metric `onset` and the `first_seen` of a new log template count only
  from the scoring start, floored to the minute as rca does; earlier is baseline (a
  repeated event also keeps its first timestamp). Traces and version splits have none.
- Symptom onset (V3, V5): the earliest `rca.onsets[].onset_ts` of the other symptom
  services, else the first alert. Pack items never set it. rca's value is not clamped:
  it can be up to 120 s before the scoring start, where rca refines a metric onset to
  the error burst behind it. It has no evidence ID, so a V3 contradiction cites the
  cause item only; its reason gives both times.
- V3 only, for a `deployment_regression` that passes V5: the symptom onset is the
  earliest onset of the signal kind that alerted, among the same symptom services.
  `HighErrorRate`: rca's `error_onset_ts`. `LatencyP95High`: the `latency_p95` metric
  onset. Both alerts: the earlier. Platform alerts (`ProbeFailing`, `OOMKilled`,
  `CrashLoopBackOff`) are ignored. With any other alert, only platform alerts, or no
  onset for an alerted kind, the onset above is used. V5 itself always uses the onset
  above, so after an early anomaly it needs rca's version split to name the new one.
- V5 versions come from the pack's version split, else rca's. "New" is the last rollout
  before the symptoms (so a later rollback is not new), else rca's. Under 5 requests on
  a side: not applicable.
- No catalog module exists yet: `DEFAULT_CATALOG` has the blueprint's four actions,
  only `rollback_deployment` supported. delete and scale to 0 are refused whatever the
  catalog says. An unsupported or `no_clear_fault` rank-1 hypothesis carries no action. `policy` is
  the hook for MS: `(ActionRequest) -> reason | None`, it can only block.
- Every change in the pack gets one verdict. The enum has no "not assessed", so a
  missing one is `insufficient_evidence` and listed in `not_assessed`.
- The model's ranking is kept (ranks renumbered 1..n); confidence never reorders.

### Confidence

`c = 0.45 s + 0.25 a + 0.15 k + 0.15 g - 0.30 [verified contradiction]`, frozen before
the evaluation; clamped to [0, 1], rounded half-up to 3 decimals. Low below 0.45,
medium 0.45-0.70, high above 0.70.

- `s` (`verified_share`): supporting IDs that pass V1 / unique supporting IDs cited; 0
  when V2 fails (V2 judges the hypothesis, not single citations). Verifier-added
  support is not counted.
- `a` (`scorer_agreement`): 1 top candidate, 0.5 top 3, else 0.
- `k` (`coverage`): mean over metrics, logs, traces, events; available 1, partial 0.5,
  missing 0.
- `g` (`model_label` stores the word): low 0.2, medium 0.6, high 0.9.
- `contradiction_penalty`: 0 or 0.3, once.

### For the investigator and MS

- Store `VerifiedResult.result` (cleaned) rather than the raw answer in anything shown.
- `hypotheses`: `status`, `confidence.score` -> `final_score`, `confidence.level` ->
  `final_level`, `confidence.as_dict()["breakdown"]` -> `confidence_breakdown`,
  `llm_confidence`, `missing_evidence`.
- `citations` -> `hypothesis_evidence` (unique per ID and relation). `dropped_ids` and
  `hallucinated_ids` are never stored there or shown. A V4 contradiction can have no
  evidence ID, so it has no row.
- `action` -> `actions` with `status` `proposed` or `blocked`; its `reason` has no
  column of its own. An action ID outside the four cannot be stored (CHECK
  constraint); the Gemini schema already prevents one.

## Decision log

- V3 by alert kind, only for a release that passes V5, Dec 28; seen on INC-0041, where
  a p95 step 10 min before a release outdated its errors. Accepted: a release that
  passes V5 is no longer rejected for an earlier anomaly of another kind. Threshold and
  weights unchanged. The published evaluation was judged by the earlier rule.
- V3/V5 onsets from rca.onsets, Dec 7; bug seen on dev run r-20261205-004 (INC-0007);
  thresholds and weights unchanged.

### Known limits of the network check

On means, until Dec 25, the check passed 11 wrong services on the 13 practice runs and
rejected the right one in two of the three network runs, because a few stuck calls move a
mean. On medians it passes payment in all three, and one wrong service:

- **auth in the no-fault control `r-20261207-001` passes.** Its median rose from 7.1 to
  12.9 ms over 52 calls, just above the 5 ms floor. It passed on means too. It matters only
  if the model blames auth's network there. Accepted: the floor is not tuned on practice runs.
- **A real network fault with fewer than 5 recorded calls, before or during, is marked
  `unsupported`.** One or two stuck calls would otherwise set the median: catalog passed that
  way in four practice runs.

## Deferred

| Item | Today | Needs |
|---|---|---|
| Rollback verdict reason | A rollback made after the symptoms started can be labelled `coincidental` while its reason says it mitigated the incident (seen Dec 5). The verifier passes the model's verdict through | A verdict value or rule for mitigations: contract, database check and UI change (TG + MS) |
| Paraphrased data gaps | Only exact duplicates are removed; the model restates the pack's notes in its own words, so one limitation can appear twice | Matching gaps by subject, or not asking the model to repeat the notes (a prompt change) |
| Breaker state in health | The breaker lives in the worker process, so `/api/health` always reports it closed | The worker publishes `circuit_state()` where the API can read it (TG + MS) |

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
