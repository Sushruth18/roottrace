#!/usr/bin/env bash
# Repair the products whose discount is empty. Run by a person.
#   scripts/repair_data.sh            list them; changes nothing
#   scripts/repair_data.sh --apply    set those rows, and only those, to 0 in one transaction
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=scripts/kube_common.sh
source "$ROOT/scripts/kube_common.sh"

[[ $# == 0 || ($# == 1 && $1 == --apply) ]] || die "usage: $0 [--apply]"
assert_context

run_sql() { kc -n shop exec -i deploy/postgres -- psql -U postgres -d shoplite -v ON_ERROR_STOP=1 -q; }

if [[ $# == 0 ]]; then
  run_sql <<'SQL'
BEGIN READ ONLY;
SELECT sku, name FROM products WHERE discount_percent IS NULL ORDER BY sku;
COMMIT;
SQL
  echo "nothing changed; run with --apply to set these to 0"
else
  run_sql <<'SQL'
BEGIN;
SELECT count(*) AS empty_before FROM products WHERE discount_percent IS NULL;
UPDATE products SET discount_percent = 0 WHERE discount_percent IS NULL;
SELECT count(*) AS empty_after FROM products WHERE discount_percent IS NULL;
COMMIT;
SQL
fi
