# Architecture

Hypocenter (code name RootTrace) turns a Kubernetes alert storm into one incident with a
ranked, cited cause and a suggested fix that waits for a person. Hackathon prototype:
everything runs on one machine.

## Processes

| Process | Start | Code | Does |
|---|---|---|---|
| API | `make rt-api` (127.0.0.1:8000) | `backend/app/main.py`, `backend/app/api/` | REST and server-sent events for the UI. Never writes to Kubernetes |
| Worker | `make rt-worker` | `backend/app/workers/` | Job loop on Postgres (`SKIP LOCKED`): alert polling every 10 s, health checks, investigations, and the action jobs (dry run, execute, reconcile, verify) |
| Change watcher | `make rt-watcher` | `backend/app/ingest/change_watcher.py` | Watches namespace `shop`; records rollouts, restarts, scales and ConfigMap edits in `change_events`, and Kubernetes problems (OOMKilled, CrashLoopBackOff, ...) as alerts |
| Executor | inside the worker | `backend/executor/` | The only code that writes to Kubernetes: a rollback or a ConfigMap revert, with a valid approval |
| UI | `cd frontend && npm run dev` (:5173) | `frontend/` | React app; proxies `/api` to the API |
| Database | `make rt-db` (container `roottrace-pg`, 127.0.0.1:5434) | `backend/app/db/`, Alembic migrations | All state, the job queue and the audit log |

Around them, on the kind cluster `roottrace`:

- namespace `shop`: ShopLite, six FastAPI services and Postgres ([apps/shoplite/README.md](../apps/shoplite/README.md));
- namespace `observability`: OpenTelemetry Collector, Prometheus, Loki, Jaeger ([observability.md](observability.md));
- namespace `loadgen`: Locust;
- namespace `chaos-testing`: Chaos Mesh objects. The reader identity cannot see it.

## Flow of one incident

```
Prometheus alerts --poll--> alerts --group (5 min, 2 hops)--> incident
                                                                 |
                               person clicks Investigate (or RT_AUTO_INVESTIGATE=true)
                                                                 v
 TelemetrySource --> collect --> score (rca) --> evidence pack --> Gemini --> verify --> confidence
 (live or bundle)    45 min       fixed rules    redacted, IDs     1 request   V1-V6
                                                                 |
                                         hypotheses, citations, suggested action (stored)
                                                                 |
                  person: confirm / correct / reject the cause; dry run; approve by typing the target
                                                                 |
              worker: executor rollback or ConfigMap revert (HMAC token bound to the action hash) --> verify recovery
```

### 1. Alerts and incidents

`backend/app/ingest/alert_poller.py` reads Prometheus alerts. Alert rules are on 5xx ratio
and p95 latency per service. `backend/app/ingest/alerts.py` groups them: a new alert joins
an open incident that had an alert in the last 5 minutes (`RT_GROUP_WINDOW_S`) and has a
service within 2 hops in the dependency graph (`RT_GROUP_MAX_HOPS`, graph seeded by
`make rt-seed`).

### 2. Collection

The investigator reads telemetry only through the `TelemetrySource` seam
(`backend/app/telemetry/source.py`, `bundle.py`). The live source queries Prometheus, Loki,
Jaeger and the Kubernetes API as `roottrace-reader`. The bundle source answers the same
calls from a frozen recording (`RT_TELEMETRY_SOURCE=bundle:<run_id>`). It answers only calls
that were recorded exactly, so a replay takes the same code path.

`collect_raw()` (`backend/app/telemetry/collect.py`) reads a window that starts 45 minutes
before the first alert (30 minutes of baseline plus 15 minutes of incident lookback) and ends
now. The start is cut down to a whole minute and the end to a whole second; metric series,
error counts and the dependency graph stop at the last whole minute. It gets metric series, error logs and error
counts, error and slow traces, baseline traces, the service dependency graph, Kubernetes
events and objects, release-version splits, and changes from 30 minutes before the window.
A store that does not answer becomes a recorded gap, not an error.

### 3. Scoring

`backend/app/rca/` ranks candidate services with a fixed, weighted score
(`backend/app/rca/scoring.py`, weights in `config.py`): anomalies against the baseline,
where errors start in traces, added latency, how early the service went wrong, Kubernetes
signals and nearby changes, minus a penalty when a direct callee went wrong earlier. No
model is involved. The ranking goes into the evidence pack, and it stays
as the answer when Gemini is unavailable.

### 4. Evidence pack

