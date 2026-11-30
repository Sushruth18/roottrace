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

# ---------------------------------------------------------------- full stack (grows day by day)
up: cluster-up ## Everything for the demo. Today: cluster only. Adds ShopLite, telemetry, Chaos Mesh, RBAC, RootTrace as they land
	@echo "make up: cluster ready. Still to add here: images (Dec 2), observability (Dec 1), rbac (Dec 3), chaos-mesh (Dec 5), compose."

check: tools cluster-status ## Health of tools and cluster (later also: telemetry, RootTrace, one Gemini call)

down: cluster-down ## Tear everything down
