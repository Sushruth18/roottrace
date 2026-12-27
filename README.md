# Hypocenter

**An alert storm comes in. One incident comes out, with the most likely cause, the evidence for it, and a suggested fix that waits for a person.**

> Hackathon prototype for Code Red 2026 (PS-02), tested only on our own test shop. It is
> not ready for real systems. It suggests a fix and names the most likely cause.
> Nothing changes in the cluster until a person approves.

The code still uses the project's old name, RootTrace. Commands, paths, environment
variables (`RT_*`), the kind cluster `roottrace` and the `roottrace.io/*` annotations keep
that name. Only the product name shown to people is Hypocenter.

## What it is

When something breaks in a Kubernetes application, many alerts fire at once: errors at the
gateway, slow responses in the service that calls the broken one, failures further down.
The on-call engineer has to work out which alert is the cause and which are side effects.

Hypocenter:

1. groups the alerts into one incident;
2. reads metrics, logs, traces, Kubernetes events and recent changes for the incident's
   time window;
3. scores the likely causes with fixed rules, then asks Gemini to rank them and to cite
   evidence for each claim;
4. checks every citation with fixed rules and drops any that point at evidence that does
   not exist;
5. shows the ranked causes, the evidence and what is still uncertain;
6. offers a fix (today only a rollback of a bad release) that runs only after a person
   approves it by typing the target's name. The person can also confirm, correct or
   reject the cause; a rejected cause offers no fix.

## Who it is for

On-call engineers and SREs who run services on Kubernetes and want to get from "many alerts"
to "this release of this service is the likely cause" faster, without handing control to
a tool. It is built and tested on ShopLite, a small shop we wrote for this purpose.

## How it works

```
ShopLite (ns shop) --OTel--> Collector --> Prometheus / Loki / Jaeger (ns observability)
        |                                          |
   change watcher (reads Kubernetes)         alert poller
        |                                          |
        +------------> Hypocenter API + worker (Postgres) <------------+
                              |                                         |
            collect -> score -> evidence pack -> Gemini -> verify       |
                              |                                         |
                        React UI (:5173): review, approve  ---->  executor (rollback only)
```

- **Telemetry:** ShopLite's six services send traces, metrics and logs through an
  OpenTelemetry Collector to Prometheus, Loki and Jaeger ([docs/observability.md](docs/observability.md)).
- **Alerts and incidents:** the worker polls Prometheus alerts every 10 s. Alerts within
  5 minutes and 2 service hops of each other join one incident.
- **Changes:** the change watcher records rollouts and ConfigMap edits in namespace `shop`
  as they happen ([docs/change-watcher.md](docs/change-watcher.md)).
- **Investigation:** a person starts one from the UI (or the worker does, with
  `RT_AUTO_INVESTIGATE=true`). The worker collects 45 minutes of telemetry before the first
  alert, scores candidate causes, builds a redacted evidence pack with stable IDs
  (`E-M-001`, `E-L-002`, ...), makes one Gemini request and checks the answer.
- **Action:** a person reviews the server-side dry run and approves the suggested rollback
  by typing the target's name. The executor runs it with a short-lived signed approval,
  then checks that the service has recovered ([docs/executor.md](docs/executor.md)).
- **Replay:** the same code can read a frozen telemetry bundle instead of the live
  stores (`RT_TELEMETRY_SOURCE=bundle:<run_id>`), which is how the evaluation runs.

More detail: [docs/architecture.md](docs/architecture.md), [docs/security.md](docs/security.md),
[docs/evaluation.md](docs/evaluation.md), and where the data comes from:
[DATA_PROVENANCE.md](DATA_PROVENANCE.md).

## How Gemini is used

| Feature | Module | Model (env var) | Requests per investigation |
|---|---|---|---|
| Rank the causes, cite evidence for each claim, suggest an action | `backend/app/ai/investigator.py` | `RT_MODEL_INVESTIGATE` (`.env.example`: `gemini-3.6-flash`) | 1 request, at most 3 attempts |
| Fallback when the main model times out or returns a retryable error | `backend/app/ai/investigator.py` | `RT_MODEL_LIGHT` (`.env.example`: `gemini-3.5-flash-lite`) | at most 1, only with `RT_GEMINI_FALLBACK=true` |
| Evaluation runs (Hypocenter and the raw-log baseline) | `eval/run_eval.py` | `RT_MODEL_LIGHT` for eval v1 | 1 request per run, at most 3 attempts |

- Model IDs come only from the environment. Only `backend/app/ai/gemini_client.py` imports
  the Google GenAI SDK. The SDK's own retries are off. Ours are bounded: at most 3 attempts,
  and one repair attempt for invalid output counts as one of the 3. A circuit breaker, a
  per-minute limit and a daily cap stop runaway calls.
- Gemini receives the system instruction (`backend/app/ai/prompts/investigate_v3.md` in the
  live app; the Dec 10 result was made with `investigate_v1.md`) and the evidence pack as
  JSON: summaries of the telemetry with a few example log lines, not the raw streams, all
  redacted first ([DATA_PROVENANCE.md](DATA_PROVENANCE.md)). The output must match the
  `InvestigationResult` schema.
