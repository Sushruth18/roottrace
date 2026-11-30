#!/usr/bin/env bash
# Leak audit (CLAUDE.md): nothing RootTrace can query may name the experiment.
#   leak_audit.sh <file-or-dir>
# Exit 0 clean, 1 hits (printed as file:line:word), 2 usage or read error.
set -euo pipefail

PATTERN='\b(fault|chaos|scenario|inject|canary|ground[ _]?truth)\b'

if [[ $# -ne 1 || ! -e ${1:-} ]]; then
  echo "usage: $0 <file-or-dir>   (the path must exist)" >&2
  exit 2
fi

# Only the matched word is printed: whole log lines may carry tokens or credentials.
status=0
hits="$(LC_ALL=C grep -rniHoaP "$PATTERN" -- "$1")" || status=$?

case $status in
  0)
    printf '%s\n' "$hits"
    exit 1
    ;;
  1) echo "leak audit: clean" ;;
  *)
    echo "leak audit: could not search $1" >&2
    exit 2
    ;;
esac