`backend/app/ai/evidence_pack.py` builds a JSON pack with a stable ID per item: `E-M-NNN`
metric, `E-L-` log cluster, `E-T-` trace, `E-K-` Kubernetes event, `E-C-` change, `E-V-`
version split. Every item is redacted first (`redaction.py`). The pack has a budget of
about 24,000 estimated tokens; examples and low-scoring items are trimmed first, and
alerts, changes, candidates and version splits are never trimmed
([backend/app/ai/README.md](../backend/app/ai/README.md)).

### 5. Gemini

`backend/app/ai/gemini_client.py` is the only module that imports the Google GenAI SDK. One
request per investigation on `RT_MODEL_INVESTIGATE`, with structured output that must match
`InvestigationResult` (`contracts/schemas/`). At most 3 attempts with backoff, of which at most
one repairs invalid output. A circuit breaker, a per-minute limit and a daily cap guard the
calls. With `RT_GEMINI_FALLBACK=true`, one more request on `RT_MODEL_LIGHT` is made if the main
model timed out or returned a retryable error. Every HTTP attempt is recorded in `llm_calls`
and `.cache/llm_calls.jsonl`, without prompt or response text. There is no follow-up round.

If no answer comes, the investigation ends `degraded` with the rule-based ranking.

### 6. Verification and confidence

`backend/app/ai/verifier.py` applies rules V1 to V6 to the answer. It is pure: no I/O, no
clock. Citations to IDs that are not in the pack are dropped and counted. A citation is
"verified" when the cited item exists and is consistent with the claim, which does not make
the claim true. `confidence.py` computes the final confidence in code, never by Gemini:
mostly the verified share of supporting citations, plus agreement with the rule-based
ranking, telemetry coverage and the model's own label, minus a penalty for a verified
contradiction. A suggested action that the policy refuses is marked blocked here, with its
reason.

### 7. Review, approval and the fix

A person can confirm, correct or reject each cause (`POST /api/hypotheses/{id}/review`). For a
suggested action:

1. `POST /api/actions/{id}/dry-run`: the worker asks the Kubernetes API for a server-side dry
   run, and the UI shows the diff.
2. `POST /api/actions/{id}/approve` with the typed target name: the API checks the policy
   (`backend/app/actions/policy.py`), recomputes the action hash and issues an HMAC-SHA256
   approval token bound to it. The token is stored on the row, never returned.
3. `POST /api/actions/{id}/execute`: the worker takes the token, checks it again and checks
   that the cluster still matches the dry run. A rollback is one PATCH inside a database
   fence. A ConfigMap revert is two PATCHes, each inside its own fence: the old values, then
   a restart of the service.
4. The worker then watches for recovery: 5xx below 1%, p95 below 0.8 s, no alert firing, and
   the target's pods Ready (for a revert, also the old values still in place), held for `RT_VERIFY_STABLE_S`. Only then does the cause become
   `confirmed_by_remediation`.

Details: [executor.md](executor.md), [rbac.md](rbac.md), [security.md](security.md).

### 8. Audit

Reviews, approvals and every executor call append to `audit_log`
(`backend/app/core/audit.py`), a SHA-256 hash chain. `GET /api/audit/verify` walks the chain.

## Contracts

`contracts/schemas/` holds the JSON schemas shared by backend, frontend and evaluation:
`EvidenceItem`, `InvestigationResult` and the bundle format. The frontend's TypeScript types
are generated from them (`npm run gen:types`). Services and fault categories are enums.
`contracts/mocks/` is still empty; the UI's mock data is in `frontend/src/mocks/`.

## Evaluation path

`eval/run_eval.py` runs the same pipeline (`backend/app/ai/pipeline.py`, no database) and the
raw-log baseline on frozen bundles. `eval/score.py`, the only code that reads
`eval/ground_truth/`, scores the answers afterwards. See [evaluation.md](evaluation.md).

## Limits

- **One user.** There is no login. `get_current_user()` (`backend/app/api/deps.py`) returns
  the seeded `dev-approver`, so everyone is the same dev user, and roles are not enforced
  between people.
- **Two fixes.** The policy allows `rollback_deployment` and `revert_configmap`. Restart
  and scale are in the catalog (`backend/app/actions/catalog.py`) but refused.
- **Small evaluations.** Eval v1 answered each bundle once, eval v2 twice
  ([evaluation.md](evaluation.md)).
- **Audit chain has no key.** The hash chain is not signed with a secret. Someone with full
  database access can change rows and rebuild every hash, and verification will pass.
- **Whole-minute metrics.** Metric series and error counts stop at the window's last whole
  minute, so in a live investigation errors from the last seconds can show in the logs but not
  yet in the metrics.
- **Single machine.** One API, one worker, one database. The Gemini circuit breaker lives in
  the worker; `/api/health` shows the state the worker last reported, or "unknown" without a
  recent report.
