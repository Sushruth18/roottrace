# RootTrace backend

One Python package (`app`), several processes from the same code. All state is in Postgres.

| Process | Command | Does |
|---|---|---|
| api | `make rt-api` | HTTP under `/api` on `127.0.0.1:8000` (the Vite proxy target). Reads Postgres and enqueues jobs. Never calls Kubernetes or Gemini. |
| worker | `make rt-worker` | Claims jobs and runs their handlers. |
| change watcher | `make rt-watcher` | Watches namespace `shop` (read-only) and writes `change_events` and `k8s` alerts. `docs/change-watcher.md`. |
| executor | not built yet | The only thing allowed to write to Kubernetes (`backend/executor/`, SK). |

Status: health, the job queue, the schema, alert intake with grouping, the Prometheus alert poller
and the alerts, incidents and stats APIs work. No investigation yet.

## Run it

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/). Run `make` from the repo root.

```bash
make rt-db        # Postgres 16 in container roottrace-pg, 127.0.0.1:5434 (needs Docker)
make rt-migrate   # alembic upgrade head
make rt-seed      # the seven services; safe to rerun
make rt-api
make rt-worker                                 # in a second terminal; 3 threads, or CONCURRENCY=n
make rt-test
```

`make rt-db` creates `.env` from `.env.example` if it is missing, and otherwise only fills in
`RT_DB_PASSWORD` and `RT_DATABASE_URL`. The data stays in the volume `roottrace-pgdata`;
`make rt-db-stop` stops the container.

**Without Docker:** install Postgres 16 yourself, create a role that may create databases (the
tests create and drop their own), set `RT_DATABASE_URL=postgresql+psycopg://...` in `.env`, and
skip `make rt-db`. Without `make`, run the same `uv run ...` commands from `backend/` (see the
Makefile).

Try it:

```bash
curl http://127.0.0.1:8000/api/health
curl -X POST http://127.0.0.1:8000/api/internal/jobs/noop    # RT_ENV=dev only
```

API docs in dev: <http://127.0.0.1:8000/api/docs>.

## Layout

```
alembic.ini          reads the database URL from app/config.py
app/config.py        settings (RT_*). AI settings are NOT here: app/ai/llm_config.py
app/main.py          create_app() and the API entry point
app/api/             one router per area; errors are {"error": {"code", "message"}}
app/core/            allowed values for enum-like columns, logging
app/ingest/          alert intake, grouping, Prometheus poller (alerts.py, grouping.py, alert_poller.py);
                     change watcher and platform alerts (change_watcher.py, platform_alerts.py)
app/db/              models, session, migrations, seed, local container helper
app/workers/         enqueue (jobs.py), the loop (loop.py), handlers (handlers.py)
tests/               run against a throwaway database; skip if Postgres is unreachable
```

## Who owns what

See `.github/CODEOWNERS`. Do not edit another area without its owner on the PR.

| Folder | Owner |
|---|---|
| `app/ai/`, `app/rca/` | TG |
| `app/telemetry/`, `app/ingest/change_watcher.py` (and `platform_alerts.py`), `executor/` | SK |
| everything else in `backend/` | MS |

## Database

- Change `app/db/models.py`, then `cd backend && uv run alembic revision --autogenerate -m "..."`,
  **read the file**, `uv run alembic upgrade head`, `uv run alembic check`.
- Autogenerate and `alembic check` ignore CHECK constraints, sequences and the predicates of
  partial indexes. Change those by hand. A test compares CHECK constraints with the models.
- Allowed values live in `app/core/domain.py`. `tests/test_blueprint.py` holds the blueprint's
  columns and value lists.
- IDs: incidents are `INC-0001`; `jobs` and `audit_log` use bigint; `llm_calls` keeps TG's string
  IDs; evidence is `(investigation_id, "E-M-004")`; everything else is a UUID.
- Add parents with `session.flush()` before children: without `relationship()`s SQLAlchemy does
  not order inserts across tables.
- `actions.action_id` is the catalog entry (`rollback_deployment`); `approvals.action_id` is the
  foreign key to `actions.id`.
- `approvals` and `audit_log` are append-only by convention only (DB-level `UPDATE`/`DELETE`
  enforcement is not yet configured); `app/core/audit.py` computes and serializes the audit hash chain.
- Until something is deployed or merged, `0001_initial_schema.py` may be regenerated: run
  `alembic downgrade base` with the **old** file first.

## Schema against blueprint Phase 9

