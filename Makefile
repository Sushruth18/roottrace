# RootTrace — run from WSL2 Ubuntu (demo PC) or any Linux/macOS shell.
# `make` with no target lists everything.

SHELL        := /usr/bin/env bash
CLUSTER      ?= roottrace
KIND_CONFIG  ?= deploy/kind-config.yaml
KUBECTX      := kind-$(CLUSTER)
REPO         ?= roottrace
VISIBILITY   ?= private

.DEFAULT_GOAL := help
.PHONY: help bootstrap tools hooks scan init github codeowners \
        cluster-up cluster-down cluster-status mem up down check

help: ## List targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

# ---------------------------------------------------------------- machine setup
bootstrap: ## Install all Linux-side tools (kind, kubectl, helm, node, gh, gitleaks, ...)
	bash scripts/bootstrap-wsl.sh

tools: ## Check every required tool and print versions
	@bash scripts/check_tools.sh

# ---------------------------------------------------------------- repo hygiene
hooks: ## Install the gitleaks pre-commit hook in this clone
	pre-commit install
	@echo "pre-commit hooks installed (gitleaks runs on every commit)"

scan: ## gitleaks over the full git history (submission checklist item)
	gitleaks git . --config .gitleaks.toml --redact --verbose

init: ## First-time: git init, hooks, secret scan, first commit
	@if [ ! -d .git ]; then git init -b main; fi
	@chmod +x scripts/*.sh
	$(MAKE) hooks
	git add -A
	pre-commit run --all-files || (git add -A && pre-commit run --all-files)
	gitleaks dir . --config .gitleaks.toml --redact
	@if git rev-parse --verify HEAD >/dev/null 2>&1; then echo "repo already has commits"; \
	 else git commit -m "chore: scaffold RootTrace repo (structure, CODEOWNERS, gitleaks, kind config)"; fi

github: ## Create the GitHub repo and push main: make github [OWNER=org] [REPO=roottrace]
	@gh auth status >/dev/null 2>&1 || gh auth login --git-protocol https --web
	gh repo create $(if $(OWNER),$(OWNER)/)$(REPO) --$(VISIBILITY) --source . --remote origin --push \
	  --description "RootTrace: cited root-cause analysis for Kubernetes alert storms (Code Red 2026, PS-02)"
	@echo "Next: add teammates (gh repo edit / Settings > Collaborators) and protect main (see README)."

codeowners: ## Fill CODEOWNERS: make codeowners SK=user TG=user MS=user SU=user
	@test -n "$(SK)" -a -n "$(TG)" -a -n "$(MS)" -a -n "$(SU)" || { echo "usage: make codeowners SK=.. TG=.. MS=.. SU=.."; exit 1; }
	sed -i -e 's/@SK_GITHUB/@$(SK)/g' -e 's/@TG_GITHUB/@$(TG)/g' \
	       -e 's/@MS_GITHUB/@$(MS)/g' -e 's/@SU_GITHUB/@$(SU)/g' .github/CODEOWNERS
	@grep -c '@' .github/CODEOWNERS >/dev/null && echo "CODEOWNERS updated"

# ---------------------------------------------------------------- kind cluster
cluster-up: ## Create the kind cluster from deploy/kind-config.yaml and the namespaces
	@docker info >/dev/null 2>&1 || { echo "Docker is not running (start Docker Desktop)"; exit 1; }
	@if kind get clusters 2>/dev/null | grep -qx '$(CLUSTER)'; then echo "cluster $(CLUSTER) already exists"; \
	 else kind create cluster --config $(KIND_CONFIG) --wait 120s; fi
	kubectl --context $(KUBECTX) apply -f deploy/namespaces.yaml
	kubectl --context $(KUBECTX) wait --for=condition=Ready node --all --timeout=120s
	@$(MAKE) --no-print-directory cluster-status

cluster-status: ## Nodes, namespaces and host port mappings
	@kubectl --context $(KUBECTX) get nodes -o wide
	@kubectl --context $(KUBECTX) get ns shop observability chaos-testing
	@echo "Host ports -> NodePorts:"; docker port $(CLUSTER)-control-plane | grep -E '^30(080|090|100|686)'

mem: ## RAM used by the kind node right now (roadmap: measure on Dec 3)
	@docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}' $(CLUSTER)-control-plane
	@docker info --format '{{.MemTotal}}' | awk '{printf "Docker engine total: %.1f GB\n", $$1/1024/1024/1024}'

cluster-down: ## Delete the kind cluster
	kind delete cluster --name $(CLUSTER)

# ---------------------------------------------------------------- ShopLite as local processes
SHOPLITE_PG  ?= shoplite-pg
.PHONY: shoplite-db shoplite-up shoplite-test shoplite-smoke shoplite-leak

shoplite-db: ## Apply ShopLite schema and seed to the local Postgres (container shoplite-pg)
	@test "$$(docker inspect -f '{{.State.Running}}' $(SHOPLITE_PG) 2>/dev/null)" = true \
	  || { echo "container $(SHOPLITE_PG) is not running (try: docker start $(SHOPLITE_PG))"; exit 1; }
	@PGPASSWORD="$$(docker exec $(SHOPLITE_PG) printenv POSTGRES_PASSWORD)" \
	  uv run --project apps/shoplite python apps/shoplite/scripts/db_apply.py

shoplite-up: ## Run the six ShopLite services in the foreground (Ctrl+C stops them)
	cd apps/shoplite && exec uv run python scripts/run_local.py

shoplite-test: ## ShopLite unit tests
	uv run --project apps/shoplite pytest apps/shoplite/tests -q

shoplite-smoke: ## End-to-end requests through the running ShopLite gateway
	@bash scripts/smoke_shoplite.sh

shoplite-leak: ## Search ShopLite service logs for words RootTrace must never see
	@bash scripts/leak_audit.sh apps/shoplite/.local/logs

# ShopLite images and load (Dec 1)
DURATION     ?= 60
.PHONY: shoplite-images shoplite-load

shoplite-images: ## Build the ShopLite images, shoplite:<service>-<version>: make shoplite-images [LOAD=1 to import into kind]
	@bash scripts/build_images.sh $(if $(LOAD),--load)

shoplite-load: ## Locust against the gateway for DURATION seconds (default 60); HOST=... to point elsewhere
	@bash scripts/run_loadgen.sh $(DURATION)

# ---------------------------------------------------------------- observability (OTel Collector, Prometheus, Loki, Jaeger)
OBS_DIR      ?= deploy/observability
OBS_NS       := observability
MODE         ?= ok
.PHONY: obs-up obs-down obs-status obs-smoke obs-smoke-down

obs-up: ## Deploy Collector, Prometheus, Loki and Jaeger into the observability namespace
	kubectl --context $(KUBECTX) apply -k $(OBS_DIR)
	kubectl --context $(KUBECTX) -n $(OBS_NS) rollout status ds/otel-collector --timeout=180s
	kubectl --context $(KUBECTX) -n $(OBS_NS) rollout status deploy/prometheus deploy/loki deploy/jaeger --timeout=180s
	@$(MAKE) --no-print-directory obs-status

obs-down: ## Remove the observability stack, including its stored data (PVCs); keeps the namespace
	kubectl --context $(KUBECTX) delete -k $(OBS_DIR) --ignore-not-found --wait

obs-status: ## Pods, host endpoints, loaded alert rules and active alerts
	@kubectl --context $(KUBECTX) -n $(OBS_NS) get pods,svc,pvc -o wide
	@echo "Host endpoints:"
	@for u in http://localhost:9090/-/ready http://localhost:3100/ready http://localhost:16686/ ; do \
	  printf '  %-34s %s\n' "$$u" "$$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 $$u)"; done
	@echo "Alert rules loaded:"; curl -s --max-time 5 http://localhost:9090/api/v1/rules \
	  | jq -r '.data.groups[].rules[] | "  \(.name)  for=\(.duration)s  health=\(.health)"'
	@echo "Active alerts:"; curl -s --max-time 5 http://localhost:9090/api/v1/alerts \
	  | jq -r '.data.alerts[] | "  \(.labels.alertname) service_name=\(.labels.service_name) \(.state) since \(.activeAt)"' ; true

obs-smoke: ## Stand-in service: make obs-smoke [MODE=ok|error|slow] (round trip, or drive until the alert fires)
	@KUBECTX=$(KUBECTX) CLUSTER=$(CLUSTER) bash $(OBS_DIR)/smoke/run.sh $(MODE)

SERVICE      ?= obs-smoke
.PHONY: obs-queries
obs-queries: ## Run every query in deploy/observability/queries.yaml: make obs-queries [SERVICE=obs-smoke]
	uv run --no-project --with pyyaml python $(OBS_DIR)/check_queries.py --service $(SERVICE)

obs-smoke-down: ## Delete the stand-in namespace and its image from the kind node
	kubectl --context $(KUBECTX) delete namespace obs-smoke --ignore-not-found --wait
	-docker exec $(CLUSTER)-control-plane crictl rmi docker.io/library/roottrace-obs-smoke:0.1.0

# ---------------------------------------------------------------- full stack (grows day by day)
up: cluster-up ## Everything for the demo. Today: cluster only. Adds ShopLite, telemetry, Chaos Mesh, RBAC, RootTrace as they land
	@echo "make up: cluster ready. Still to add here: images (Dec 2), observability (Dec 1), rbac (Dec 3), chaos-mesh (Dec 5), compose."

check: ## One read-only health table (cluster, shop, stores, RootTrace, alert profile); exit 0 only if all required rows are OK
	@uv run scripts/check.py

down: cluster-down ## Tear everything down

# ---------------------------------------------------------------- ShopLite and load generator on kind (Dec 2)
.PHONY: shop-up shop-down shop-status loadgen-stop loadgen-start

shop-up: ## Build and load images, deploy ShopLite (ns shop) and the load generator (ns loadgen); idempotent
	@bash scripts/shop_up.sh

shop-down: ## Remove ShopLite and the load generator; keeps Postgres data and the DB Secret (PURGE=1 removes them too)
	@PURGE=$(PURGE) bash scripts/shop_down.sh

shop-status: ## ShopLite pods: image, commit annotation, restarts; and the load generator pod
	@kubectl --context $(KUBECTX) -n shop get pods -o custom-columns='POD:.metadata.name,READY:.status.containerStatuses[0].ready,RESTARTS:.status.containerStatuses[0].restartCount,IMAGE:.spec.containers[0].image,COMMIT:.metadata.annotations.roottrace\.io/commit'
	@kubectl --context $(KUBECTX) -n loadgen get pods

loadgen-stop: ## Stop the load generator (scale to 0)
	@test "$$(kubectl config current-context)" = $(KUBECTX) || { echo "current context is not $(KUBECTX)"; exit 1; }
	kubectl --context $(KUBECTX) -n loadgen scale deploy/loadgen --replicas=0

loadgen-start: ## Start the load generator (scale to 1)
	@test "$$(kubectl config current-context)" = $(KUBECTX) || { echo "current context is not $(KUBECTX)"; exit 1; }
	kubectl --context $(KUBECTX) -n loadgen scale deploy/loadgen --replicas=1

# ---------------------------------------------------------------- RootTrace backend (Dec 2)
CONCURRENCY ?= 3
RT_UV       := cd backend && uv run
.PHONY: rt-db rt-db-stop rt-migrate rt-seed rt-api rt-worker rt-test rt-pack ai-smoke rt-dev-investigation

rt-db: ## Start RootTrace's Postgres (container roottrace-pg, 127.0.0.1:5434); creates or completes .env
	@$(RT_UV) python -m app.db.devdb start

rt-db-stop: ## Stop roottrace-pg (data is kept)
	@$(RT_UV) python -m app.db.devdb stop

rt-migrate: ## Apply database migrations (alembic upgrade head)
	$(RT_UV) alembic upgrade head

rt-seed: ## Seed the services table (alert grouping reads its dependency graph); safe to rerun
	$(RT_UV) python -m app.db.seed

rt-api: ## RootTrace API in the foreground (RT_API_HOST/RT_API_PORT, default 127.0.0.1:8000)
	$(RT_UV) python -m app.main

rt-worker: ## RootTrace job worker in the foreground, three threads: make rt-worker [CONCURRENCY=1]
	$(RT_UV) python -m app.workers --concurrency $(CONCURRENCY)

rt-test: ## RootTrace backend tests (they skip if roottrace-pg is not reachable)
	$(RT_UV) pytest -rs

rt-pack: ## Offline: build the evidence pack from the S7-shaped test input and print tokens, IDs, trimming
	$(RT_UV) python -m app.ai.scripts.show_pack

ROLE ?= light
ai-smoke: ## ONE Gemini call on the live pack via TG's client: make ai-smoke [ROLE=light|investigate] (model from .env)
	$(RT_UV) python -m app.ai.scripts.investigate_live --role $(ROLE) --attempts 1

INCIDENT ?= INC-0001
FIXTURE  ?= app/ai/fixtures/s7_example_answer.json
rt-dev-investigation: ## Dev only (RT_DEV_FIXTURES=true): load a fixture InvestigationResult into INCIDENT
	$(RT_UV) python -m app.investigations.dev_load --incident $(INCIDENT) --from $(FIXTURE)

# ---------------------------------------------------------------- RootTrace RBAC and telemetry clients (Dec 3, SK)
MINUTES ?= 10
.PHONY: rbac-up rbac-check rbac-tokens telemetry-test telemetry-probe

rbac-up: ## Apply deploy/rbac (roottrace-reader, roottrace-executor in ns shop) and write their kubeconfigs to secrets/
	@test "$$(kubectl config current-context)" = $(KUBECTX) || { echo "current context is not $(KUBECTX)"; exit 1; }
	kubectl --context $(KUBECTX) apply -k deploy/rbac
	@bash scripts/make_kubeconfigs.sh

rbac-check: ## kubectl auth can-i matrix for both identities against the expected roles (writes docs/can-i-matrix.md)
	@bash scripts/can_i_matrix.sh

rbac-tokens: ## Regenerate the 24 h tokens in secrets/roottrace-{reader,executor}.kubeconfig
	@bash scripts/make_kubeconfigs.sh

telemetry-test: ## Telemetry client tests (unit; live-marked ones skip when the stores are unreachable)
	$(RT_UV) pytest -rs app/telemetry/tests

telemetry-probe: ## Per-source health and a summary of the last MINUTES (default 10): make telemetry-probe [MINUTES=10]
	$(RT_UV) python -m app.telemetry.probe --minutes $(MINUTES)

# ---------------------------------------------------------------- change watcher (Dec 4, SK)
.PHONY: rt-watcher

rt-watcher: ## Change watcher in the foreground (reader kubeconfig; writes change_events and k8s alerts)
	cd backend && exec uv run python -m app.ingest.change_watcher

# ---------------------------------------------------------------- Chaos Mesh (Dec 5, SK)
.PHONY: chaos-mesh-install chaos-mesh-status

chaos-mesh-install: ## Install or upgrade Chaos Mesh (ns chaos-mesh, deploy/chaos-mesh/values.yaml) and wait until Ready; idempotent
	@bash scripts/chaos_mesh_install.sh

chaos-mesh-status: ## Chaos Mesh release, pods, and experiment objects left in chaos-testing
	@helm --kube-context $(KUBECTX) -n chaos-mesh list
	@kubectl --context $(KUBECTX) -n chaos-mesh get pods -o wide
	@kubectl --context $(KUBECTX) -n chaos-testing get networkchaos 2>/dev/null || true

# ---------------------------------------------------------------- bundle leak checks (Dec 5, SK)
.PHONY: leak-scan-bundles

leak-scan-bundles: ## Check eval/bundles: gitleaks inside the .gz, leakscan, ground-truth grep
	gitleaks dir eval/bundles --config .gitleaks.toml --redact --max-archive-depth 3 --no-banner
	$(RT_UV) python -m app.telemetry.leakscan ../eval/bundles/*.json.gz
	bash scripts/leak_grep_bundles.sh eval/bundles

# ---------------------------------------------------------------- injector (Dec 5, SK)
.PHONY: chaos-test shop-mem

SHOP_MEM_JQ := .pods[] | select(.podRef.namespace=="shop") | .containers[] as $$c | "\(.podRef.name)  \($$c.memory.workingSetBytes/1048576|floor) MiB working set  \($$c.memory.rssBytes/1048576|floor) MiB rss"

chaos-test: ## chaos/ tests (inject.py, scenarios, the deploy/shop facts S1/S3 rely on); no cluster
	cd chaos && uv run --no-project --with pytest --with pyyaml pytest -q tests

shop-mem: ## Memory per shop container from the kubelet, read only (Prometheus has none): make shop-mem [WATCH=5]
	@while true; do \
	  kubectl --context $(KUBECTX) get --raw /api/v1/nodes/$(CLUSTER)-control-plane/proxy/stats/summary | jq -r '$(SHOP_MEM_JQ)' | sort; \
	  if [ -z "$(WATCH)" ]; then break; fi; echo "-- $$(date -u +%T)"; sleep $(WATCH); \
	done

# ---------------------------------------------------------------- unattended batch (Dec 6, SK)
.PHONY: batch-core batch-core-dry

BATCH_PLAN ?= chaos/batches/core.yaml
BATCH_SEL   = $(if $(ONLY),--only $(ONLY)) $(if $(START_AT),--start-at $(START_AT))

batch-core: ## Core eval batch, unattended and resumable (log: .local/batch/); [ONLY=k1,k2] [START_AT=k]
	uv run chaos/batch.py --plan $(BATCH_PLAN) $(BATCH_SEL)

batch-core-dry: ## Core batch: plan, expected timeline, one preflight pass; changes nothing (exit 1 if a check fails)
	uv run chaos/batch.py --plan $(BATCH_PLAN) --dry-run $(BATCH_SEL)

# ---------------------------------------------------------------- control runs (Dec 7, SK)
.PHONY: batch-controls batch-controls-dry chaos-capture-test

CONTROLS_PLAN := chaos/batches/controls.yaml

batch-controls: ## C1 then C2, unattended and resumable; needs RootTrace's API (RT_API_URL); [ONLY=..] [START_AT=..]
	uv run chaos/batch.py --plan $(CONTROLS_PLAN) $(BATCH_SEL)

batch-controls-dry: ## Control runs: plan, expected timeline, one preflight pass; changes nothing (exit 1 if a check fails)
	uv run chaos/batch.py --plan $(CONTROLS_PLAN) --dry-run $(BATCH_SEL)

chaos-capture-test: ## Tests of scripts/capture_with_alert.py (backend environment; chaos-test skips them); no cluster
	uv run --project backend pytest -q chaos/tests/test_capture_with_alert.py

# ---------------------------------------------------------------- executor (Dec 7, SK)
.PHONY: executor-dry-run executor-test executor-verify

executor-dry-run: ## Server-side dry run of a rollback, changes nothing: make executor-dry-run DEPLOY=<name>
	@test -n "$(DEPLOY)" || { echo "usage: make executor-dry-run DEPLOY=<name>"; exit 1; }
	$(RT_UV) python -m executor dry-run --deployment "$(DEPLOY)"

executor-test: ## Executor tests (fake API server; the audit-table test skips without roottrace-pg)
	$(RT_UV) pytest -q -rs executor/tests

executor-verify: ## Check for recovery, read-only: make executor-verify DEPLOY=<name> [SINCE=<ISO>] [ARGS="--interval 10 --stable 30 --timeout 120"]
	@test -n "$(DEPLOY)" || { echo "usage: make executor-verify DEPLOY=<name>"; exit 1; }
	$(RT_UV) python -m executor verify --deployment "$(DEPLOY)" $(if $(SINCE),--since "$(SINCE)") $(ARGS)

# ---------------------------------------------------------------- demo alert profile (Dec 8, SK)
.PHONY: demo-profile standard-profile check-demo scripts-test

demo-profile: ## Shorter alert for: durations for the live demo (docs/demo-profile.md); restarts Prometheus; [FORCE=1]
	@uv run scripts/alert_profile.py demo $(if $(FORCE),--force)

standard-profile: ## Back to the standard alert rules (needed for every capture); [FORCE=1]
	@uv run scripts/alert_profile.py standard $(if $(FORCE),--force)

check-demo: ## make check, plus: demo profile active and >= 5 Flash calls left today
	@uv run scripts/check.py --demo

scripts-test: ## scripts/ tests (alert profile switch, health table); no cluster
	uv run --no-project --with pytest --with pyyaml pytest -q scripts/tests

# ---------------------------------------------------------------- ShopLite console (Dec 8, SK)
.PHONY: console console-test

CONSOLE_PORT ?= 8090

console: ## ShopLite console: demo buttons + shop health on http://127.0.0.1:8090 (docs/console.md); log .local/logs/console.log
	@mkdir -p .local/logs
	@echo "ShopLite console on http://127.0.0.1:$(CONSOLE_PORT) (Ctrl+C stops; log .local/logs/console.log)"
	cd chaos && OTEL_SDK_DISABLED=true uv run --no-project --with fastapi --with uvicorn --with pyyaml \
	  python -m console --port $(CONSOLE_PORT) >> ../.local/logs/console.log 2>&1

console-test: ## Console tests (fake inject backend, Prometheus, kubectl, RootTrace API); no cluster, no network
	cd chaos && uv run --no-project --with pytest --with pyyaml --with fastapi --with httpx \
	  pytest -q -p no:warnings tests/test_console.py