- Gemini does not decide anything on its own. The fixed-rule verifier checks every citation
  (rules V1 to V6, `backend/app/ai/verifier.py`), and a person reviews the result.
- If Gemini cannot answer, the investigation is marked `degraded` and the rule-based
  ranking is kept.
- There is no follow-up round: one request per investigation.

## Why this workflow

The steps follow the Google SRE book's advice on troubleshooting and incident response:

- [Effective Troubleshooting](https://sre.google/sre-book/effective-troubleshooting/):
  form hypotheses from what the system shows, test them against evidence, and check what
  changed recently. Hypocenter ranks hypotheses, cites the evidence for each, and lists the
  changes it considered.
- [Monitoring Distributed Systems](https://sre.google/sre-book/monitoring-distributed-systems/):
  alert on symptoms (errors, latency) and look for causes behind them. Our alert rules are
  on 5xx rate and p95 latency per service.
- [Managing Incidents](https://sre.google/sre-book/managing-incidents/): one incident,
  clear ownership, and a person in command. Hypocenter groups the storm into one incident and
  leaves every decision to a person.
- [Emergency Response](https://sre.google/sre-book/emergency-response/) and
  [Postmortem Culture](https://sre.google/sre-book/postmortem-culture/): keep a record of
  what was done and why. Every review, approval and action goes into the audit log.

## Results

From [docs/eval/eval-v1-summary.md](docs/eval/eval-v1-summary.md) (report dated
2026-12-10). Both systems used the same model (`gemini-3.5-flash-lite`), the same output
schema and the same 12 frozen bundles (5 dev, 5 test, 2 controls), and answered each
run once (k = 1). "Baseline" is one Gemini request on the raw error log lines and the
alert list.

| | Hypocenter | Baseline |
|---|---|---|
| Right service and category first, held-out test runs | 3 of 5 (60%) | 0 of 5 (0%) |
| Right service and category first, all 11 runs with a cause | 6 of 11 (55%) | 1 of 11 (9%) |
| Right service first, all 11 | 8 of 11 (73%) | 6 of 11 (55%) |
| Cited IDs that were not in its input | 0 of 42 | 0 of 24 |
| Human-graded citations: supports / partly / does not support | 16 / 4 / 0 of 20 | not graded |
| Median input tokens | 11,574 | 68,890 |
| Median cost per investigation (list price) | $0.0052 | $0.0221 |

**Misses.** Hypocenter got these wrong:

- Network delay on payment, twice (r-20261205-003, r-20261206-005): it named order as
  the service.
- Memory exhaustion on order, twice (r-20261206-008, r-20261206-009): it named the right
  service but the category pod_failure.
- The harmless-change control (r-20261207-002): it blamed a harmless catalog release at
  medium confidence, instead of the payment delay that was the real cause.

On the no-fault control it correctly named no cause; the baseline asserted one. With 5
test runs, one run moves the test score by 20 points, so no significance is claimed. Every
miss of both systems is listed in the summary.

**Live run.** On 2026-12-13 (incident INC-0017) a bad payment release (1.4.0 to 1.5.0)
raised 4 alerts. Hypocenter ranked payment / deployment_regression first at high
confidence (0.985), with 4 of 4 citations verified. Release 1.5.0 answered 11,310 requests
with 60.87% 5xx, and 1.4.0 answered 12,917 with 0%. The first Gemini attempt timed out (504)
and was retried. A person confirmed the cause. The fault was run twice that day; in the
second round a person approved the rollback by typing "payment", the executor rolled back,
and recovery was verified after 30 s of stable checks. Source:
`frontend/src/landing/inc0017.ts`.

## Limits and known failures

- **No login.** Everyone acts as the same dev user (`get_current_user()` in
  `backend/app/api/deps.py` returns the seeded `dev-approver`). The approval steps are
  real, but they do not prove who approved.
- **Only one fix works.** The only action the policy allows is `rollback_deployment`, so
  only a bad release can be fixed from Hypocenter. Restart, scale and ConfigMap revert are
  in the catalog but refused.
- **One attempt per test.** The evaluation answered each bundle once. The model is not
  deterministic, and a rerun could score differently.
- **Small and synthetic.** 12 bundles from our own shop, with our own ground truth. Eval v1
  ran on Flash-Lite, not on the Flash model the demo uses.
- **Audit chain has no key.** The audit log is a SHA-256 hash chain without a secret. It
  shows accidental edits, but someone with full database access can rewrite rows and
  rebuild the chain.
- **Known weak spots:** network delay is blamed on the caller; memory exhaustion reads as
  pod failure; a harmless change near the incident can be blamed.
- **Measured failures on 2026-12-10** ([docs/eval/r3-2026-12-10.md](docs/eval/r3-2026-12-10.md)):
  `/api/health` always reported the Gemini circuit breaker as "closed", the UI's degraded
  banner did not show its reason, and verified citation chips were green, text included. All
  three have changed since. Checked in the code and its tests on 2026-12-24; the live test of
  2026-12-10 was not repeated:
  - The banner shows the backend's reason. Without a reason it still says "ranking below is
    rule-based only", but the UI does not show that ranking.
  - A verified chip is green only in its border and check icon; the ID is in the normal text
    colour. The check behind it is a fixed rule, not the model.
  - `/api/health` shows the worker's own breaker state, which the worker reports every 15 s,
    or "unknown" without a recent report. Forced test failures (`RT_GEMINI_FAULT`) use a
    separate breaker that it does not show.
- **Metrics can miss the last seconds of a live window.** Metric series and error counts
  stop at the window's last whole minute. Error log lines and changes are read to the exact
  second, and trace searches end 15 seconds earlier (`backend/app/telemetry/collect.py`).
- **Redaction has gaps:** a password logged without a recognisable key or URL around it
  is not removed ([docs/security.md](docs/security.md)).

## Setup from a fresh clone

Tested on Ubuntu 24.04 under WSL2 on a Windows PC with 24 GB of RAM (16 GB given to WSL).

### 1. Machine

On Windows, in PowerShell as Administrator:

```powershell
Set-ExecutionPolicy -Scope Process Bypass -Force
.\scripts\setup-windows.ps1
```

This installs WSL2 with Ubuntu 24.04, Docker Desktop and Git, and writes `.wslconfig`.
Start Docker Desktop and turn on WSL integration for Ubuntu-24.04. Then, inside Ubuntu
(keep the repo in the Linux filesystem, not under `/mnt/c`):

```bash
git clone https://github.com/Sushruth18/roottrace.git && cd roottrace
make bootstrap     # kind, kubectl, helm, node, python tools, gh, gitleaks
make tools         # every line should show a version
make hooks         # gitleaks pre-commit hook
```

On Linux or macOS, skip the PowerShell step and install the tools that `make tools` checks.

### 2. Secrets

```bash
cp .env.example .env
```

In `.env`, set `GEMINI_API_KEY`, and set `RT_APPROVAL_HMAC_KEY` and `RT_SESSION_SECRET` to
long random values (at least 32 bytes). The API and the worker must share the approval key:
if it is unset, the API makes up a random one for its own process and the executor refuses
to run any approved action. `.env`, `secrets/` and kubeconfigs are git-ignored, and
gitleaks blocks commits that contain keys.

### 3. Cluster, shop and telemetry

```bash
make cluster-up           # kind cluster "roottrace" and the namespaces
make obs-up               # Collector, Prometheus, Loki, Jaeger
make shop-up              # ShopLite (ns shop) and the load generator (ns loadgen)
make rbac-up rbac-check   # reader and executor identities, can-i matrix
make chaos-mesh-install   # Chaos Mesh, for the network-delay fault
```

### 4. Hypocenter backend (one terminal each for the last three)

```bash
make rt-db rt-migrate rt-seed
make rt-api               # API on 127.0.0.1:8000
make rt-worker            # jobs: alert polling, investigations, the executor (3 threads; CONCURRENCY=n)
make rt-watcher           # change watcher
```

### 5. UI

```bash
cd frontend
cp .env.example .env.local   # then set VITE_USE_MOCKS=false to use the real API
npm install
npm run dev               # http://localhost:5173
```

### 6. Check and run a test incident

```bash
make check                # one health table for cluster, shop, stores and API
make console              # ShopLite console on http://127.0.0.1:8090 (buttons for each fault)
```

Or from the command line, a bad payment release:

```bash
uv run chaos/inject.py run --scenario S7 --target payment --baseline 3m --observe 5m --recover 2m
```

### Without a cluster: replay a frozen bundle

```bash
make rt-db rt-migrate rt-seed
RT_TELEMETRY_SOURCE=bundle:r-20261204-001 make rt-api
RT_TELEMETRY_SOURCE=bundle:r-20261204-001 RT_AUTO_INVESTIGATE=true make rt-worker
cd frontend && VITE_USE_MOCKS=false npm run dev
```

The worker replays the bundle's alerts, opens an incident and investigates it. This still
needs Docker for the Postgres container and a Gemini key. With `VITE_USE_MOCKS=true` (the
default) the UI runs on its mock data in `frontend/src/mocks/`, without the backend.

### Tests

```bash
make rt-test          # backend (needs roottrace-pg)
make telemetry-test   # telemetry clients
make executor-test    # executor
make chaos-test       # injector and scenarios
make console-test     # ShopLite console
make shoplite-test    # ShopLite
cd frontend && npm test   # Vitest, then the node:test files
```

## Repository layout

```
apps/shoplite/    the test shop: six FastAPI services and Postgres
backend/          Hypocenter API, worker, change watcher, executor (one codebase)
frontend/         React + Vite + TypeScript UI
contracts/        JSON schemas shared by backend, frontend and eval
deploy/           kind config, namespaces, shop, observability, RBAC, Chaos Mesh values
chaos/            fault injector, scenarios, batches, ShopLite console
eval/             harness, baseline, scorer, frozen bundles, sealed ground truth, reports
docs/             design notes, evaluation reports, runbooks
scripts/          machine setup, tool checks, helpers
```

Who built what: [CONTRIBUTIONS.md](CONTRIBUTIONS.md). Licence: [MIT](LICENSE).
