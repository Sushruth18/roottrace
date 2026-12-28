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

TG rule: the investigator and rca/ never read eval_* tables or eval/ground_truth; the scorer fills eval_runs.scenario_id only after answers are stored.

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

## Design System
- Read `frontend/DESIGN.md` before any UI work; ask before departing from it. Preview: `docs/design/control-room-preview.html`.
- Tokens only (`--rt-*` or the shadcn variables), never raw hex in components.
- Green only as DESIGN.md defines it: verified by a machine check or by remediation, never for AI-written text.
- Light and dark only, light by default; dark is opt-in via the theme switch. There is no System option.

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
make shoplite-images # build shoplite:<service>-<version> images (LOAD=1 imports them into kind)
make shoplite-load  # Locust against the gateway (DURATION=60, HOST=http://localhost:8101)
make shop-up        # build+load images, deploy ShopLite (ns shop) and Locust (ns loadgen) to kind; idempotent
make shop-down      # remove workloads, keep DB data and Secret; PURGE=1 removes those too; namespaces stay
make shop-status    # pods with image, commit annotation, restarts
scripts/release_from_shop_repo.sh <service> <tag>   # release from a ../shoplite tag (--build-only: build + load)
scripts/setup_discounts.sh   # product discounts before the S9 demo; safe to rerun (resets them)
scripts/reset_demo.sh        # release inventory-1.7.0, reset discounts, wait for quiet, print the next safe release time
scripts/check_code_demo.sh   # read-only PASS/FAIL for the code demo (export RT_CODE_TEST_IMAGE)
scripts/repair_data.sh       # list products with an empty discount; --apply sets them to 0
make loadgen-stop   # scale the load generator to 0 (loadgen-start: back to 1)
uv run chaos/inject.py run --scenario S7 --target payment --baseline 3m --observe 5m --recover 2m
uv run chaos/inject.py run --scenario S6 --target order --baseline 3m --observe 5m --recover 2m
#   add --capture for a bundle (eval/bundles/ or .local/bundles/); --set payment_timeout_ms=30 (S6)
cd backend && uv run python -m app.telemetry.capture --run-id <id> --out eval/bundles/<id>.json.gz  # while the alerts fire
cd backend && uv run python -m app.telemetry.leakscan eval/bundles/<id>.json.gz
make rt-db          # RootTrace Postgres (container roottrace-pg, 127.0.0.1:5434); fills RT_DATABASE_URL in .env
make rt-db-stop     # stop it (data kept)
make rt-migrate     # alembic upgrade head (backend/)
make rt-seed        # seed the services table (alert grouping needs it); safe to rerun
make rt-api         # RootTrace API on 127.0.0.1:8000 (what the Vite proxy expects)
make rt-worker      # job worker, three threads; CONCURRENCY=1 for one
make rt-watcher     # change watcher: change_events + k8s platform alerts (reader kubeconfig; docs/change-watcher.md)
uv run scripts/record_prom_alerts.py --seconds 660 --out alerts.json  # record Prometheus alert replies
make rt-test        # backend tests (throwaway database on roottrace-pg) plus the app/ai tests
make rt-pack        # offline: build the evidence pack from the S7-shaped test input, print tokens and IDs
make ai-smoke       # ONE Gemini call (ROLE=light|investigate) on the live pack fixture; logged to .cache/llm_calls.jsonl
RT_DEV_FIXTURES=true make rt-dev-investigation INCIDENT=INC-0001  # dev-only: load a fixture InvestigationResult
make rbac-up        # roottrace-reader + roottrace-executor (ns shop) and their 24 h kubeconfigs in secrets/
make rbac-check     # kubectl auth can-i matrix vs expected; writes docs/can-i-matrix.md, exit 1 on mismatch
make rbac-tokens    # regenerate the 24 h tokens (secrets/roottrace-*.kubeconfig)
make telemetry-test # app/telemetry tests (live-marked ones skip when the stores are unreachable)
make telemetry-probe MINUTES=10  # per-source health + summary via the TelemetrySource seam (--record/--source: see app/telemetry/README.md)
```
Host ports: gateway 8080, Prometheus 9090, Loki 3100, Jaeger 16686, UI 5173.
Local ShopLite ports: 8101-8106 (gateway, auth, catalog, order, payment, inventory).

## Git
- `main` must always run. Work on a branch `feat/<area>-<thing>`, check it works (tests, smoke), then merge it to `main` yourself; no approval needed. Never force-push `main`. Merge by end of session.
- Tags: `c0`, `c1`, `c2`, `round2`, `finale-ready`.
- Conventional-ish messages: `feat(chaos): S7 inject + ground truth`.
- Agents never run `git commit`, `git push` or open PRs. They edit files only; the developer reads the diff, runs the tests, then commits and pushes under their own name. Do not approve any agent prompt that asks to commit or push.

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues on `Sushruth18/roottrace` (use the `gh` CLI). See `docs/agents/issue-tracker.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root, created only when a term or decision is first settled. See `docs/agents/domain.md`.
