# Contributions

Hypocenter (code name RootTrace) was built by a team of four for Code Red 2026, PS-02, as a
hackathon prototype. This file says what we wrote ourselves, who owns and wrote which parts,
and which open-source tools we use.

## Who owns what

From [.github/CODEOWNERS](.github/CODEOWNERS). Owners review changes in their area.

| Initials | Name | Git author names | GitHub handle | Area |
|---|---|---|---|---|
| SK | Sushruth Kumar M B | Sushruth, Sushruth Kumar M B | @Sushruth18 | `deploy/`, `chaos/`, `scripts/`, `backend/app/telemetry/`, `backend/app/ingest/change_watcher.py`, `backend/executor/`, `Makefile` |
| TG | Tejas P Gowda | Tejas P Gowda | @Teju09-glitch | `backend/app/ai/`, `backend/app/rca/`, `eval/` |
| MS | Mrudula Shivaraju | Mrudula S, Mrudula Shivaraju | @mrudu0510 | `apps/shoplite/`, the rest of `backend/` |
| SU | Suraj Udupa | Suraj Udupa | @surajudupa28-coder | `frontend/`, `docs/demo-script.md` |
| TG and MS | | | | `contracts/` (changes need both) |

Anything not listed is reviewed by TG and MS. `docs/demo-script.md` is named in CODEOWNERS
but is not in the repo yet.

Two of us committed under two git names each: Sushruth and Sushruth Kumar M B are one person,
and so are Mrudula S and Mrudula Shivaraju.

## Who wrote what

Counted with `git shortlog -sn --no-merges de0ac35`: every commit up to `de0ac35` (2026-12-24,
branch `feat/frontend-street-theme`), by git author name, without merge commits. That is 112
commits: Sushruth 76 under both names, Tejas 23, Suraj 9, Mrudula 4 under both names.
Ownership and authorship differ in places: for example, the evidence pack builder is in TG's
area but was first committed by Sushruth.

| Git author | Commits | What the commits cover |
|---|---|---|
| Sushruth | 73 | Repo scaffold; ShopLite OpenTelemetry, payment 1.5.0 and images; kind deployment; observability stack and alert rules; backend scaffold (schema, Alembic, job loop); alert intake and grouping; change watcher; telemetry clients and the `TelemetrySource` seam; RBAC roles and the can-i matrix; first evidence pack builder; fault scenarios S1, S3, S4, S6, S7 and controls C1, C2; the batch driver and the eval bundles; executor (dry run, rollback, verification, approval v2 and fencing); demo alert profile and `make check`; ShopLite console; audit log endpoint; the Control room design system and the frontend work from 2026-12-15 on, including the Hypocenter rename, the landing page and the street look; the eval v2 recordings; the README and project docs |
| Sushruth Kumar M B | 3 | ShopLite core services, local runner, smoke test and leak audit (#1); UI visual polish (#11); agent skills config (#12) |
| Tejas P Gowda | 23 | `InvestigationResult` schema; the first Vite/React shell; Gemini client (bounded retries, breaker, rate limit, daily cap); redactor and canary secrets; rule-based candidate scoring (`rca/`); verifier V1 to V6, confidence and the investigator; prompt tuning; the evaluation harness, baseline B1, scorer and report; eval v1 results, M13 canary test and R3 robustness test; Q&A fact sheets |
| Suraj Udupa | 9 | Frontend from 2026-12-02 to 2026-12-12: typed mocks and query hooks, inbox, investigation workspace and evidence drawer, uncertainty panel, considered changes, review bar, service map, live API adapter and step tracker, actions tab, audit log explorer, signals and timeline tabs, evaluation page, degraded-reason banner |
| Mrudula Shivaraju | 3 | Investigations API (start, re-run, full result, step stream, evidence and LLM-call endpoints); hypothesis review endpoint; integration readiness fields |
| Mrudula S | 1 | Action policy and approval tokens (#8) |

## What we built ourselves

All of the following is our own code:

- **ShopLite** (`apps/shoplite/`): the test shop. Six FastAPI services (gateway, auth,
  catalog, order, payment, inventory) and a Postgres schema with seed data, a Locust load
  profile, and the deliberately faulty payment release 1.5.0.
- **Fault injection** (`chaos/`): the injector, the scenario files, the unattended batch
  driver, and the ShopLite console used to start faults during a demo.
- **Cluster and telemetry setup** (`deploy/`): kind config, namespaces, manifests for the
  shop, the observability stack, RBAC identities and Chaos Mesh values; alert rules and the
  demo alert profile.
- **Backend** (`backend/`): API, worker and job loop, alert intake and grouping, change
  watcher, telemetry clients and frozen-bundle replay, rule-based scoring (`rca/`), the
  evidence pack, redaction, the Gemini client, the verifier and confidence, the
  investigator, the review and approval flow, the action policy, the executor, the audit
  log.
- **Frontend** (`frontend/`): the Control room UI and the landing page.
- **Contracts** (`contracts/`): JSON schemas shared by backend, frontend and evaluation.
- **Evaluation** (`eval/`): the harness, the raw-log baseline, the scorer, frozen bundles,
  sealed ground truth and reports.

## Open-source tools we use

| Tool | Used for |
|---|---|
| Kubernetes, [kind](https://kind.sigs.k8s.io/) | The local cluster that runs ShopLite and the telemetry stack |
| Helm | Installing Chaos Mesh |
| [OpenTelemetry](https://opentelemetry.io/) SDK and Collector | ShopLite's traces, metrics and logs, and the pipeline to the stores |
| Prometheus | Metrics and alert rules |
| Grafana Loki | Logs |
| Jaeger | Traces and the service dependency graph |
| Chaos Mesh | The network-delay fault (S4) |
| PostgreSQL | ShopLite's database and Hypocenter's database |
| Locust | Steady load on the shop |
| FastAPI, Uvicorn, Pydantic, pydantic-settings | ShopLite services, Hypocenter API, ShopLite console |
| SQLAlchemy, Alembic, psycopg | Hypocenter's database access and migrations |
| httpx | HTTP calls between ShopLite services and to the telemetry stores |
| PyYAML, python-dotenv | Scenario and config files; reading `.env` |
| google-genai | The Gemini API (imported only in `backend/app/ai/gemini_client.py`) |
| pytest, jsonschema, respx, Ruff | Python tests, schema checks, HTTP mocking, linting |
| uv | Python environments and running scripts |
| React, React Router, TanStack Query | The UI, its routes and its API data |
| Vite, TypeScript | UI build and type checks |
| Tailwind CSS, shadcn/ui, Radix UI, lucide-react, sonner, tw-animate-css | UI styling, components, icons, toasts and animations |
| Vitest, Testing Library, jsdom, ESLint | UI tests and linting |
| json-schema-to-typescript | TypeScript types generated from `contracts/schemas/` |
| Archivo and JetBrains Mono (SIL Open Font License, via Fontsource) | The UI's typefaces, also served by the ShopLite console |
| gitleaks, pre-commit | Blocking commits that contain secrets |

Gemini itself is a Google service, not open source; we call it through the API.

This repository is under the [MIT licence](LICENSE).
