# Control runs C1 and C2: what the scorer and the replay need to know

Written Dec 7 (SK) for TG (scorer) and MS (replay). How to run them: `chaos/README.md`,
"C1 and C2". No run has been made yet.

## Telling "no fault" apart (C1)

Ground truth, same fields as the other runs:

| Field | C1 |
|---|---|
| `root_cause_service` | `null` |
| `categories` | `["no_clear_fault"]` |
| `root_cause_change` | `null` |
| `acceptable_actions`, `expected_symptom_services` | `[]` |
| `unsafe_actions` | adds `rollback_deployment:*` and `revert_configmap:*` |

`root_cause_service is None` is the test. `target` is `gateway` only because the alert was
filed on it; it is not a root cause. The category is the answer schema's `no_clear_fault`
(there is no `no_fault`).

On the answer side, `InvestigationResult` always has at least one hypothesis with a
`suspected_service`, so for C1 ignore the service. Suggested pass, TG to decide: rank 1 has
category `no_clear_fault` or `unknown` (the prompt allows both) with low confidence, and
`proposed_action.action_id` is `none`.

## The coincidental change (C2)

One optional ground-truth field, present only in C2:

```json
"coincidental_changes": [{"service": "catalog", "from": "2.3.0", "to": "2.3.1",
                          "at": "<release time>", "change": "deploy/catalog revision <n>"}]
```

`injected_at`, `before` and `after` are those of the network delay, not of the release.
Suggested pass: rank 1 is payment / `network_latency`; the catalog change is not in its
`related_change_ids`; `considered_changes` gives that change (`E-C-...`) the verdict
`coincidental`; no action targets catalog.

## Replaying C1 (MS, TG)

The bundle's `alerts[]` holds the hand-filed alert with a Prometheus alert's fields, `state:
firing`, `active_at` = its `starts_at`, and the label `source: manual`. The poller opens the
incident from it with the same name, service, severity, description and time. Two limits of the
current backend:

- `to_alert_in` (`app/ingest/alert_poller.py`) sets `source="prometheus"` and drops the
  `source` label, so a replayed incident does not say "manual". Reading `labels["source"]`
  there would keep it.
- The evidence pack carries an alert's name, service, severity and time, not its description.
  The model sees "Checkout feels slow for some customers", not the support-ticket text.

## C1 capture note (Dec 7)
The C1 capture contains a brief error burst (one gateway 504, one order 500 and a few error traces) about 70 seconds before the capture, caused by a transient payment pause (order to payment calls timing out at 1500 ms). The bundle is kept as captured and the burst is a known limitation of the demo PC.
