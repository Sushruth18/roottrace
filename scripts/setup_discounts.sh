#!/usr/bin/env bash
# Prepare the shop's product discounts before a demo. Run by a person; safe to run again (it
# resets them). Adds the column from ../shoplite/sql/002_discounts.sql, then sets
# discount_percent: 0 for skus ending in 005-007, 10 for 008-010, empty for 001-004.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=scripts/kube_common.sh
source "$ROOT/scripts/kube_common.sh"

assert_context
schema="$SHOP_REPO/sql/002_discounts.sql"
[[ -f $schema ]] || die "no $schema"

{
  cat "$schema"
  cat <<'SQL'

UPDATE products SET discount_percent = CASE
    WHEN right(sku, 3) IN ('005', '006', '007') THEN 0
    WHEN right(sku, 3) IN ('008', '009', '010') THEN 10
    ELSE NULL
END;

SELECT coalesce(discount_percent::text, 'empty') AS discount, count(*) AS products
  FROM products GROUP BY discount_percent ORDER BY discount_percent NULLS FIRST;
SQL
} | kc -n shop exec -i deploy/postgres -- psql -U postgres -d shoplite -v ON_ERROR_STOP=1
