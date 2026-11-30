#!/usr/bin/env bash
# End-to-end check of a running ShopLite (make shoplite-up). Needs only curl and jq.
# Override with: GATEWAY=..., PAYMENT_ADMIN_PORT=..., SHOPLITE_USER=...
set -euo pipefail

GATEWAY="${GATEWAY:-http://localhost:8101}"
PAYMENT_ADMIN="http://localhost:${PAYMENT_ADMIN_PORT:-9105}/state"
SHOPLITE_USER="${SHOPLITE_USER:-alice}" # seeded in apps/shoplite/shoplite/services/auth.py

die() {
  echo "smoke: $*" >&2
  exit 1
}
step() { printf '\n== %s\n' "$*"; }

# request METHOD URL [curl args...] -> sets STATUS (000 if unreachable) and BODY
request() {
  local method="$1" url="$2" response
  shift 2
  response="$(curl -sS --max-time 15 -X "$method" -w '\n%{http_code}' "$@" "$url")" || true
  STATUS="${response##*$'\n'}"
  BODY="${response%$'\n'*}"
}

# place_orders N -> prints a status table and sets COUNTS (indexed by status code)
place_orders() {
  local total="$1" i sku quantity code body
  COUNTS=()
  for ((i = 0; i < total; i++)); do
    sku="${SKUS[RANDOM % ${#SKUS[@]}]}"
    quantity=$((RANDOM % 3 + 1))
    body="$(jq -nc --arg sku "$sku" --argjson quantity "$quantity" '{sku: $sku, quantity: $quantity}')"
    request POST "$GATEWAY/api/orders" \
      -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' -d "$body"
    code=$((10#${STATUS:-0}))
    COUNTS[code]=$((${COUNTS[code]:-0} + 1))
  done
  printf '  %-8s %s\n' status count
  for code in "${!COUNTS[@]}"; do
    printf '  %-8s %s\n' "$code" "${COUNTS[code]}"
  done
}

RATE_SET=0
reset_payment() {
  request DELETE "$PAYMENT_ADMIN"
  if [[ $STATUS != 200 ]] || ! jq -e '.error_rate == 0' >/dev/null <<<"$BODY"; then
    return 1
  fi
  RATE_SET=0
}
# Never leave payment returning errors, even if this script is interrupted part way.
cleanup() {
  if ((RATE_SET)); then
    reset_payment || echo "smoke: WARNING could not reset payment: curl -X DELETE $PAYMENT_ADMIN" >&2
  fi
}
trap cleanup EXIT

curl -fsS --max-time 3 -o /dev/null "$GATEWAY/healthz" 2>/dev/null ||
  die "gateway is not answering at $GATEWAY. Hint: start the services with: make shoplite-up"

FAILURES=()
COUNTS=()

step "1. log in as $SHOPLITE_USER"
request POST "$GATEWAY/api/login" -H 'content-type: application/json' \
  -d "$(jq -nc --arg username "$SHOPLITE_USER" '{username: $username}')"
[[ $STATUS == 200 ]] || die "login returned $STATUS: $BODY"
TOKEN="$(jq -er .token <<<"$BODY")"
echo "  200, token received"

step "2. list products"
request GET "$GATEWAY/api/products"
[[ $STATUS == 200 ]] || die "product list returned $STATUS: $BODY"
mapfile -t SKUS < <(jq -r '.products[].sku' <<<"$BODY")
((${#SKUS[@]} > 0)) || die "no products. Hint: make shoplite-db"
echo "  ${#SKUS[@]} products"

step "3. 20 orders"
place_orders 20
((${COUNTS[201]:-0} == 20)) || FAILURES+=("step 3: ${COUNTS[201]:-0}/20 orders returned 201")

step "4. 20 orders with payment error_rate 0.3 (expect some 502)"
RATE_SET=1
request POST "$PAYMENT_ADMIN" -H 'content-type: application/json' -d '{"error_rate":0.3}'
if [[ $STATUS != 200 ]]; then
  [[ $STATUS == 4* ]] && RATE_SET=0 # rejected, so there is nothing to reset
  die "setting error_rate returned $STATUS: $BODY"
fi
echo "  set: $BODY"
place_orders 20
((${COUNTS[502]:-0} > 0)) || FAILURES+=("step 4: no order returned 502")
reset_payment || die "reset failed ($STATUS: $BODY). Run: curl -X DELETE $PAYMENT_ADMIN"
echo "  reset confirmed: $BODY"

step "5. 5 final orders"
place_orders 5
((${COUNTS[201]:-0} == 5)) || FAILURES+=("step 5: ${COUNTS[201]:-0}/5 orders returned 201")

echo
if ((${#FAILURES[@]})); then
  printf 'smoke FAILED: %s\n' "${FAILURES[@]}" >&2
  exit 1
fi
echo "smoke passed"
