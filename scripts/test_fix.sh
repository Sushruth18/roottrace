#!/usr/bin/env bash
# Once, from RootTrace: bash scripts/test_fix.sh --build
# Then: bash scripts/test_fix.sh /path/to/shop-worktree [tests/test_code_fix.py::test_name]
set -euo pipefail
image=roottrace-shop-tests:local

if [[ ${1:-} == --build ]]; then
    # Build from the trusted dependency files only. Never build a drafted checkout.
    root=$(cd "$(dirname "$0")/.." && pwd)
    context=$(mktemp -d)
    trap 'rm -f "$context/pyproject.toml" "$context/uv.lock"; rmdir "$context"' EXIT
    cp "$root/apps/shoplite/"{pyproject.toml,uv.lock} "$context/"
    docker build -t "$image" -f - "$context" <<'DOCKERFILE'
FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv
FROM python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /opt/tests
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-cache --compile-bytecode
ENV PATH=/opt/tests/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
WORKDIR /work
USER 10001:10001
DOCKERFILE
    exit 0
fi

root=$(cd "$(dirname "$0")/.." && pwd -P)
repo=$(realpath -e -- "$root/../shoplite")
shop=$(realpath -e -- "${1:?shop worktree required}")
[[ $shop != *,* && $shop != *$'\n'* && $shop != "$repo" ]]
target=${2:-tests}
[[ $target == tests || $target =~ ^tests/test_code_fix\.py::test_[a-zA-Z0-9_]+$ ]]

# Only trust the sibling clone's worktree registration, never a caller's .git file.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY
[[ $(git -C "$repo" rev-parse --show-toplevel) == "$repo" ]]
registered=false
while IFS= read -r -d '' field; do
    case "$field" in
        "worktree "*) current=${field#worktree } ;;
        "branch refs/heads/fix/"*)
            if [[ $current == "$shop" && $field =~ ^branch\ refs/heads/fix/INC-[0-9]+$ ]]; then
                registered=true
            fi ;;
    esac
done < <(git -C "$repo" worktree list --porcelain -z)
[[ $registered == true ]]
[[ $(git -C "$shop" rev-parse --path-format=absolute --git-common-dir) == "$repo/.git" ]]
changes=$(git -C "$shop" -c core.fsmonitor=false status --porcelain --ignored --untracked-files=all)
[[ -z $changes ]]

mounts=()
for entry in shoplite tests scripts sql loadgen pyproject.toml; do
    [[ ! -L $shop/$entry && -e $shop/$entry ]]
    mounts+=(--mount "type=bind,src=$shop/$entry,dst=/work/$entry,readonly")
done

# The parent checks the container exit status and the final pytest summary.
# Never relay test logs to the API. Bound the captured output even for a noisy test.
status=0
summary=$(
    docker run --rm --pull=never --network=none --read-only \
        --cap-drop=ALL --security-opt=no-new-privileges --user=10001:10001 \
        --memory=512m --memory-swap=512m --pids-limit=128 --cpus=2 \
        --tmpfs /tmp:rw,nosuid,nodev,noexec,size=64m --log-driver=none \
        "${mounts[@]}" "$image" timeout -k 5s 180s python -m pytest \
        -q --color=no --tb=no -p no:cacheprovider -p no:warnings "$target" 2>/dev/null \
        | tail -c 4096 | tail -n 1
) || status=$?
if [[ $status == 0 && $summary =~ ^([1-9][0-9]*)\ passed\ in\ [0-9.]+s(\ \([0-9:]+\))?$ ]]; then
    printf '%s passed\n' "${BASH_REMATCH[1]}"
elif [[ $status == 1 && $summary =~ ^1\ failed\ in\ [0-9.]+s(\ \([0-9:]+\))?$ ]]; then
    echo "1 failed"
else
    echo "test run failed"
    if [[ $status == 0 ]]; then exit 1; fi
fi
exit "$status"
