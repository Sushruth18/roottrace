#!/usr/bin/env bash
# RootTrace dev tooling, Linux side. Run inside WSL2 Ubuntu 24.04 on the demo PC
# (also works on any Ubuntu/Debian x86_64 or arm64 box).
#
#   bash scripts/bootstrap-wsl.sh
#
# Installs (skips anything already present): build tools, make, jq, Python 3.12 + venv,
# pipx, uv, pre-commit, Node.js LTS, kubectl, kind, Helm 3, GitHub CLI, gitleaks.
# Versions resolve to the latest stable release at run time; check_tools.sh prints them.
# Docker itself comes from Docker Desktop's WSL integration (scripts/setup-windows.ps1).
set -euo pipefail

NODE_MAJOR="${NODE_MAJOR:-22}"     # Node 20 reached end-of-life in Apr 2026; 22 is LTS through Apr 2027
BIN_DIR="/usr/local/bin"

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
ok()   { printf '    \033[32mok\033[0m %s\n' "$*"; }
warn() { printf '    \033[33mwarn\033[0m %s\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

case "$(uname -m)" in
  x86_64)  ARCH=amd64 ;;
  aarch64|arm64) ARCH=arm64 ;;
  *) echo "unsupported architecture $(uname -m)"; exit 1 ;;
esac

# Latest release tag of a GitHub repo, via the releases/latest redirect (no API token needed).
gh_latest() {
  curl -fsSLI -o /dev/null -w '%{url_effective}' "https://github.com/$1/releases/latest" | sed 's#.*/tag/##'
}

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# ------------------------------------------------------------------ apt packages
say "apt packages"
sudo apt-get update -y -qq
sudo apt-get install -y -qq \
  build-essential make jq curl wget unzip zip git ca-certificates gnupg lsb-release \
  python3 python3-venv python3-pip python3-dev pipx libpq-dev >/dev/null
ok "build-essential make jq curl git python3 ($(python3 --version | cut -d' ' -f2)) pipx"
pipx ensurepath >/dev/null 2>&1 || true
export PATH="$HOME/.local/bin:$PATH"

# ------------------------------------------------------------------ Python tools
say "Python tools (pipx)"
for pkg in pre-commit uv; do
  if have "$pkg"; then ok "$pkg already installed"; else pipx install -q "$pkg" && ok "$pkg"; fi
done

# ------------------------------------------------------------------ Node.js
say "Node.js ${NODE_MAJOR}.x"
if have node && [ "$(node -p 'process.versions.node.split(".")[0]')" -ge "$NODE_MAJOR" ]; then
  ok "node $(node --version) already installed"
else
  sudo install -d -m 0755 /etc/apt/keyrings
  curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key \
    | sudo gpg --dearmor --yes -o /etc/apt/keyrings/nodesource.gpg
  echo "deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_${NODE_MAJOR}.x nodistro main" \
    | sudo tee /etc/apt/sources.list.d/nodesource.list >/dev/null
  sudo apt-get update -y -qq && sudo apt-get install -y -qq nodejs >/dev/null
  ok "node $(node --version)"
fi

# ------------------------------------------------------------------ kubectl
say "kubectl"
if have kubectl; then ok "kubectl already installed"; else
  KVER="$(curl -fsSL https://dl.k8s.io/release/stable.txt)"
  curl -fsSLo "$TMP/kubectl" "https://dl.k8s.io/release/${KVER}/bin/linux/${ARCH}/kubectl"
  curl -fsSLo "$TMP/kubectl.sha256" "https://dl.k8s.io/release/${KVER}/bin/linux/${ARCH}/kubectl.sha256"
  echo "$(cat "$TMP/kubectl.sha256")  $TMP/kubectl" | sha256sum --check --quiet
  sudo install -m 0755 "$TMP/kubectl" "$BIN_DIR/kubectl"
  ok "kubectl ${KVER}"
fi

# ------------------------------------------------------------------ kind
say "kind"
if have kind; then ok "kind already installed"; else
  KIND_VER="$(gh_latest kubernetes-sigs/kind)"
  curl -fsSLo "$TMP/kind" "https://github.com/kubernetes-sigs/kind/releases/download/${KIND_VER}/kind-linux-${ARCH}"
  curl -fsSLo "$TMP/kind.sha256" "https://github.com/kubernetes-sigs/kind/releases/download/${KIND_VER}/kind-linux-${ARCH}.sha256sum"
  (cd "$TMP" && sed "s#  .*#  kind#" kind.sha256 | sha256sum --check --quiet)
  sudo install -m 0755 "$TMP/kind" "$BIN_DIR/kind"
  ok "kind ${KIND_VER}"
fi

# ------------------------------------------------------------------ Helm 3
# Pinned to the 3.x line: the Chaos Mesh install docs are written against Helm 3.
say "Helm 3"
if have helm; then ok "helm already installed"; else
  curl -fsSLo "$TMP/get-helm-3" https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3
  HELM_INSTALL_DIR="$BIN_DIR" bash "$TMP/get-helm-3" >/dev/null
  ok "helm $(helm version --short)"
fi

# ------------------------------------------------------------------ GitHub CLI
say "GitHub CLI"
if have gh; then ok "gh already installed"; else
  sudo install -d -m 0755 /etc/apt/keyrings
  curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
    | sudo tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null
  sudo chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
    | sudo tee /etc/apt/sources.list.d/github-cli.list >/dev/null
  sudo apt-get update -y -qq && sudo apt-get install -y -qq gh >/dev/null
  ok "gh $(gh --version | head -1 | awk '{print $3}')"
fi

# ------------------------------------------------------------------ gitleaks
say "gitleaks"
if have gitleaks; then ok "gitleaks already installed"; else
  GL_TAG="$(gh_latest gitleaks/gitleaks)"; GL_VER="${GL_TAG#v}"
  [ "$ARCH" = amd64 ] && GL_ARCH=x64 || GL_ARCH=arm64
  curl -fsSLo "$TMP/gitleaks.tgz" \
    "https://github.com/gitleaks/gitleaks/releases/download/${GL_TAG}/gitleaks_${GL_VER}_linux_${GL_ARCH}.tar.gz"
  tar -xzf "$TMP/gitleaks.tgz" -C "$TMP" gitleaks
  sudo install -m 0755 "$TMP/gitleaks" "$BIN_DIR/gitleaks"
  ok "gitleaks ${GL_TAG}"
fi

# ------------------------------------------------------------------ Docker reachability
say "Docker (from Docker Desktop)"
if have docker && docker info >/dev/null 2>&1; then
  MEM_GB=$(docker info --format '{{.MemTotal}}' | awk '{printf "%.1f", $1/1024/1024/1024}')
  ok "docker $(docker version --format '{{.Server.Version}}'), engine memory ${MEM_GB} GB"
  awk -v m="$MEM_GB" 'BEGIN{exit !(m < 12)}' && \
    warn "Docker sees < 12 GB. Check %USERPROFILE%\\.wslconfig (memory=16GB) and run 'wsl --shutdown' from Windows."
else
  warn "docker not reachable from WSL. Start Docker Desktop and enable"
  warn "Settings > Resources > WSL integration > Ubuntu-24.04, then re-run: make tools"
fi

# ------------------------------------------------------------------ git identity
if [ -z "$(git config --global user.email || true)" ]; then
  warn "git has no identity yet:  git config --global user.name 'Your Name'; git config --global user.email you@example.com"
fi
git config --global init.defaultBranch main
git config --global core.autocrlf input

say "Done. Next: make tools && make init"
