#!/usr/bin/env bash
# Ground-truth leak grep over the decompressed bytes of telemetry bundles.
#   leak_grep_bundles.sh [bundle.json.gz | directory] ...     default: eval/bundles
# A second check next to app.telemetry.leakscan, which counts a word only when no letter
# comes before it (so it passes "NetworkChaos") and knows none of the experiment's own
# identifiers. Prints file, term and count, never the matched line.
# Exit 0 clean, 1 hits, 2 unreadable file or nothing to search.
set -euo pipefail
shopt -s nullglob

# label|extended Perl pattern, matched case-insensitively. "Letter" boundaries, not \b:
# "_" and "-" separate words here, so "chaos_mesh" matches and "DEFAULT" does not.
START='(?<![A-Za-z])'
END='(?![A-Za-z])'
TERMS=(
  "chaos|${START}chaos"
  "networkchaos|networkchaos" # also inside "podnetworkchaos"
  "podnetworkchaos|podnetworkchaos"
  "podchaos|podchaos"
  "stresschaos|stresschaos"
  "scenario|${START}scenario"
  "inject|${START}inject" # injected, injection
  "ground_truth|ground_truth"
  "exp-[0-9a-f]{8}|${START}exp-[0-9a-f]{8}"
  "crash-on-start|crash-on-start"
  "cache_growth|cache_growth"
  "admin[ _-]?port|admin[ _-]?port" # also ADMIN_PORT, admin-port, adminPort
  "fault|${START}fault${END}"
  # Words used about C1 and C2 (not "control": cache-control headers).
  "decoy|decoy"
  "red.herring|red.herring"
  "false.positive|false.positive"
  # No letter or digit before: a UUID group such as "40c1-" (pod UIDs) is not a hit.
  "c1-|(?<![A-Za-z0-9])c1-"
  "c2-|(?<![A-Za-z0-9])c2-"
  "coincidental|coincidental"
  "step_gap|step_gap"
)

fail() {
  echo "leak grep: $*" >&2
  exit 2
}

if (($# == 0)); then
  set -- "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/eval/bundles"
fi

files=()
for arg in "$@"; do
  if [[ -d $arg ]]; then
    files+=("$arg"/*.json.gz)
  elif [[ -f $arg ]]; then
    files+=("$arg")
  else
    fail "no such file or directory: $arg"
  fi
done
((${#files[@]} > 0)) || fail "no *.json.gz bundles in: $*"

tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT

hits=0
for file in "${files[@]}"; do
  gzip -dc -- "$file" >"$tmp/raw" || fail "cannot decompress $file"
  [[ -s $tmp/raw ]] || fail "empty bundle: $file"
  # In raw JSON a newline is the two characters \n, whose "n" would hide a word that
  # follows it. Blank escaped backslashes first, then the other escapes.
  sed -E 's/\\\\/ /g; s/\\u[0-9a-fA-F]{4}/ /g; s/\\[bfnrt]/ /g' "$tmp/raw" >"$tmp/text"
  for term in "${TERMS[@]}"; do
    label="${term%%|*}"
    pattern="${term#*|}"
    status=0
    LC_ALL=C grep -aoiP -- "$pattern" "$tmp/text" >"$tmp/matches" || status=$?
    ((status <= 1)) || fail "could not search $file"
    ((status == 0)) || continue
    echo "$file: '$label' x$(wc -l <"$tmp/matches")"
    hits=$((hits + 1))
  done
done

if ((hits > 0)); then
  echo "leak grep: FAILED, $hits file/term hit(s) in ${#files[@]} bundle(s)"
  exit 1
fi
echo "leak grep: clean, ${#files[@]} bundle(s)"
