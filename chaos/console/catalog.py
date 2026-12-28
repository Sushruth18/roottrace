"""The console's buttons. Each fault is a scenario of chaos/scenarios/ on a fixed target, run
by inject.py's own code; catalog-rollout is the first step of C2 on its own (it may run next to
one fault, so it does not take inject.py's single open-run slot).
"""

from __future__ import annotations

CATALOG_ROLLOUT = "catalog-rollout"

FAULTS: list[dict] = [
    {
        "id": "S7", "scenario": "S7", "target": "payment",
        "title": "payment 1.5.0 release",
        "description": "Roll payment from 1.4.0 to 1.5.0 (a rounding bug) with its release note.",
        "symptom": "order and gateway answer 5xx on checkout; HighErrorRate on order and "
                   "gateway. A rollback of payment fixes it.",
        "lasts_s": None,
    },
    {
        "id": "S9", "scenario": "S9", "target": "inventory",
        "title": "inventory 1.8.0 release",
        "description": "Roll inventory from 1.7.0 to 1.8.0 (product discounts) with that tag's "
                       "commit. Run scripts/setup_discounts.sh and build the image first.",
        "symptom": "some orders fail: inventory and order 500, gateway 5xx; HighErrorRate. A "
                   "rollback of inventory fixes it.",
        "lasts_s": None,
    },
    {
        "id": "S4", "scenario": "S4", "target": "payment",
        "title": "slow payment -> order network",
        "description": "Delay packets from payment to order by 600 ms +-100 ms (Chaos Mesh object "
                       "in chaos-testing).",
        "symptom": "order and gateway p95 above 800 ms, no errors; LatencyP95High. The delay "
                   "stops by itself after 5 min.",
        "lasts_s": 300,
    },
    {
        "id": "S1", "scenario": "S1", "target": "inventory",
        "title": "inventory cannot start",
        "description": "inventory exits and every start fails for hold_s (300 s), through its "
                       "admin port (no Kubernetes event).",
        "symptom": "inventory CrashLoopBackOff; order 500 and gateway 502 on orders; "
                   "HighErrorRate on order and gateway. Ends by itself after 5 min.",
        "lasts_s": 300, "lasts_param": "hold_s",
    },
    {
        "id": "S3", "scenario": "S3", "target": "order",
        "title": "order memory growth",
        "description": "order keeps 340 KiB of every paid order in memory until the 256Mi limit "
                       "(admin port, 10 min).",
        "symptom": "order OOMKilled about every 2 min, short gateway 502s; HighErrorRate may "
                   "not fire.",
        "lasts_s": 600, "lasts_param": "hold_s",
    },
    {
        "id": "S6", "scenario": "S6", "target": "order",
        "title": "order payment timeout 40 ms",
        "description": "Set PAYMENT_TIMEOUT_MS=40 in order-config and restart order.",
        "symptom": "about half the orders fail on payment timeouts, gateway 5xx; every failed "
                   "call names payment although order's config is the cause.",
        "lasts_s": None,
    },
    {
        "id": "S8", "scenario": "S8", "target": "order",
        "title": "order Deployment timeout 40 ms",
        "description": "Override PAYMENT_TIMEOUT_MS=40 on the order Deployment "
                       "(order-config ConfigMap unchanged).",
        "symptom": "Payment timeouts may cause order failures and gateway 5xx responses. "
                   "Rolling back the order Deployment restores its previous configuration.",
        "lasts_s": None,
    },
    {
        "id": CATALOG_ROLLOUT, "scenario": "C2", "target": "catalog",
        "title": "catalog 2.3.1 rollout",
        "description": "Roll catalog from 2.3.0 to 2.3.1 (same code, new version and release "
                       "note). Harmless; may run next to one fault.",
        "symptom": "none: a coincidental change that RootTrace should rule out.",
        "lasts_s": None, "coexists": True,
    },
]

BY_ID = {fault["id"]: fault for fault in FAULTS}
BY_SCENARIO = {fault["scenario"]: fault for fault in FAULTS if fault["id"] != CATALOG_ROLLOUT}


def public(fault: dict) -> dict:
    return {key: fault.get(key) for key in
            ("id", "title", "description", "symptom", "target", "lasts_s")} | {
        "coexists": bool(fault.get("coexists"))}


def lasts_s(fault: dict, params: dict[str, str] | None) -> int | None:
    """How long the fault lasts by itself, or None if only a clear ends it."""
    name = fault.get("lasts_param")
    if name and params and str(params.get(name, "")).isdigit():
        return int(params[name])
    return fault.get("lasts_s")
