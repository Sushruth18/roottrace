# Citation check — 2026-12-05

Reviewed by TG on 2026-12-08: 29 rows checked, 0 corrected (Claude re-check assisted).


Every citation in the answers of the final prompt, `investigate_v1`, on dev run
`r-20261204-001`: the two gemini-3.5-flash-lite samples (identical prompt and pack).
The one run on the investigate model (gemini-3.8-flash) returned HTTP 504 and no
answer, so it has no table.

- The column "item says the claim?" was **filled by Claude, reviewed by TG on 2026-12-08**.
  It judges only whether the item states the claim, not whether the diagnosis is right.
- "verified" means the item exists and is consistent with the claim's type, not that
  the claim is true.
- Log items are summarized. Where a claim or reason quoted a log message, it reads
  `[log line]`.
- Rows "in ... text" are IDs written in prose rather than in a citation list.

## Sample 1 (20261205T130602Z, gemini-3.5-flash-lite)

| rank | evidence_id | role | claim | V1 exists | type | service | onset | what the item is | item says the claim? (filled by Claude, reviewed by TG on 2026-12-08) | verifier status |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | E-C-001 | supports | Payment service was upgraded from version 1.4.0 to 1.5.0. | yes | change | payment | 16:09:13 | Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 10 | yes: rollout from payment 1.4.0 to 1.5.0 | verified |
| 1 | E-L-003 | supports | Payment service logged currency rounding errors on charge requests. | yes | log_cluster | payment | 16:09:54 | new ERROR template, payment: charge failed on currency rounding | yes: payment logs a rounding error on charges | verified |
| 1 | E-T-002 | supports | Traces show payment /charge returning HTTP 500 under version 1.5.0. | yes | trace | gateway | none | POST /api/orders 502 in 56.222ms; deepest error span is payment.POST /charge | yes: payment POST /charge span is 500 on 1.5.0 (one trace; claim says 'traces') | verified |
| 1 | E-V-001 | supports | Version split shows 0.0 5xx ratio on version 1.4.0 versus 0.6119 on version 1.5.0. | yes | version_split | payment | none | 5xx ratio by version: 1.4.0 0.0 of 4455, 1.5.0 0.6119 of 1202 | yes: 1.5.0 ratio 0.6119, 1.4.0 ratio 0.0 | verified |
| 1 | E-C-001 | related_change | (no claim) | yes | change | payment | 16:09:13 | Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 10 | n/a: link with no claim; a change of the ranked service | kept |
| 1 | E-C-001 | in mechanism text | (statement in text) | yes | change | payment | 16:09:13 | Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 10 | yes: rollout at 16:09:13 | text; also listed |
| 1 | E-L-003 | in mechanism text | (statement in text) | yes | log_cluster | payment | 16:09:54 | new ERROR template, payment: charge failed on currency rounding | yes: message first seen 16:09:54, 41 s after the rollout | text; also listed |
| 1 | E-T-002 | in mechanism text | (statement in text) | yes | trace | gateway | none | POST /api/orders 502 in 56.222ms; deepest error span is payment.POST /charge | yes: payment returns 500; order calls payment inside POST /orders | text; also listed |
| 1 | E-L-002 | in mechanism text | (statement in text) | yes | log_cluster | order | 16:09:54 | new ERROR template, order: payment returned an HTTP error (status code masked) | no: order logs an HTTP 500 from payment; nothing about orders failing with 502 (E-T-002 shows that) | text only, not in a citation list |
| 1 | E-L-001 | in mechanism text | (statement in text) | yes | log_cluster | gateway | 16:09:54 | new ERROR template, gateway: order creation failed after a payment request (status code masked) | yes: gateway logs create_order failing | text only, not in a citation list |
| 1 | E-C-001 | in causality_note text | (statement in text) | yes | change | payment | 16:09:13 | Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 10 | partly: rollout time only; the error onset is not in this item | text; also listed |
| 1 | E-V-001 | in causality_note text | (statement in text) | yes | version_split | payment | none | 5xx ratio by version: 1.4.0 0.0 of 4455, 1.5.0 0.6119 of 1202 | yes: only 1.5.0 has errors | text; also listed |
| - | E-C-001 | in reason for E-C-001 | (statement in text) | yes | change | payment | 16:09:13 | Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 10 | partly: the rollout only; not when failures began | text; also listed |
| - | E-L-003 | in reason for E-C-001 | (statement in text) | yes | log_cluster | payment | 16:09:54 | new ERROR template, payment: charge failed on currency rounding | partly: rounding errors first seen after the rollout (re-check: the item names no version, which the sentence is about) | text; also listed |
| - | E-V-001 | in reason for E-C-001 | (statement in text) | yes | version_split | payment | none | 5xx ratio by version: 1.4.0 0.0 of 4455, 1.5.0 0.6119 of 1202 | partly: shows errors only on 1.5.0; says nothing about rounding | text; also listed |