Every blueprint column exists under its blueprint name. "Changed" is relative to the first draft of
this scaffold, which was written without the blueprint. "Extra" columns are not in the blueprint.

| Table | Result | Extra columns kept |
|---|---|---|
| `users` | Changed: role `admin` is now `approver`; `display_name` is optional | `display_name`, `is_active`, `created_at` |
| `services` | Changed: added `id` (`name` is now unique, not the key); `depends_on` is a Postgres array, was jsonb | `created_at` |
| `alerts` | Changed: added `received_at` (was `created_at`); `source` limited to prometheus, manual, k8s; `summary` renamed `description` | `description`, `annotations`, `ends_at` |
| `incidents` | Changed: statuses were open, investigating, awaiting_review, remediating, closed; added `final_service`, `final_category`; `closed_at` renamed `resolved_at` | `namespace`, `services`, `opened_at`, `resolved_at`, `created_at`, `updated_at` |
| `change_events` | Changed: `occurred_at` is `at`; `diff` split into `old`, `new`; `commit_message` is `commit`; `kind` limited to four values | `namespace`, `object_kind`, `object_name` (now optional), `summary`, `created_at` |
| `investigations` | Changed: statuses were queued, running, completed, degraded, failed; added `mode`, `pack_tokens` | `telemetry_source`, `model`, `window_start`, `window_end`, `summary`, `uncertainty`, `recommended_next_step`, `symptom_services`, `data_gaps`, `result`, `created_at` |
| `evidence_items` | Changed: `evidence_id` is `id` (key: `investigation_id`, `id`) | `payload`, `created_at` |
| `hypotheses` | Changed: `suspected_service` is `service`; `fault_category` is `category`; `confidence` is `llm_confidence`, now optional; added `final_score`, `final_level` | `missing_evidence`, `created_at` |
| `hypothesis_evidence` | Changed: `role` is `relation` (supports, contradicts; `related_change` removed); boolean `verified` is `verification` (default unverified) | `investigation_id` (**required**, for the composite FK), `created_at` |
| `considered_changes` | Changed: keyed by `change_event_id`, was an evidence ID | `evidence_id` (optional, composite FK), `created_at` |
| `llm_calls` | **Matches** (superset of TG's `LlmCall`) | `created_at` |
| `reviews` | Changed: `decision` is `verdict`; `comment` is `note`; `hypothesis_id` required; `investigation_id` removed | `created_at` |
| `actions` | Changed: `action_type` is `action_id`; value `none` removed; new status list (**PROPOSED**) | `investigation_id`, `rationale`, `expected_effect`, `result`, `verification`, `executed_at`, `verified_at`, `created_at` |
| `approvals` | Changed: added `decision`, `reason`; approve requires `typed_target` and `action_hash`, block and cancel do not; token fields now optional | `nonce`, `expires_at`, `created_at` |
| `audit_log` | Changed: `created_at` is `at`; `entity_type` is `entity`; `actor` limited to user, system, gemini, executor | `actor_user_id` |
| `jobs` | Changed: `last_error` is `error` | `max_attempts` (**required**, `enqueue()` fills it), `locked_by`, `dedupe_key`, `created_at`, `finished_at` |
| `eval_runs` | Redesigned: one row per recorded run, `run_id` and `scenario_id` (column names ours) | `created_at` |
| `eval_results` | Redesigned: one row per run, system and repetition (column names ours) | `investigation_id`, `predicted_service`, `predicted_category`, `model`, `git_sha`, `metrics`, `created_at` |

The `services` seed already matched the blueprint topology (payment has no database).

### Still PROPOSED

- `actions.status`: proposed, dry_run_done, approved, blocked, cancelled, executing, executed,
  failed, verified, verification_failed (derived from the audit events).
- `alerts.status`: firing, resolved.
- `alerts.severity` and `incidents.severity`: free text, no constraint in the database. Intake
  accepts info, warning and critical (`ALERT_SEVERITIES`).

### Choices where the blueprint is silent

- `investigations.mode` has no value list, so it is free text.
- Evidence `type` words (metric, log_cluster, trace, k8s_event, change, version_split) follow
  CLAUDE.md and TG's evidence pack; the blueprint gives the ID letters.
- Column names and types of the two eval tables.
- Job statuses (queued, running, done, failed, cancelled).
- `actions.target` is limited to the seven services.

### Open questions

| Question | For |
|---|---|
| `verification="hallucinated"` cannot be stored for an invented ID: the composite FK rejects it. Where are hallucinated citations counted? `frontend/UI_RULES.md` says the Gemini call log, but `llm_calls` has no column for it. | TG, MS |
| `eval_runs.scenario_id` puts the run-to-scenario mapping in a database RootTrace can read. CLAUDE.md forbids scenario words in anything it can query. Accept (investigation code never reads eval tables) or move eval data elsewhere? | TG |
| TG's `related_change_ids` has no `relation` value. It survives only in `investigations.result`. | TG |
| TG's `considered_changes` names changes by evidence ID (E-C-...). The persister must map each to a `change_events` row, including in replay mode, where bundle changes must be stored first. | TG, MS |
| The stream endpoint sends `hypothesis.updated` and `action.updated`, which are not in the internal event list; `action.verification_failed` is an audit event but not in that list; no `investigation.step` reports `failed`. | MS |
| Who may block or cancel an action? | MS |
| `frontend/src/types/domain.ts` and its mock still use the old incident statuses. | SU |

## Alert intake (`app/ingest/`)

Every source goes through one function. It does not commit; commit at once, because it holds an
advisory lock that makes all other intake wait.

```python
from app.ingest.alerts import AlertIn, fingerprint, ingest_alert, resolve_alert

alert_in = AlertIn(
    name="HighErrorRate",
    service="payment",
    severity="critical",
    source="prometheus",
    starts_at=active_at,
    labels=labels,  # unknown label keys are dropped
)
with sessions.begin() as session:
    # result: .alert .incident .created_incident .duplicate .held
    result = ingest_alert(session, alert_in)
with sessions.begin() as session:
    resolve_alert(session, fingerprint(alert_in), at)  # later, when it stops firing
```

- **Duplicates:** a prometheus or k8s alert whose fingerprint (name, service, labels without `pod`,
  `instance`, `value`) is already firing is not inserted again. The same firing (same `starts_at`)
  reported after it was resolved reopens the row. Manual alerts are always new.
- **Grouping:** a new alert joins an unresolved incident (any status but `resolved`) that
  *received* an alert in the last `RT_GROUP_WINDOW_S` (300) seconds and has a service within
  `RT_GROUP_MAX_HOPS` (2) of the alert's, in `services.depends_on` taken as undirected. Of several:
  newest alert, then lowest id. The window uses arrival time, not `starts_at`. Needs `make rt-seed`.
- Because **any** service in the incident counts, incidents widen: `catalog` is 3 hops from
  `payment` but 1 from `gateway`, so it joins a cascade that has reached `gateway`. This is a
  documented limitation: the blueprint grouping rule is kept as written.
- A new incident gets `window_start = starts_at - 15 min` from its first alert, and the highest
  severity of its alerts. Resolving alerts does not resolve it.
- **Investigations:** with `RT_AUTO_INVESTIGATE=true` (default false) a new incident, or a join
  more than 2 minutes after the last `investigations` row, enqueues `investigate`.
- **Held k8s warnings:** a `k8s` alert with severity `warning` (ProbeFailing) may join an incident
  but never opens one and never starts an investigation (not even the 2-minute re-trigger). With
  nothing to join it is stored with `incident_id` null (`.held`, log line `held: k8s warning
  cannot open an incident`). When another alert opens an incident, held warnings received in the
  last `RT_GROUP_WINDOW_S` on a service within `RT_GROUP_MAX_HOPS`, still firing or resolved
  within that window, are attached under the same lock; they widen `window_start` back, but the
  title is the opening alert's. Critical k8s alerts (OOMKilled, CrashLoopBackOff) open incidents
  as before. Held alerts count in `alerts_last_hour`, not in `incidents_last_hour`.
- **Events:** `alert.received` and `incident.created` are log lines, written after commit.
  Duplicates that change nothing are not logged.

API (no authentication yet; POST will need the `responder` role):

| Endpoint | Returns |
|---|---|
| `POST /api/alerts` | `{alert, incident_id}` |
| `GET /api/alerts?since=&status=&incident_id=&limit=` | alerts, newest first |
| `GET /api/incidents?status=&limit=` | `{id, title, status, severity, window_start, window_end, alert_count, services, first_alert_at, last_alert_at}`, newest first |
| `GET /api/incidents/{id}` | `{incident, alerts, latest_investigation}` (the last is null for now) |
| `GET /api/stats` | `{alerts_last_hour, incidents_last_hour, open_incidents, noise_reduction}` |

`noise_reduction` is `1 - incidents_last_hour / alerts_last_hour`, null without alerts.

### Prometheus poller (`app/ingest/alert_poller.py`)

The worker runs `poll_alerts` every `RT_POLL_ALERTS_EVERY_S` (10) seconds after the previous poll,
under the dedupe key `recurring:poll_alerts`; a database lock also stops two polls overlapping.
`RT_POLL_ALERTS_ENABLED=false` turns it off. `make rt-worker` starts three threads, so a
long job does not delay polling; `CONCURRENCY=1` would.

- Alerts come from `TelemetrySource.prom_alerts()`, so `RT_TELEMETRY_SOURCE=bundle:<run_id>` replays.
- `firing` only. `alertname` is the name, `service_name` the service (others are skipped and logged
  once), `annotations.summary` the description, `activeAt` the `starts_at`. That is when the alert
  went *pending*; it fires `for` later (1 or 2 minutes with the standard rules).
- `severity`: the rules set `critical` (HighErrorRate) and `warning` (LatencyP95High). A missing or
  unknown value becomes `RT_ALERT_DEFAULT_SEVERITY` (`warning`).
- A firing prometheus alert that is missing from the answer is resolved. No answer resolves
  nothing, is logged once per outage, and shows as `prometheus: "unreachable"` in `/api/health`.
- If a worker is killed mid-poll (not stopped with SIGINT or SIGTERM), polling pauses until the
  job is recovered as stale, up to `RT_JOB_LOCK_TIMEOUT_S` (300 s).

Record real replies for tests: `uv run scripts/record_prom_alerts.py --seconds 660 --out f.json`.

## Jobs

```python
from app.workers.jobs import enqueue

enqueue(
    session,
    "investigate",
    {"incident_id": incident.id},
    dedupe_key=f"investigate:{incident.id}",
)
session.commit()  # enqueue does not commit
```

Handlers are wired up in **`register_handlers()`** in `app/workers/handlers.py`:

```python
registry.add("investigate", investigate_handler(settings))  # one-off jobs
registry.add("poll_alerts", poll_alerts, every_s=10)  # repeats
```

With `every_s`, the worker keeps one job of that kind going under the dedupe key
`recurring:<kind>`. The next run is queued `every_s` seconds after the previous one finishes,
done or failed. Only `poll_alerts` repeats. Finished rows are not cleaned up (a 10-second job
adds about 8,600 a day).

| Kind | What | Who, when |
|---|---|---|
| `poll_alerts` | Prometheus alerts into incidents, every 10 s | done |
| `watch_changes` | unused: the change watcher is its own process (`make rt-watcher`) | stub to remove (MS) |
| `investigate` | collect, score, pack, Gemini, verify (`app/investigations/runner.py`) | MS wiring done; awaits `app/ai/investigator.py` (TG) |
| `close_incidents` | resolve non-resolved incidents 10 min after last alert ends, every 60 s | done |
| `retry_degraded` | once, 2 min after a degraded investigation | TG, Dec 4-7 |
| `verify_action` | every 30 s for up to 5 min after execution | SK, Dec 8 |
| `noop`, `sleep` | testing only | |

- Delivery is **at least once**. A job runs again if its worker dies or it runs longer than
  `RT_JOB_LOCK_TIMEOUT_S` (300 s). There is no heartbeat, so handlers must be safe to repeat and
  must finish within that time.
- **The change watcher is not a job:** a watch has no end, and a job running past the lock timeout is
  run again. It is `python -m app.ingest.change_watcher`.
- A handler that raises is retried with exponential backoff, up to `max_attempts`, then `failed`.
  This includes the `NotImplementedError` stubs.
- `error` stores the exception message: never put secrets in exception messages.
- Ctrl+C or SIGTERM lets the current jobs finish, then stops.
- Internal event names for jobs and SSE are in `app/core/domain.py` (`EVENT_NAMES`). Nothing
  publishes them yet.

## Where MS picks up

1. **Investigations lifecycle & API (`app/investigations/`, `app/api/investigations.py`, `app/core/events.py`):**
   - `POST /api/incidents/{id}/investigations` (`202` `{investigation_id, status: "queued"}`, `409` `investigation_running` if active, `404` if incident unknown).
   - `GET /api/investigations/{id}` (flat blueprint shape with `status`, `degraded_reason`, `mode`, `telemetry: {source, bundle_run_id, captured_at, window_start, window_end}`, `model`, `created_at`, `summary`, `uncertainty`, `recommended_next_step`, `symptom_services`, `evidence_ids`, `hypotheses[]`, `considered_changes[]`, `llm_calls[]`).
   - `GET /api/incidents/{id}` (`latest_investigation` summary with `degraded_reason`, `mode`, `telemetry`) and `GET /api/incidents/{id}/investigations` (newest first).
   - `GET /api/health` includes `telemetry_source` (`live` | `bundle:<run_id>`) and `gemini_circuit` (`closed` | `open` | `half_open` | `unknown`).
   - **Investigator runner contract for TG (`app/investigations/runner.py`):** imports `app.ai.investigator` and calls `investigate | run_investigation | run` passing matching kwargs `sessions` (also `session_factory`), `investigation_id`, `incident_id`, `source` (also `telemetry_source`), `report_step` (also `on_step`), and `settings`.
     - **Session rule:** Open short-lived DB sessions from `sessions` (e.g. `with sessions.begin() as session:`) and **never hold a transaction open across `report_step(...)` calls** (which open and commit their own short transactions and touch the job lock).
     - **Safety net:** If the investigator raises OR returns without transitioning the investigation to a terminal status (`done`, `degraded`, `failed`), the runner marks it `failed` with `"investigator returned without a final step"`.
   - Dev fixture loader: `RT_DEV_FIXTURES=true make rt-dev-investigation INCIDENT=INC-0001`.
2. **SSE (`app/core/events.py`, `app/api/incidents.py`):**
   - `GET /api/incidents/{id}/stream` (`text/event-stream`, `Cache-Control: no-cache`, `Connection: keep-alive`, `X-Accel-Buffering: no`): one PG `LISTEN rt_events` sync connection per API process on a daemon thread fanning out via `loop.call_soon_threadsafe` to bounded client `asyncio.Queue`s; sends an initial `investigation.step` catch-up event on connect (or `: connected` immediately when no investigation exists yet) and `: ping` every 15 s.
3. **Evidence & LLM Calls (`app/api/evidence.py`, `app/api/llm_calls.py`):**
   - `GET /api/evidence?investigation_id=&type=&service=` and `GET /api/evidence/{id}?investigation_id=` (`400` without `investigation_id`), returning items with `verification` status.
   - `GET /api/llm-calls?investigation_id=` returning `llm_calls[]` and `totals` (`calls`, `input_tokens`, `output_tokens`, `thinking_tokens`, `est_cost_usd`).
4. **Human Review & Audit (`app/reviews/`, `app/api/reviews.py`, `app/api/deps.py`, `app/core/audit.py`):**
   - `POST /api/hypotheses/{id}/review` (`confirm`, `correct`, `reject`), enforcing the hypothesis state machine, writing hash-chained `audit_log` rows (`hypothesis.reviewed`), and publishing `hypothesis.updated`. Uses `get_current_user()` from `app/api/deps.py` (`503` if no active `responder`/`approver` exists in `users`). An `unsupported` hypothesis (an answer of `unknown` is one) can be corrected or rejected, never confirmed. A run's hypotheses can be reviewed until a newer run gives a different answer (`409 stale_investigation`).
5. **Incident auto-close (`close_incidents` worker job every 60 s):**
   - Resolves non-resolved incidents (`status = "resolved"`, `resolved_at = now`) that have at least one alert, zero `"firing"` alerts, all alert `ends_at <= now - 10 min`, and zero active investigations (publishes no SSE event).
6. Once TG's `app/ai/investigator.py` lands, set `RT_AUTO_INVESTIGATE=true`.
7. **API Rate Limiting (deferred from Dec 7 — not implemented):**
   - Per-user HTTP API rate limiting is deferred until real authentication replaces the `get_current_user()` development shim, which does not reliably identify the actual requester. IP-based rate limiting and session authentication are not added at this stage.
   - Intended future design once real authentication exists: 60 requests per 60 seconds per authenticated user, backed by a shared PostgreSQL counter with atomic updates, failing closed with HTTP `503` if storage is unavailable, scoped initially to routes using real authenticated user identity (`GET /api/health` and SSE `GET /api/incidents/{id}/stream` remain exempt).

Remaining / upcoming (MS): dry-run to executor wiring with SK, Dec 8; real authentication (`POST /api/auth/login`) and deferred per-user rate limiting thereafter. Roles: viewer reads, responder reviews and requests dry runs, approver approves.

## Telemetry (`app/telemetry`, SK)

Read-only clients for Prometheus, Loki, Jaeger and Kubernetes behind the `TelemetrySource` seam:
`get_telemetry_source()` returns a live source or a frozen bundle (`RT_TELEMETRY_SOURCE=live` or
`bundle:<run_id>`), with the same methods and typed results. Calls that cannot be answered return
`TelemetryMissing` instead of raising. Take windows from `source.now()`, never the wall clock.
Kubernetes is read as `roottrace-reader` (`make rbac-up`; `docs/rbac.md`). Details, retention limits
and the probe: `app/telemetry/README.md`. Tests: `make telemetry-test`.

An investigation reads everything with one call: `collect_raw(src, window_for_incident(first_alert_at,
src.now()))` live, `collect_raw(src, src.window())` on a bundle. Capture a bundle with
`python -m app.telemetry.capture` (`eval/bundles/README.md`).

`source.changes(start, end)` returns the change watcher's rows as typed `Change`s (live: this
database; bundle: `changes[]`), with adapters for `rca` and the evidence pack.

