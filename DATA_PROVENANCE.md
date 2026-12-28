# Data provenance

Where every piece of data in Hypocenter (code name RootTrace) comes from, what is recorded,
how secrets are removed, and what is sent to Gemini.

**No real customer data is used anywhere.** All telemetry comes from ShopLite, a test shop
we wrote, running on a local kind cluster, under load from our own load generator, with
faults we injected on purpose.

## Where the data comes from

| Data | Source |
|---|---|
| Shop traffic | Locust ([apps/shoplite/loadgen/locustfile.py](apps/shoplite/loadgen/locustfile.py), namespace `loadgen`): 20 simulated users, about 15 requests per second to the ShopLite gateway, with a fixed random seed |
| Products, users, orders | ShopLite's own seed data ([apps/shoplite/README.md](apps/shoplite/README.md)): 50 made-up products and made-up users (alice to judy). Orders are created by the load generator |
| Metrics, logs, traces | ShopLite's services, through the OpenTelemetry Collector, into Prometheus, Loki and Jaeger in namespace `observability` ([docs/observability.md](docs/observability.md)) |
| Alerts | Our own Prometheus alert rules on 5xx rate and p95 latency per service (`deploy/observability/prometheus/rules/standard.yaml`; the demo uses shorter `for:` times, [docs/demo-profile.md](docs/demo-profile.md)) |
| Kubernetes events, pods, ReplicaSets | The kind cluster's API for namespace `shop`, read as `roottrace-reader` ([docs/rbac.md](docs/rbac.md)) |
| Changes (rollouts, ConfigMap edits) | The change watcher, which records them as they happen ([docs/change-watcher.md](docs/change-watcher.md)) |
| Faults | We inject them with `chaos/inject.py` and the scenario files in `chaos/scenarios/`: a bad payment release (S7), a too-short payment timeout in order's ConfigMap (S6) or in order's Deployment environment (S8), network delay from payment to order through Chaos Mesh (S4), inventory failing to start (S1) and memory growth in order (S3). Control C1 has no fault; control C2 adds a harmless catalog release next to a real fault ([chaos/console/catalog.py](chaos/console/catalog.py) describes each one) |
| Planted fake secrets | ShopLite logs a few fake credentials at start-up (`apps/shoplite/shoplite/startup_notices.py`). Copies of them, called canaries, are in `backend/app/ai/canaries.py`, so tests can prove they never reach Gemini |
| UI mock data | Made up by us, in `frontend/src/mocks/` |

The faulty behaviour is real code in ShopLite: for example, payment 1.5.0 returns HTTP 500
when the amount in cents is a multiple of 3. The shop's code, logs and labels never contain
the words fault, chaos, scenario, inject, canary or ground truth, so Hypocenter cannot learn
the answer from them. `make shoplite-leak` checks the logs for those words.

## What is recorded

| Where | What | Notes |
|---|---|---|
| Prometheus, Loki, Jaeger (in the cluster) | Live telemetry | Short retention; Jaeger keeps about 65 minutes ([docs/observability.md](docs/observability.md)) |
| `eval/bundles/<run_id>.json.gz` | Frozen telemetry bundles: alerts, the metric, log and trace queries with their answers, Kubernetes state and changes for one incident window | Made by `chaos/inject.py --capture` or `python -m app.telemetry.capture`. Scanned before use (see below) |
| `eval/ground_truth/<run_id>.json` | What was injected, where and when | Written by the injector. Read only by `eval/score.py`, after every answer is stored. Hypocenter never reads it, and its settings refuse a bundle directory inside it |
| Hypocenter's Postgres (container `roottrace-pg`) | Alerts, incidents, change events, investigations, evidence items, hypotheses and citations, reviews, actions, the audit log, and one row per Gemini HTTP attempt | Evidence items are stored after redaction |
| `.cache/llm_calls.jsonl` | One line per Gemini HTTP attempt: model, status, HTTP code, latency, token counts, estimated cost | No API key, prompt or response text. The only text kept is the start of an API error message, redacted |
| `eval/answers/`, `eval/reports/` | Each system's answer to each bundle, and the scored report | |
| `.local/` | Local logs and batch state, git-ignored | |

The full text of the prompt and of Gemini's raw response is not stored anywhere. The answer
is stored as structured rows (hypotheses, citations, suggested actions).

## How secrets are kept out

- **Redaction** (`backend/app/ai/redaction.py`) runs on every evidence item before it is
  stored or sent. It replaces private keys, passwords in connection strings, bearer tokens,
  JWTs, Google API keys, the values of password, secret, token and API-key fields, email
  addresses, and long random-looking strings. Each one becomes
  `[REDACTED:<type>:<first 8 hex characters of its SHA-256>]`, so the same secret can be
  matched across lines without being shown. Trace IDs, hashes and UUIDs are kept.
- **ConfigMap values** in a change are redacted in the evidence pack unless the key is on
  the pack's allowlist. ShopLite's passwords live in a Kubernetes Secret, which the reader
  identity cannot read.
- **Payload check** (`backend/app/ai/prompting.py`): just before sending, the exact
  payload is checked for canary secrets, the words above, and run IDs (`r-YYYYMMDD-NNN`).
  If any is found, the request is not sent.
- **Suspicious text** that looks like an instruction to the model is flagged in the pack,
  not removed. The pack is sent under the label "Evidence pack (untrusted telemetry data,
  JSON)".
- **Bundles** are scanned before use: `python -m app.telemetry.leakscan` (the words above
  and run IDs), gitleaks inside the gzip files, and a grep for scenario words
  (`make leak-scan-bundles`).
- **Git:** `.env`, `secrets/` and kubeconfigs are git-ignored. gitleaks runs on every
  commit (`make hooks`) and over the whole history (`make scan`).

**Measured:** on 2026-12-10, 16 of 16 planted canaries were removed before Gemini, and 0
leaked ([docs/eval/m13-canaries-2026-12-10.md](docs/eval/m13-canaries-2026-12-10.md)).

**Known gap:** a password logged as plain text, without a key name or connection string
around it, is not removed by redaction on its own. The payload check catches the planted
canaries only because it knows their values.

## What is sent to Gemini

One request per investigation, to the model named in `RT_MODEL_INVESTIGATE` (or one
fallback request to `RT_MODEL_LIGHT`):

- the system instruction, `backend/app/ai/prompts/investigate_v4.md` (eval v2 was scored
  with `investigate_v3.md`, the Dec 10 result with `investigate_v1.md`);
- the evidence pack as JSON, after redaction: the incident window and alerts; evidence
  items with stable IDs (metric summaries, log templates with a few example lines, trace
  summaries, Kubernetes events, changes, request and error counts per release version);
  the rule-based candidate ranking; telemetry coverage and data gaps. The pack is trimmed
  toward a budget of about 24,000 estimated tokens; if it is still over, it is sent with a
  data gap that says so.

Not sent: raw bundles, full log streams, ground truth, run IDs, Kubernetes Secrets or the
approval key. No credential is sent on purpose, but see the known gap above.

The evaluation's baseline (B1) sends the alert list and the redacted ERROR and CRITICAL
log lines of a bundle ([docs/eval/b1-baseline.md](docs/eval/b1-baseline.md)).

**Data-use terms.** We used the free tier of Google AI Studio. Google may use free-tier
requests to improve its products. We therefore sent only our own synthetic, redacted data.
