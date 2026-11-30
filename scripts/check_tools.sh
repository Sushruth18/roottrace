#!/usr/bin/env bash
# Prints the version of every tool the demo PC needs and exits non-zero if any is missing.
# Usage: make tools   (or bash scripts/check_tools.sh)
set -uo pipefail

missing=0
row() { printf '  %-10s %s\n' "$1" "$2"; }
check() {
  local name="$1"; shift
  if command -v "$name" >/dev/null 2>&1; then
    row "$name" "$("$@" 2>&1 | head -1)"
  else
    row "$name" "MISSING"; missing=$((missing + 1))
  fi
}

echo "RootTrace tool check ($(uname -sm))"
check git        git --version
check make       make --version
check python3    python3 --version
check uv         uv --version
check pre-commit pre-commit --version
check node       node --version
check npm        npm --version
check docker     docker --version
check kind       kind version
check kubectl    kubectl version --client
check helm       helm version --short
check gh         gh --version
check gitleaks   gitleaks version
check jq         jq --version

if command -v docker >/dev/null 2>&1; then
  if docker info >/dev/null 2>&1; then
    row "engine" "$(docker info --format '{{.NCPU}} {{.MemTotal}}' | awk '{printf "running, %d CPUs, %.1f GB RAM", $1, $2/1024/1024/1024}')"
  else
    row "engine" "NOT RUNNING (start Docker Desktop / enable WSL integration)"; missing=$((missing + 1))
  fi
fi

if [ "$missing" -gt 0 ]; then echo "$missing problem(s). Run: bash scripts/bootstrap-wsl.sh"; exit 1; fi
echo "All tools present."