Settings: `RT_WATCH_NAMESPACE` (`shop`), `RT_WATCH_TIMEOUT_S` (300), `RT_PROMETHEUS_URL`, `RT_LOKI_URL`, `RT_JAEGER_URL`, `RT_TELEMETRY_SOURCE`, `RT_BUNDLE_DIR`,
`RT_K8S_KUBECONFIG` (default `secrets/roottrace-reader.kubeconfig`), `RT_K8S_NAMESPACE` (`shop`),
`RT_TELEMETRY_TIMEOUT_S` (10).

## TG's AI code (`app/ai`)

`app.ai` is part of this package: the worker imports it like any other module
(`from app.ai.gemini_client import GeminiClient`). Do not put the repo root on `sys.path`.

- **Dependencies** are in `pyproject.toml`: `google-genai==3.6.1` (pinned, do not upgrade
  without TG), `httpx`, `pydantic`, `python-dotenv`; `jsonschema` for TG's contract tests in
  the dev group. `app/ai/requirements.txt` only points here.
- **Settings:** `GeminiSettings.from_env()` (`app/ai/llm_config.py`) reads the environment plus
  the repo-root `.env`, the environment winning, like `app/config.py`. `os.environ` is not
  changed and the key is never logged. AI settings stay out of `app/config.py`.
