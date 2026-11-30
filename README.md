# RootTrace

**Alert storm in, cited root cause out — and a human holds the keys.**

RootTrace groups a Kubernetes alert storm into one incident, names the most likely origin
service and fault category, cites every claim to a metric, log cluster, trace, Kubernetes
event or change, and requires a human to confirm the diagnosis and approve any action.

> Status: hackathon prototype for Code Red 2026 (PS-02). Not autonomous, not production-ready.

## Repository layout
```
contracts/        JSON schemas shared by backend, frontend and eval (+ generated mocks)
apps/shoplite/    7-service FastAPI shop used as the system under investigation
deploy/           kind config, namespaces, shop / observability / rbac manifests
chaos/            inject.py, scenarios/*.yaml, Chaos Mesh manifests
backend/          FastAPI api + worker + executor (one codebase)
frontend/         React + Vite + TypeScript UI
eval/             harness, baselines, scorer, frozen bundles, sealed ground truth, reports
docs/             architecture, security, evaluation, demo script, model checks
scripts/          machine setup, tool checks, helper scripts
```

## Setup

### Demo PC (Windows, 24 GB) — full stack
1. **Windows side**, in PowerShell *as Administrator*:
   ```powershell
   Set-ExecutionPolicy -Scope Process Bypass -Force
   .\scripts\setup-windows.ps1
   ```
   Installs WSL2 + Ubuntu 24.04, Docker Desktop and Git, and writes `.wslconfig`
   (`memory=16GB`). Reboot if it asks, then run it once more.
2. Start **Docker Desktop**. Settings → General → *Use the WSL 2 based engine* on;
   Resources → WSL integration → *Ubuntu-24.04* on.
3. **Inside Ubuntu** (keep the repo in the Linux filesystem, not `/mnt/c`):
   ```bash
   mkdir -p ~/code && cd ~/code && unzip /mnt/c/Users/<you>/Downloads/roottrace-scaffold.zip
   cd roottrace
   bash scripts/bootstrap-wsl.sh     # kind, kubectl, helm, node, python tools, gh, gitleaks
   make tools                        # every line should show a version
   make init                         # git init, gitleaks hook, first commit
   make github                       # gh login (browser) + create private repo + push
   make cluster-up                   # kind cluster "roottrace" + namespaces
   ```

### Laptops without Docker (MS, SU, TG) — replay mode
```bash
git clone https://github.com/<owner>/roottrace && cd roottrace
pre-commit install        # pip install pre-commit first if needed
```
Python 3.12 and Node 22 LTS are enough. The API reads frozen bundles from `eval/bundles/`
via `RT_TELEMETRY_SOURCE=bundle:<run_id>`; no cluster needed.

### Secrets
`cp .env.example .env` and add `GEMINI_API_KEY`. `.env`, `secrets/` and kubeconfigs are
git-ignored and gitleaks blocks commits containing keys. Never show them on screen.

## After the repo exists on GitHub
- Add TG, MS, SU as collaborators, then fill CODEOWNERS: `make codeowners SK=.. TG=.. MS=.. SU=..`
- Protect `main`: Settings → Branches → add rule for `main` → require a pull request with 1 approval,
  require review from Code Owners, require the `gitleaks` check, block force pushes.

## Gemini usage map
| Feature | Module | Model (env var) | Calls per investigation |
|---|---|---|---|
| Hypothesis ranking with citations | `backend/app/ai/investigator.py` | `RT_MODEL_INVESTIGATE` | 1 (+1 follow-up max) |
| Evaluation runs (RT and B1) | `eval/run_eval.py` | `RT_MODEL_LIGHT` | 1–2 |

*(filled in as features land)*
