#!/usr/bin/env bash
# Leak audit (CLAUDE.md): nothing RootTrace can query may name the experiment.
#   leak_audit.sh <file-or-dir>
# A word counts when no ASCII letter comes immediately before it, so suffixes and
# snake_case match, and "default" does not.
# Exit 0 clean, 1 hits (printed as file:line:word), 2 bad argument or nothing to search.
set -euo pipefail

# canar(y|ie) because "canaries" does not contain "canary".
PATTERN='(?<![A-Za-z])(fault|chaos|scenario|inject|canar(y|ie)|ground[ _-]?truth)'

fail() {
  echo "leak audit: $*" >&2
  exit 2
}

if [[ $# -ne 1 || ! -e ${1:-} ]]; then
  echo "usage: $0 <file-or-dir>   (the path must exist)" >&2
  exit 2
fi
target="$1"
[[ $target == -* ]] && target="./$target" # never read as an option

# Count what there is to search: an empty log directory must not read as clean.
files=0
lines=0
while IFS= read -r -d '' file; do
  count="$(grep -ac '' -- "$file")" || fail "could not read $file"
  files=$((files + 1))
  lines=$((lines + count))
done < <(find -H "$target" -type f -size +0 -print0)
((files > 0)) || fail "no files to scan in $1"

# Only the matched word is printed: whole log lines may carry tokens or credentials.
status=0
hits="$(LC_ALL=C grep -rniHoaP "$PATTERN" -- "$target")" || status=$?
((status <= 1)) || fail "could not search $1"

echo "leak audit: scanned $files file(s), $lines line(s)"
if ((status == 0)); then
  printf '%s\n' "$hits"
  exit 1
fi
echo "leak audit: clean"