- **Tests:** `make rt-test` (or `uv run pytest` here) runs `tests/` and `app/ai/tests/`. The AI
  tests need no database and no network.
- **Ruff:** the `[tool.ruff]` table in `pyproject.toml` only sets `src = ["."]`, so `app` is
  first-party whether ruff runs from the repo root or from `backend/`.

### Evidence pack (`app/ai/evidence_pack.py`)

`build_pack(PackInputs)` turns typed collector and scorer output (`app/ai/pack_inputs.py`)
into the JSON Gemini reads. It makes no queries and reads no files.

```python
from app.ai.evidence_pack import build_pack
from app.ai.pack_inputs import PackInputs

result = build_pack(PackInputs(incident=..., metrics=[...], logs=[...], changes=[...]))
result.canonical_json  # the prompt payload: sorted keys, floats rounded, same bytes every time
result.index  # "E-M-001" -> {id, type, service, ts_start, ts_end, summary, query, source_url, payload}
result.trimmed  # items dropped by the token budget, per type (also in the pack)
```

- Sections: `incident`, `topology`, `coverage`, `candidates` (the scorer's top 5, labelled
  "heuristic prior"), `evidence`, `suspicious_items`, `trimmed`. Items follow TG's fixture
  (`app/ai/fixtures/s7_minimal_pack.json`): `id, type, service, at, summary, data`.
- IDs `E-<M|L|T|K|C|V>-NNN`, numbered per type from 001 in rank order.
- Caps: 3 metrics per service (20 one-minute points), 5 log templates per service (2 examples),
  5 error and 3 slow traces, k8s events merged by (reason, object), every change from 30 minutes
  before the first alert to the window end.
- Budget, estimated as characters / 4: above 12,000 tokens it drops slow traces, then log
  templates, metrics, error traces and k8s events, weakest first. Changes, version splits and
  the candidates are never dropped. Above 24,000 after that it raises `PackTooLargeError`.
- Every evidence string goes through `redaction.py`. ConfigMap values are redacted unless the
  key is in `CHANGE_VALUE_ALLOWLIST`. Text that addresses an AI or asks for an action is
  flagged (`suspicious_content`), not removed.
- Each `index` row maps directly onto `evidence_items`
  (`EvidenceItem(investigation_id=..., **row)`).
- `make rt-pack` builds the pack from `app/ai/fixtures/s7_pack_input.json` and prints it.
