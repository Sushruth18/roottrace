# RootTrace — conventions for Claude Code and Antigravity

Read this first; it saves rediscovering the repo every session. Plan before editing.

RootTrace turns a Kubernetes alert storm into one incident with a ranked, cited,
verified root cause and a human-gated remediation. Code Red 2026, PS-02.
Hackathon prototype: never describe it as autonomous or production-ready.

## Folder ownership (see .github/CODEOWNERS)
| Owner | Area | Folders |
|---|---|---|
| SK | cluster, faults, executor, demo PC | `deploy/` `chaos/` `scripts/` `backend/app/telemetry/` `backend/app/ingest/change_watcher.py` `backend/executor/` `Makefile` |
| TG | AI and evaluation | `backend/app/ai/` `backend/app/rca/` `eval/` |
| MS | backend API, ShopLite | `apps/shoplite/` rest of `backend/` |
| SU | frontend, demo | `frontend/` slides, demo script |
| TG + MS | contracts | `contracts/` (changes need both) |

Do not edit outside your area without the owner on the PR.

## Contracts (source of truth: `contracts/schemas/`)
- `EvidenceItem` — stable IDs `E-<type>-NNN` (M metric, L log cluster, T trace, K k8s event, C change, V version split).
- `InvestigationResult` — Gemini output schema (blueprint Phase 5). Services and categories are enums.
- Bundle — `{run_id, window, alerts[], prometheus{}, loki{}, jaeger{traces[],dependencies[]}, k8s{events[],pods[],replicasets[]}, changes[]}`, gzip JSON in `eval/bundles/<run_id>.json.gz`.
- Frontend mocks in `contracts/mocks/` are generated from the same schemas.

Services: gateway, auth, catalog, order, payment, inventory, postgres.
Namespaces: `shop` (app), `observability` (telemetry), `chaos-testing` (Chaos Mesh objects; reader identity cannot see it).

## Hard rules
- No secrets in git, logs, screenshots or recordings. `.env` and `secrets/` are ignored; gitleaks runs on every commit.
- Model IDs come from config (`RT_MODEL_INVESTIGATE`, `RT_MODEL_LIGHT`), never hard-coded.
- Only `backend/app/ai/gemini_client.py` imports the Google GenAI SDK. SDK retries off; ours are bounded (3 attempts).
- Only `backend/executor/` may write to Kubernetes, and only with a valid HMAC approval token bound to the action hash.
- The investigator reads telemetry only through the `TelemetrySource` seam (`backend/app/telemetry/bundle.py`): live or frozen bundle, same code path.
- Ground truth (`eval/ground_truth/`) is never read by RootTrace or any system under test; only `eval/score.py` reads it.
- No scenario, fault or chaos words in pod labels, log lines or anything RootTrace can query.
- ShopLite code and logs must never contain the words fault, chaos, scenario, inject, canary or ground truth (make shoplite-leak checks the logs)
- Nothing AI-written is shown as green/"resolved".

## Commands
```
make tools          # check required tools
make cluster-up     # kind cluster "roottrace" + namespaces
make cluster-status # nodes, namespaces, host ports
make mem            # RAM used by the kind node
make scan           # gitleaks over full history
make up / down      # full stack (grows as pieces land)
make shoplite-db    # apply ShopLite schema and seed to the local Postgres (shoplite-pg)
make shoplite-up    # run the six ShopLite services in the foreground (Ctrl+C stops)
make shoplite-test  # ShopLite unit tests
make shoplite-smoke # end-to-end requests through the ShopLite gateway (services must be up)
make shoplite-leak  # check ShopLite service logs for banned words
```
Host ports: gateway 8080, Prometheus 9090, Loki 3100, Jaeger 16686, UI 5173.
Local ShopLite ports: 8101-8106 (gateway, auth, catalog, order, payment, inventory).

## Git
- `main` is protected and always runnable. Branches: `feat/<area>-<thing>`. One reviewer per PR. Merge by end of session.
- Tags: `c0`, `c1`, `c2`, `round2`, `finale-ready`.
- Conventional-ish messages: `feat(chaos): S7 inject + ground truth`.
- Agents never run `git commit`, `git push` or open PRs. They edit files only; the developer reads the diff, runs the tests, then commits and pushes under their own name. Do not approve any agent prompt that asks to commit or push.
- Agents never run `git commit`, `git push` or open PRs. They edit files only; the developer reads the diff, runs the tests, then commits and pushes under their own name. Do not approve any agent prompt that asks to commit or push.
- Agents never run `git commit`, `git push` or open PRs. They edit files only; the developer reads the diff, runs the tests, then commits and pushes under their own name. Do not approve any agent prompt that asks to commit or push.
