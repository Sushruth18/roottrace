#!/usr/bin/env bash
# Put the shop back for the next demo. Run by a person; it starts no fault.
# Releases inventory-1.7.0, resets the product discounts, waits until every shop pod is ready and
# no alert is firing, then prints from when the next release is safe.
# RT_RESET_TIMEOUT_S (900) and RT_RESET_POLL_S (10) bound the wait.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=scripts/kube_common.sh
source "$ROOT/scripts/kube_common.sh"

PROMETHEUS="${RT_PROMETHEUS_URL:-http://localhost:9090}"
TIMEOUT="${RT_RESET_TIMEOUT_S:-900}"
POLL="${RT_RESET_POLL_S:-10}"

# Prints why the shop is not ready; prints nothing when it is.
pods_waiting() {
  local json
  json="$(kc -n shop get deployments,pods -o json 2>/dev/null)" || { echo "cannot read the shop pods"; return; }
  python3 -c '
import json, sys
items = json.load(sys.stdin)["items"]
bad = []
for o in items:
    status = o.get("status") or {}
    if o["kind"] == "Deployment":
        want = o["spec"].get("replicas", 1)
        rolled = status.get("observedGeneration", 0) >= o["metadata"].get("generation", 0)
        if not (rolled and all(status.get(k, 0) == want
                               for k in ("replicas", "updatedReplicas", "readyReplicas"))):
            bad.append(o["metadata"]["name"])
    elif status.get("phase") != "Succeeded":
        containers = status.get("containerStatuses") or []
        if (o["metadata"].get("deletionTimestamp") or not containers
                or not all(c.get("ready") for c in containers)):
            bad.append(o["metadata"]["name"])
if not any(o["kind"] == "Pod" for o in items):
    print("no shop pods")
elif bad:
    print("not ready: " + ", ".join(bad))' <<<"$json"
}

# Prints the firing alerts, or that Prometheus did not answer; nothing when it is quiet.
alerts_waiting() {
  local json
  json="$(curl -sf --max-time 5 "$PROMETHEUS/api/v1/alerts")" || { echo "Prometheus did not answer"; return; }
  python3 -c '
import json, sys
try:
    body = json.load(sys.stdin)
    assert body["status"] == "success"
    names = [a["labels"].get("alertname", "?") for a in body["data"]["alerts"] if a["state"] == "firing"]
except Exception:
    print("Prometheus gave no usable answer")
else:
    if names:
        print("firing: " + ", ".join(names))' <<<"$json"
}

assert_context

echo "== release inventory-1.7.0"
bash "$ROOT/scripts/release_from_shop_repo.sh" inventory inventory-1.7.0
echo "== reset the product discounts"
bash "$ROOT/scripts/setup_discounts.sh"

echo "== wait for ready pods and no firing alert (up to ${TIMEOUT}s)"
deadline=$((SECONDS + TIMEOUT))
said=""
while true; do
  waiting="$(pods_waiting)"
  [[ -n $waiting ]] || waiting="$(alerts_waiting)"
  [[ -n $waiting ]] || break
  ((SECONDS < deadline)) || die "gave up after ${TIMEOUT}s; $waiting"
  [[ $waiting == "$said" ]] || echo "   $waiting"
  said=$waiting
  sleep "$POLL"
done

python3 -c '
from datetime import UTC, datetime, timedelta
safe = datetime.now(UTC) + timedelta(minutes=30)
print(f"ready. The next release is safe from {safe.astimezone():%H:%M %Z} ({safe:%Y-%m-%dT%H:%M:%SZ}).")'