### Hypotheses

#### Rank 1: payment / deployment_regression
- status: evidence_verified
- confidence: 0.985 high {'verified_share': 1.0, 'scorer_agreement': 1.0, 'coverage': 1.0, 'model_label': 'high', 'contradiction_penalty': 0.0}
- rules: V1 True (all cited IDs exist); V2 True (deployment_regression: E-C-001); V3 True (cause onset 16:09:13Z, symptom onset 16:09:54Z); V4 True (metric anomaly, error origin, platform signature); V5 True (error share 0.6119 on 1.5.0, 0.0000 on older versions); V6 True (allowed; needs human approval)
- mechanism: A rollout of payment-1.5.0 occurred at 2026-12-04T16:09:13Z [E-C-001]. Immediately following, payment service logs began showing '[log line]' errors [E-L-003], returning HTTP 500 on /charge [E-T-002]. Because order calls payment during POST /orders [E-T-002], orders fail with HTTP 502 [E-L-002], causing gateway to fail client requests [E-L-001].
- causality_note: The payment-1.5.0 deployment directly precedes the onset of payment 5xx errors, and version split metrics confirm that only version 1.5.0 exhibits high error rates [E-C-001, E-V-001].
- confirm_by: Check the application error logs for payment-1.5.0 pods to verify the stack trace of the rounding error.
- missing_evidence: ['Code diff for payment refactor currency rounding commit a1b2c3d.']
- action: rollback_deployment on payment: proposed

### Considered changes
- E-C-001: likely_causal: The rollout of payment 1.5.0 introduces the exact version present when payment failures and currency rounding errors begin [E-C-001, E-L-003, E-V-001].

### Answer
- summary: An error was introduced during the payment service rollout from version 1.4.0 to 1.5.0, resulting in currency rounding failures, HTTP 500 errors on payment charges, and cascading failures to order and gateway services.
- symptom_services: ['gateway', 'order']
- uncertainty: The rank-1 hypothesis could be wrong if an external currency configuration database feed was corrupted simultaneously, which would be shown by checking auth/order config maps or external API dependencies.
- recommended_next_step: Roll back the payment deployment to version 1.4.0.
- data_gaps: ['postgres: missing logs and metrics limit visibility into potential database-related issues, though traces point directly to payment application logic errors.']
- evidence_requests: [{'tool': 'get_change_diff', 'service': 'payment', 'detail': 'Fetch git diff for commit a1b2c3d to see the exact currency rounding code change.'}]

### Counts
- hallucinated_dropped: 0
- citations_dropped (dropped_unique): 0
- misplaced_ids: []

### Statements with no citation behind them (filled by Claude, reviewed by TG on 2026-12-08)

| field | statement | note |
|---|---|---|
| uncertainty | a currency configuration database feed might be corrupted; check auth/order config maps | no item in the pack mentions such a feed |
| confirm_by | check payment 1.5.0 logs for the stack trace | a check to run, not a claim |


## Sample 2 (20261205T131005Z, gemini-3.5-flash-lite)

| rank | evidence_id | role | claim | V1 exists | type | service | onset | what the item is | item says the claim? (filled by Claude, reviewed by TG on 2026-12-08) | verifier status |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | E-C-001 | supports | Deployment of payment v1.5.0 occurred right before the incident. | yes | change | payment | 16:09:13 | Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 10 | partly: gives the rollout time; 'right before the incident' needs another item | verified |
| 1 | E-L-003 | supports | Payment logs show charge failed due to a rounding error for currency USD. | yes | log_cluster | payment | 16:09:54 | new ERROR template, payment: charge failed on currency rounding | yes: the template is the rounding message, on payment | verified |
| 1 | E-T-002 | supports | Traces show POST /api/orders failing at payment POST /charge with HTTP 500. | yes | trace | gateway | none | POST /api/orders 502 in 56.222ms; deepest error span is payment.POST /charge | yes: payment POST /charge span is 500 inside POST /api/orders (one trace; claim says 'traces') | verified |
| 1 | E-V-001 | supports | Version split shows payment v1.5.0 has a 0.6119 5xx ratio while v1.4.0 has 0.0. | yes | version_split | payment | none | 5xx ratio by version: 1.4.0 0.0 of 4455, 1.5.0 0.6119 of 1202 | yes: 1.5.0 ratio 0.6119, 1.4.0 ratio 0.0 | verified |
| 1 | E-C-001 | related_change | (no claim) | yes | change | payment | 16:09:13 | Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 10 | n/a: link with no claim; a change of the ranked service | kept |
| 1 | E-C-001 | in mechanism text | (statement in text) | yes | change | payment | 16:09:13 | Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 10 | partly: shows the rollout (commit note names currency rounding), not a bug | text; also listed |
| 1 | E-L-003 | in mechanism text | (statement in text) | yes | log_cluster | payment | 16:09:54 | new ERROR template, payment: charge failed on currency rounding | yes: payment charges fail with the rounding message | text; also listed |
| 1 | E-L-002 | in mechanism text | (statement in text) | yes | log_cluster | order | 16:09:54 | new ERROR template, order: payment returned an HTTP error (status code masked) | yes: order logs an HTTP 500 from payment | text only, not in a citation list |
| 1 | E-L-001 | in mechanism text | (statement in text) | yes | log_cluster | gateway | 16:09:54 | new ERROR template, gateway: order creation failed after a payment request (status code masked) | yes: gateway logs that order returned HTTP 502 | text only, not in a citation list |
| 1 | E-M-001 | in mechanism text | (statement in text) | yes | metric | gateway | 16:11:00 | gateway 5xx ratio (1m rate): mean 0.0 -> 0.0798, max 0.2088 | yes: gateway 5xx ratio rose | text only, not in a citation list |
| 1 | E-M-002 | in mechanism text | (statement in text) | yes | metric | order | 16:11:00 | order 5xx ratio (1m rate): mean 0.0 -> 0.2439, max 0.6337 | yes: order 5xx ratio rose | text only, not in a citation list |
| 1 | E-M-003 | in mechanism text | (statement in text) | yes | metric | payment | 16:11:00 | payment 5xx ratio (1m rate): mean 0.0 -> 0.244, max 0.6337 | yes: payment 5xx ratio rose | text only, not in a citation list |
| - | E-C-001 | in reason for E-C-001 | (statement in text) | yes | change | payment | 16:09:13 | Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 10 | partly: the rollout only; not the error spike | text; also listed |
| - | E-V-001 | in reason for E-C-001 | (statement in text) | yes | version_split | payment | none | 5xx ratio by version: 1.4.0 0.0 of 4455, 1.5.0 0.6119 of 1202 | yes: errors only on 1.5.0 | text; also listed |

### Hypotheses

#### Rank 1: payment / deployment_regression
- status: evidence_verified
- confidence: 0.985 high {'verified_share': 1.0, 'scorer_agreement': 1.0, 'coverage': 1.0, 'model_label': 'high', 'contradiction_penalty': 0.0}
- rules: V1 True (all cited IDs exist); V2 True (deployment_regression: E-C-001); V3 True (cause onset 16:09:13Z, symptom onset 16:09:54Z); V4 True (metric anomaly, error origin, platform signature); V5 True (error share 0.6119 on 1.5.0, 0.0000 on older versions); V6 True (allowed; needs human approval)
- mechanism: A rollout of payment v1.5.0 introduced a currency rounding bug [E-C-001]. When payment processes charges, it fails with a rounding error for currency USD [E-L-003] and returns HTTP 500 [E-L-002]. This causes order requests to fail with HTTP 502 [E-L-001] and increases the 5xx error ratios on order, payment, and gateway [E-M-001, E-M-002, E-M-003].
- causality_note: The rollout of payment v1.5.0 directly precedes the appearance of rounding error logs and 5xx errors originating in the payment service spans.
- confirm_by: Check payment service logs for currency rounding exceptions associated with version 1.5.0.
- missing_evidence: []
- action: rollback_deployment on payment: proposed

### Considered changes
- E-C-001: likely_causal: The rollout of payment v1.5.0 directly precedes the 5xx error rate spike in payment and version split metrics show high error rates exclusively on v1.5.0 [E-C-001, E-V-001].

### Answer
- summary: Following a deployment rollout of payment v1.5.0, payment service began returning HTTP 500 errors due to a currency rounding error, causing upstream failures in order and gateway.
- symptom_services: ['gateway', 'order']
- uncertainty: The rank-1 hypothesis could be wrong if the currency rounding issue is triggered by upstream malformed payloads rather than the code change in v1.5.0, which would be shown by payload inspections.
- recommended_next_step: Roll back the payment deployment to version 1.4.0.
- data_gaps: ['postgres logs and metrics are missing, which limits visibility into potential database-level interactions during payment processing.']
- evidence_requests: [{'tool': 'get_change_diff', 'service': 'payment', 'detail': 'Inspect the code diff for payment v1.5.0 currency rounding changes to confirm the exact trigger.'}]

### Counts
- hallucinated_dropped: 0
- citations_dropped (dropped_unique): 0
- misplaced_ids: []

### Statements with no citation behind them (filled by Claude, reviewed by TG on 2026-12-08)

| field | statement | note |
|---|---|---|
| causality_note | the rollout precedes rounding logs and 5xx errors originating in payment spans | no ID given, although the prompt asks for one |
| uncertainty | malformed upstream payloads could be the trigger | no item in the pack mentions payloads |
