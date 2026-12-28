# The executor

Owner: SK. Code: `backend/executor/`. Identity: `roottrace-executor` ([rbac.md](rbac.md)).
Hackathon prototype: it acts only on a person's approval.

It runs two actions in namespace `shop`:

- `rollback_deployment`: roll a ShopLite Deployment back to its previous ReplicaSet, like
  `kubectl rollout undo`;
- `revert_configmap`: put back the earlier values of a service's ConfigMap, then restart
  that service's Deployment. See "ConfigMap revert".

Restart and scale on their own are refused. The executor is a library plus an operator CLI;
it has no endpoint of its own. The RootTrace worker runs it in-process: see "Wiring (merged
Dec 11)". The CLI's `dry-run` and `execute` examples below are for rollback.

```
make executor-dry-run DEPLOY=payment          # server-side dry run, changes nothing
make executor-test                            # unit tests (fake API server)
make executor-verify DEPLOY=payment           # recovery check, read-only (see Verification)
cd backend && uv run python -m executor dry-run --deployment payment --out /tmp/a.json
cd backend && uv run python -m executor execute --action-file /tmp/a.json --token <token>
```

## Settings

| Variable | Meaning |
|---|---|
| `RT_APPROVAL_HMAC_KEY` | The API signs approvals with it and the executor verifies them, so both processes need the same value. The executor wants at least 32 bytes and refuses to `execute` without it. It never uses the random per-process key that `app/config.py` makes up when the variable is unset. |
| `RT_EXECUTOR_KUBECONFIG` | Default `secrets/roottrace-executor.kubeconfig` (from the repo root). Token kubeconfigs only. Tokens last 24 h: `make rbac-tokens`. |
| `RT_DATABASE_URL` | Where the audit records go. |

## The rollback action

The executor takes an `actions` row as `app/actions` has it: the ORM object, the API's
`ActionOut`, or a dict with the same fields. It reads six of them and ignores the rest.

```json
{
  "id": "11111111-1111-4111-8111-111111111111",
  "incident_id": "INC-0001",
  "action_id": "rollback_deployment",
  "target": "payment",
  "params": {},
  "dry_run_diff": {
    "resource": "Deployment/payment",
    "namespace": "shop",
    "expected": {
      "from_revision": 2,
      "from_images": {"payment": "shoplite:payment-1.5.0"},
      "to_revision": 1,
      "to_images": {"payment": "shoplite:payment-1.4.0"}
    }
  }
}
```

- `id`: `actions.id`, a lower-case hyphenated UUID. It marks the rollback in the cluster.
- `action_id`: the catalog entry, `rollback_deployment` here or `revert_configmap` (below).
  Every other value is refused with "type not allowed".
- `params`: `{}`.
- `dry_run_diff`: empty before the dry run, then `DryRunResult.ui_diff()` stored unchanged
  (it also has `from_revision`, `to_revision`, `replicas`, `changes`, `warnings`).
- `dry_run_diff.expected`: required to execute, exactly these four keys. Revisions are JSON
  integers; images map container name to image. Being inside `dry_run_diff`, it is covered
  by the action hash.
- `dry_run_diff.namespace` and `.resource`: refused if they name anything but
  `Deployment/<target>` in `shop`.

## Approval token

The executor has no crypto of its own. It uses MS's code (shown here for a rollback; a
revert's hash covers its own `expected` block, see "ConfigMap revert"):

- hash: `app.actions.hashing.compute_action_hash`, over MS's canonical payload: `id`,
  type `rollback_deployment`, namespace `shop`, kind `Deployment`, name (`target`), `params`
  (must be `{}`) and `dry_run_diff.expected`. `incident_id` and the rest of `dry_run_diff`
  (`changes`, `warnings`) are not covered; what the cluster must match is in `expected`.
  MS's hash refuses any other type or target, so the target checks run before it;
- token: `app.actions.tokens.verify_approval_token` (v2, what `issue_approval_token` makes:
  signature, claims incl. `approver`, expiry, action id, action hash), given the hash
  recomputed from the action as it was passed in.

The approver in the audit record is the token's `user_id`.

## What the worker calls

```python
from executor.__main__ import build_executor

executor = build_executor()
preview = executor.dry_run(row)              # job dry_run_action; row: status proposed
row.dry_run_diff = preview.ui_diff()         # and status dry_run_done, if preview.ok
# POST /api/actions/{id}/approve stores the token on the row; the worker consumes it
result = executor.execute(row, token, fence=fence)   # job execute_action; up to ~180 s
observation = executor.observe_action(row)   # job reconcile_action; reads only
```

None of them raises for a refusal. `execute` re-raises the fence's `Fenced` (after its
audit record); `observe_action` raises `ObserveError` when the state is unknown.
`preview.action_hash` is the value the approval recomputes.

- **The executor refuses rows whose status is `cancelled`, `blocked`, `rejected` or `expired`** (`status_not_allowed`). `approved` and `executing` run. A token alone stays valid after a cancel, so the API and `claim_job` check the status before the worker calls execute.
- The token lives on the row only between approve and claim (MS's columns, never returned by the API, never in `jobs.payload`, logs or audit records); the executor gets it as an argument and does not store it.
- Only the worker needs the executor kubeconfig. The API must not have it just to read.

### Dry run

Reads the Deployment and the ReplicaSets it owns (by owner uid), takes the highest
revision below the current one, and sends the patch with `dryRun=All`. The diff is
computed from the server's answer: images, env (secret-looking values redacted), template
annotations, replicas, every other template field that differs, and warnings.

The patch is the JSON patch of `kubectl rollout undo` (replace `/spec/template` with the
old template minus `pod-template-hash`, and the Deployment annotations), plus:

- `roottrace.io/action-id: <id>` on the template;
- `roottrace.io/commit: rollback to revision N by RootTrace action <id>`, which the change
  watcher records as the change's commit;
- a leading `test` on `metadata.generation`, so it only applies to the spec that was read.

Replicas are never patched. Because of the two annotations, a rollback creates a **new**
ReplicaSet and revision instead of reusing the old one.

### Execute

After the token, two checks against `expected`, repeated if the patch has to be retried:

1. the Deployment is still at `from_revision` with `from_images` (`stale_approval`);
2. the previous ReplicaSet, whose template the patch restores, is revision `to_revision`
   with `to_images` (`rollback_target_changed`).

Then the PATCH, the only request that changes anything, inside the worker's fence (below),
and a wait of up to 180 s for the rollout, outside it. `outcome` is `succeeded`, `timeout`,
`failed`, `superseded`, `in_progress`, `indeterminate` or `refused`:

- `refused`: nothing was sent;
- `indeterminate`: the PATCH may have landed and nothing says whether (code
  `outcome_unknown`: no answer, and the Deployment could not be read or does not carry the
  action id yet; `fence_commit_failed`: sent, but the fence could not record it). It is
  never sent again; the worker reconciles with `observe_action`;
- every other outcome: the patch was applied, once.

A 409/422 answer means the API server refused the patch because the Deployment changed
after it was read: nothing was applied, so it is read and checked again (at most 3 times).
A PATCH without an answer is never re-sent.

The same action `id` never rolls twice. In one process the first result is returned.
Another process finds the id on a ReplicaSet and reports it with `replayed: true`
(no duration). A replay still needs a valid, unexpired token.

The action-id annotation stays on the template until something replaces it.

### Refusal codes

| Code | When |
|---|---|
| `type_not_allowed` | anything but `rollback_deployment` or `revert_configmap`: delete, scale, restart, ... |
| `malformed_action` | a missing or wrongly typed field; no proper `expected` block; a dry run of another Deployment |
| `namespace_not_allowed`, `kind_not_allowed` | not `shop`; not a Deployment (rollback) or a ConfigMap (revert) |
| `deployment_not_allowed` | not a ShopLite service in `deploy/shop` (postgres is not one) |
| `config_*` | a revert's change, values, target or live ConfigMap do not check out (see "ConfigMap revert") |
| `scale_to_zero`, `params_not_allowed` | `params.replicas` 0 or a Deployment at 0; any params |
| `status_not_allowed` | row status is cancelled, blocked, rejected or expired |
| `key_missing` | no usable `RT_APPROVAL_HMAC_KEY` |
| `unsigned`, `bad_signature`, `malformed_token`, `token_expired`, `action_mismatch`, `hash_mismatch` | the token |
| `action_id_reused` | this id already ran a different action |
| `audit_unavailable` | the audit log cannot be reached: nothing is changed |
| `stale_approval` | the Deployment is no longer at `from_revision` / `from_images` |
| `rollback_target_changed` | the previous ReplicaSet is not `to_revision` / `to_images` |
| `no_previous_revision`, `same_template`, `history_limit_too_low` | nothing to roll back to |
| `paused`, `not_settled` | paused, or the controller has not caught up |
| `kubernetes_error` | the API server refused or was unreachable (401: `make rbac-tokens`) |
| `fence_unavailable` | the worker's fence could not be taken (not `Fenced`, e.g. database down): nothing was sent |
| `fenced` | audit only: the fence raised `Fenced`, nothing was sent, and `Fenced` is re-raised to the worker |

## ConfigMap revert

`revert_configmap` works on `catalog-config`, `order-config`, `payment-config` and
`inventory-config` only (`backend/app/actions/catalog.py`, `deploy/rbac/executor.yaml`).
Code: `executor/configmap.py` and `app/actions/configmap.py`.

**When it is offered.** The cause must have category `config_error` and cite exactly one
ConfigMap change that the change watcher recorded. The old values come from that record,
never from the model or the client. Only replaced values can be put back. It is refused when
a key was deleted, when a value is missing, redacted or looks like a secret, or when the
ConfigMap was recreated or changed since.

**Dry run.** Reads the live ConfigMap and its Deployment, sends the change with
`dryRun=All`, and shows each key with its current and restored value. The approval hash
covers the ConfigMap's identity and resource version, the key changes and the Deployment's
identity, generation and revision.

**Execute.** Two PATCHes, each inside its own fence (`patch_sent_at`, then
`restart_sent_at`): the ConfigMap values, then a restart of the Deployment. Between them the
executor reads both again. If anything differs, or the restart is refused or does not roll
out, the old values stay and the action is marked `failed` with `configmap_restored: true`,
`restart_confirmed: false` and `needs_inspection`: a person has to look. A PATCH without an
answer is not sent again; the worker reconciles by reading the cluster.

**Verification** uses the same error, latency and alert conditions as a rollback. In place
of the image check, the restored values and the restarted Deployment are checked.

The API contract is in [configmap-action-api.md](configmap-action-api.md). Its tests use a
fake cluster.

**Live test (2026-12-27, INC-0034).** From the team's test notes; the repo holds no record
of this run.

- Fault: `PAYMENT_TIMEOUT_MS` changed from 1500 to 40 in `order-config`.
- Diagnosis: order, config error, high confidence, `gemini-3.5-flash-lite`, 4 supporting
  items, 0 against.
- The dry run warned that order restarts. A person approved at 20:45:32 IST.
- Verified at 20:47:27 IST: order and gateway healthy for 30 s, about 5 minutes after the
  first alert.

Limits: this was one run, and the restored value was not read back separately with
`kubectl`.

## Audit

Every `dry_run`, `execute` and `observe_action` call, refused or not, writes one record
through:

```python
class AuditSink(Protocol):
    def ready(self) -> bool: ...                    # False: execute refuses to act
    def write(self, record: AuditRecord) -> None: ...  # store durably, or raise
```

`AuditRecord`: `at` (aware datetime), `operation` (`dry_run`|`execute`|`observe`), `action_id`
(the row's `id`), `type` (the row's `action_id`), `target` (`shop/Deployment/payment`), `outcome` (`ok`, `succeeded`, `replayed`,
`timeout`, `failed`, `superseded`, `in_progress`, `indeterminate`, `refused`, `error`;
observe: `observed` or `unknown`), `code`, `reason`,
`approver` (only from a token that passed every check), `action_hash`, `actor`
(`executor`). In a refused call, `action_id`, `type` and `target` come from unvalidated
input, cut to 64 characters.

`DbAuditSink` (the default) logs the record and appends it with `app.core.audit.record`:
`actor="executor"`, `entity="action"`, `entity_id=action_id`, `event` =
`action.dry_run`, `action.executed`, `action.blocked` for any refusal (including
`fenced`), `action.observed` for every observation (its reason lists `applied`, `current`,
`revision`, `rollout_complete`, `images_match`); the rest is the payload. It commits in its own transaction. `LogAuditSink` only logs. A write that fails
sets `audited=False` on the result.

## Manual rollback test without the API

`dry-run --out` writes a row with `incident_id` `cli`. A test helper signs it with MS's
`issue_approval_token`, and no production module may import the helper. With
`RT_APPROVAL_HMAC_KEY` set, an operator who has read the dry-run diff can sign for five
minutes (the audit record names a fixed test user id):

```
cd backend
uv run python -m executor dry-run --deployment <name> --out /tmp/a.json
TOKEN=$(uv run python -c 'import json; from executor.tests.signing import sign; from executor.settings import ExecutorSettings; print(sign(json.load(open("/tmp/a.json")), ExecutorSettings().approval_hmac_key.get_secret_value()))')
uv run python -m executor execute --action-file /tmp/a.json --token "$TOKEN"
```

This bypasses the typed approval in the UI: use it to test the executor, not to remediate.
Check the diff first. "Previous" means the revision before this one, which after an
experiment run can be the bad version.

## Live test (Dec 7, rollback only)

On the kind cluster `kind-roottrace`, Deployment `shop/catalog` only, through the CLI, with
the real signing key and the test signing helper. Times are UTC. Action id
`4e56d5a3-9bcf-41f6-87bb-37ba901d6d62`. This tested the executor alone: no UI approval, no
API call, and the `status` values were set by hand in the action file.

**New since the sections above: `execute` now reads `status`.** A row that is `cancelled`,
`blocked`, `rejected` or `expired` is refused with `status_not_allowed`, even with a valid
token. This replaces "The executor does not read `status`" under "What the API calls".

- It judges the row it is given, so the caller must pass a freshly read one.
- It is a deny list: any other status, or none (the CLI's action file), is not refused for it.
- An action that already ran still returns its first result, whatever its status says now.
- `rejected` and `expired` are not in `ACTION_STATUSES` today; they are guarded in advance.

### Rollback

| Step | Result |
|---|---|
| Before the test | revision 3, `shoplite:catalog-2.3.0` |
| Setup: `kubectl patch` to 2.3.1 (16:38:50) | revision 4; watcher row at 16:38:51 |
| Dry run (16:39:10, 1.6 s wall) | 4 -> template of 3, `catalog-2.3.1` -> `catalog-2.3.0`, replicas 1 unchanged, no warnings |
| `expected` | from 4 `{"catalog": "shoplite:catalog-2.3.1"}`, to 3 `{"catalog": "shoplite:catalog-2.3.0"}` |
| Execute (16:40:13) | `succeeded`, revision 5, ReplicaSet `catalog-5d95c7554d`, `duration_s` 12.1 (14.4 s wall) |
| Same action and token again (16:40:28) | `succeeded`, `replayed: true`, same revision and ReplicaSet, `duration_s` null, 1.6 s wall |
| After | generation still 5, history 3, 4, 5, one pod 1/1 Ready on 2.3.0, 0 restarts |
| Watcher row (16:40:15) | `rollout`, revision 5, 2.3.1 -> 2.3.0, commit `rollback to revision 3 by RootTrace action 4e56d5a3-...` |

The repeat was a second CLI process, so it was recognised from the ReplicaSet annotation.
Returning the stored result within one process is covered by the unit tests only.

### Refusals

All 14 exited 3, changed nothing (still revision 4, generation 4) and wrote an
`action.blocked` audit row. "Valid token" means signed for the altered action.

| Case | Code | audit_log id |
|---|---|---|
| no token | `unsigned` | 6 |
| `not-a-token` | `malformed_token` | 7 |
| signed with another key | `bad_signature` | 8 |
| expired an hour ago | `token_expired` | 9 |
| token of another action id | `action_mismatch` | 10 |
| action edited after signing | `hash_mismatch` | 11 |
| `expected.from_revision` 3, valid token | `stale_approval` | 12 |
| `expected.to_revision` 2, valid token | `rollback_target_changed` | 13 |
| `expected.to_images` 2.2.0, valid token | `rollback_target_changed` | 14 |
| type `delete`, valid token | `type_not_allowed` | 15 |
| type `scale`, replicas 0, valid token | `type_not_allowed` | 16 |
| rollback with `params.replicas` 0, valid token | `scale_to_zero` | 17 |
| namespace `default`, valid token | `namespace_not_allowed` | 18 |
| status `cancelled`, valid token | `status_not_allowed` | 19 |

The dry run is audit row 5, the rollback row 20 (`action.executed`, `succeeded`) and the
repeat row 21 (`action.executed`, `replayed`). The test approver id is on rows 12-14 and
19-21, where the token passed; it is null on the others.

## Verification

Code: `executor/verify.py` (logic), `executor/verify_job.py` (database and job glue). The pod
and image condition below is the rollback's; see "ConfigMap revert" for the other. After a
successful execute it looks for recovery. It only reads, with the **roottrace-reader**
identity (`RT_K8S_KUBECONFIG`), Prometheus, and RootTrace's `alerts` table. The worker runs
it as job `verify_action`: see "Wiring (merged Dec 11)".

```
make executor-verify DEPLOY=payment [SINCE=<ISO>] [ARGS="--interval 10 --stable 30 --timeout 120"]
cd backend && uv run python -m executor verify --deployment payment --since <ISO> \
    [--services a,b] [--first-alert <ISO>] [--image <image>] [--out record.json]
```

The CLI writes two audit records and nothing else. Exit status: 0 verified, 4 not_verified,
5 unknown. It has no action row, so `verified` there only means "healthy now".

### Success spec

The action catalog defines no success query, so this default applies. All of it must hold, in
one check, for every service checked:

| Condition | Source |
|---|---|
| 5xx ratio < 1% | `ERROR_RATIO_Q` (`app/telemetry/collect.py`, `prom.error_ratio` in `queries.yaml`): the `HighErrorRate` expression for one service, plus `or ... * 0` so that no 5xx reads as 0 and not as no data |
| p95 < 0.8 s | `LATENCY_P95_Q`: the `LatencyP95High` expression for one service; 0.8 is read from the rule file |
| no `HighErrorRate` or `LatencyP95High` firing | `GET /api/v1/alerts` (pending does not count) |
| no `OOMKilled`, `CrashLoopBackOff` or `ProbeFailing` firing | `alerts` rows with source `k8s`. Manual alerts are ignored: nothing resolves them |
| target's pods: as many as `spec.replicas` (at least 1) Ready on `to_images`, none other | Deployment and pods; terminating pods are skipped |

Services checked: the target and every service that calls into it, directly or not, from
`app/telemetry/topology.yaml` (payment: payment, order, gateway).

The conditions must hold for `RT_VERIFY_STABLE_S` without a break. One bad or unreadable check
restarts the window, and so does a gap of more than two intervals between checks.

### Settings

| Variable | Default | Meaning |
|---|---|---|
| `RT_VERIFY_INTERVAL_S` | 30 | between checks (5 to 300; 10 for the demo) |
| `RT_VERIFY_STABLE_S` | 60 | how long everything must hold |
| `RT_VERIFY_TIMEOUT_S` | 300 | give up after this, from the start of verification |
| `RT_TELEMETRY_SOURCE` | live | `bundle:...`: `unknown`, "replay: no live telemetry", nothing is polled |

Stable and interval must not exceed the timeout.

### Outcomes and status mapping

| Outcome | When | Action status | Hypothesis status |
|---|---|---|---|
| `verified` | the spec held for the stable window | `verified` | `confirmed_by_remediation` |
| `not_verified` | at the deadline something was known to be bad (the reason names service, metric, last value); or the execute outcome was not `succeeded` ("action did not complete") | `verification_failed` | `remediation_inconclusive` |
| `unknown` | data was missing: Prometheus or the cluster unreadable, no series for a checked service, replay | `verification_failed` | `remediation_inconclusive` |

Inconclusive carries the next step "check the other ranked hypotheses; rollback may not be the
fix". `unknown` never maps to green.

No traffic means no series (probe routes are not counted), so **with the load generator
stopped the result is `unknown`**.

Verification shows that the services were healthy after the action, not that the action is why.
A problem that ends by itself, or that any pod restart clears, also reads as recovered.

### Audit

Two records per verification: `action.verification_started`, then `action.verified` or
`action.verification_failed` (outcome and reason in the payload). A job that is retried after a
database error can repeat a record.

### What is stored, and what the UI should show

`actions.verification` holds one JSON object, updated after every check: `outcome` (null while
running), `reason`, `started_at`, `deadline_at`, `finished_at`, `next_check_at`,
`healthy_since`, `interval_s`, `stable_s`, `timeout_s`, `spec_source`, `thresholds`, `promql`
(service -> metric -> query), `baseline` (median, max, points over the 30 minutes before the
first alert), `baseline_window`, `samples` (`at`, `service`, `err_ratio`, `p95_s`, `alerts`),
`checks` (`at`, `healthy`, `problems`, `pods_ready`, `pods_wanted`), `blockers`,
`action_status`, `hypothesis_status`, `next_step`, `request`, `audited`.

For SU (today's `VerificationPanel` prints each key as raw JSON):

- while `outcome` is null: "Verifying", neutral colour, a countdown to `deadline_at`, and, once
  `healthy_since` is set, "healthy for N of `stable_s` s";
- per service: the latest sample against `thresholds`, next to the `baseline` median; link
  each value to Prometheus with its `promql`; a null value is "no data", not 0;
- at the end: the outcome and `reason`. Green only for `verified`. `unknown` and
  `not_verified` are not green and show `next_step`.

The baseline is for people only; it never changes the outcome.

## Wiring (merged Dec 11)

MS's `feat/approval-contract` runs the executor in-process in the worker
(`backend/app/workers/handlers.py`, one `build_executor()` per job). The flow:

| Step | Route or job | What happens |
|---|---|---|
| 1 | `POST /api/actions/{id}/dry-run` -> job `dry_run_action` | `executor.dry_run(row)`; stores `ui_diff()` in `dry_run_diff`, `action_hash`, status `dry_run_done` (a refusal stays `proposed`) |
| 2 | `POST /api/actions/{id}/approve` (approver, typed target) | MS recomputes the hash, issues the v2 token and stores it on the row (`approval_token`, `approval_token_expires_at`); the response never contains it. Status `approved` |
| 3 | `POST /api/actions/{id}/execute` -> job `execute_action` (1 attempt) | status `executing` |
| 4 | worker claims the job | `claim_job` takes the token off the row in the same transaction and mints a `lease_token` |
| 5 | `execute_action` | `executor.execute(row, token, fence=action_patch_fence(sessions, id, lease_token))` |
| 6 | `reconcile_action` (only after `indeterminate`) | `observe_action(row)` |
| 7 | `verify_action` (after `succeeded`, or a reconcile that confirms it) | `run_verify_job`: see Verification |

**The fence** (`app.actions.fencing.ActionExecutionFence`): entering it takes
`SELECT ... FOR UPDATE NOWAIT` on the row and checks status `executing`, the worker's
`lease_token` and `patch_sent_at IS NULL`, else raises `Fenced`; a clean exit sets
`patch_sent_at` and commits, an exception exit rolls back. The executor runs every check
(token, hash, policy, status, audit, `expected` state) before it, holds it around the one
PATCH and nothing else (not the rollout wait), and leaves it cleanly when the PATCH got no
answer, so `patch_sent_at` records that it may have landed. A replay (the action id is
already in the cluster) never enters it. Without a fence (CLI) the same code runs under
`nullcontext()`. A ConfigMap revert has a second fence around its restart PATCH
(`restart_sent_at`).

**Does the reason still stand?** `app.actions.reason` runs at approve, at execute and last in
the fence; the two checks on the cluster (the last two below) also run on the dry run's result.
It refuses when:

- the action's cause was rejected, corrected to something else (another service than the
  target, or another category in the same service) or is `unsupported`;
- since the action was proposed, a person confirmed another cause of the incident, or rejected
  or corrected the same cause where another run gave it;
- a newer investigation replaced the answer (below), or the action's own one did not finish;
- the incident is resolved;
- the rollback would bring back a version that an earlier rollback took off the same service
  (below);
- the target's pod template was changed after the investigation looked at it (below);
- for a ConfigMap revert: the policy no longer allows it, the recorded change no longer
  checks out, or the ConfigMap was changed by something else after the investigation.

It locks the incident's hypotheses, its investigations and the incident `FOR SHARE`, in that
order after the action row, and the fence keeps those locks until the PATCH is answered: a
rejection that is being saved is waited for and counts, a later one waits for the PATCH.

*Newer investigations* (`app.reviews.newer_runs`, also used for reviews): only a newer answer
that says something different replaces an older one.

| The newer run | The older action and its approval |
|---|---|
| still going, failed, degraded | stay valid |
| rank 1 `unsupported` or `unknown`, not reviewed | stay valid |
| rank 1 supported, same service and category | stay valid |
| rank 1 supported, a different cause or `no_clear_fault` | refused |
| a person rejected its rank 1, the same cause as the older one | refused |
| a person rejected its rank 1, a different cause | stay valid |
| a person corrected its rank 1 to a different cause | refused |
| a person corrected its rank 1 to the older cause | stay valid |

The older run's hypotheses can be reviewed for as long as no newer answer replaced it.

*Versions already removed:* after a rollback, "the previous version" is the bad one. The images
the dry run would go to (`expected.to_images`) are compared with the images that earlier
rollbacks of the service left (`expected.from_images`), if their change reached the cluster and
the rollback was verified or belongs to the same incident. When both sides of an earlier
rollback ran the same image (only settings differed), only the revision it left is refused. A
refused dry run leaves the action `proposed` with `dry_run_diff`
`{"refused": "version_already_removed", "reason": ...}`. A version removed by a verified
rollback is refused for good: release it again with a normal deployment.

*Changed since the investigation* (`service_changed`, "The service changed after this
investigation. Run it again."): the change watcher recorded a `rollout` or `restart` of the
target's Deployment after the investigation was queued. That is any edit of the pod template:
the console's Clear, a release, `kubectl rollout restart`. Scaling, status changes and pods
that crash and restart are not. A refused dry run stores `service_changed` the same way.

- Approve and execute answer 409 `action_reason_gone` with a sentence and a `rule`. The action
  becomes `blocked`, its token is cleared, `result` holds the reason, and the audit log gets
  `action.blocked` from `system` with `attempted` and the person in `actor_user_id`.
- In the worker nothing is sent and the action becomes `failed` (table below). The executor
  audits it as `action.blocked`, code `fenced`, with the same sentence as reason.
- Once the PATCH was sent the check is never made again: reconcile and verification finish.
- The operator CLI has no fence, so it does not make this check.

**What the API tells the UI.** Every action in a response has three read-only fields, computed on
each read by the same check, without locks: `still_allowed` (can it still be approved or run now),
`not_allowed_reason` (one sentence, null when allowed) and `newer_run_note` (a sentence while the
action is open and the newest run after its own ended without a supported answer, else null).

**Known limits**

- *Changes are only known from the change watcher.* Keep `make rt-watcher` running. Without it no
  `change_events` rows appear and a Clear before the approval is not noticed (the executor still
  refuses a Deployment that changed after the dry run). A change made while the watcher was down
  may be dated when it was noticed, which refuses an action it should not: run the
  investigation again. A replayed bundle is judged by when the run was queued, not by the
  recording's age.
- *Re-run after Clear.* The new run's evidence can still show the bad release, and Clear is older
  than it, so it can suggest a rollback that would restore that release. Read the dry run's diff.
- *A mistaken rollback that was verified* still blocks the version it removed.
- *A rollback whose worker died while sending, with the cluster then unreadable,* does not count as
  having removed a version, so another rollback could bring it back.
- *`still_allowed` can be true and the action still refused:* the signing key changed (execute
  answers `approval_token_invalid`), or the Deployment changed without the watcher seeing it
  (the worker fails it, nothing is sent).
- *Revision numbers restart when a Deployment is recreated,* so an earlier settings-only rollback
  can refuse a good revision with the same number.
- *Reading actions costs about ten queries per action.* Fine for a demo's few rows.
- *The locks last as long as the PATCH.* If the API server is slow, reviews of the incident,
  Re-run, investigation steps and new alerts (all alert intake) wait for it. The timeout is 10 s
  each to connect, to send and to wait for an answer, so usually 10 to 20 s at worst; an answer that
  trickles in has no total limit. Reads do not wait. `make rt-worker` starts three threads;
  do not lower it (`CONCURRENCY=1`): with one thread an approved action also waits for a running
  investigation to end.
- *A resolved incident is not reopened.* A new firing of the alert opens a new incident with its own
  investigation. But if the same firing (same start time) is reported again after the incident was
  resolved, the incident stays resolved: Re-run works on it, and every approval is refused.

**What the worker does with the result** (`execute_action_handler`):

| Executor | Action |
|---|---|
| `succeeded` | `executed`, `executed_at`, job `verify_action` queued (`verify:<id>:0`) |
| `indeterminate` | stays `executing`, lease cleared, job `reconcile_action` queued (`reconcile:<id>`) |
| `refused` | `failed` |
| `timeout`, `failed`, `superseded`, `in_progress` | `failed` with `executed_at` (applied, not verified) |
| raises `Fenced`, `patch_sent_at` NULL | `failed`, code `fenced_lock_contention`, or `action_reason_gone` when the reason went away |
| raises `Fenced`, `patch_sent_at` set | `indeterminate`, code `fenced_after_patch`, reconcile queued |
| raises `Fenced`, lease or status changed meanwhile | left as the newer owner set it |
| raises anything else | `indeterminate`, code `execution_error`, reconcile queued; the job fails |

`actions.result` is `result.to_dict()`. The execute job is never retried. A ConfigMap
revert that stops half way is `failed`, with the two step results (see "ConfigMap revert").

**Reconcile** (`reconcile_action_handler`; the fields and rules below are for a rollback, and
a revert is judged on both of its steps): `app.actions.fencing.default_observe_action`
finds `executor.service.observe_action`, which builds an executor and calls
`Executor.observe_action(row)`. It reads the Deployment and its ReplicaSets with the
executor identity and returns MS's `Observation`:

| Field | Meaning |
|---|---|
| `applied` | the action id is on the Deployment template or on a ReplicaSet it owns |
| `current` | the Deployment template still carries this action id (nothing replaced it) |
| `revision` | the Deployment's current revision |
| `images` | container -> image of the current template |
| `rollout_complete` | observedGeneration caught up, all replicas updated and available |
| `observed_at` | the executor's clock |

The worker compares `images` with `dry_run_diff.expected.to_images` itself:
all four true and equal -> `executed` + `verify_action`; not `applied` -> `failed`
(needs inspection); anything else -> `failed` (needs inspection). `ObserveError` (Deployment
missing, API server unreachable, an action the executor does not run) -> `result.outcome`
`unknown`, status unchanged, the reconcile job retried with backoff. After its last attempt
nothing makes the action terminal: it stays `executing` with outcome `unknown` (MS's side).

**What `run_verify_job` does** (`verify_action` only calls it):

- `actions.verification` after every check; the next check is queued with `run_after` and the
  dedupe key `verify:<id>:<n>`, so no worker is held for five minutes;
- at the end, `actions.status` (`verified` / `verification_failed`), and `actions.verified_at`
  **only when verified**;
- `hypotheses.status`, only from `evidence_verified`, `human_confirmed` or `human_corrected`
  (a rejection made meanwhile stands), and never green when the hypothesis names another
  service than the action's target (a correction);
- events `action.verified` or `action.verification_failed`, `hypothesis.updated`, and
  `action.updated` after every check (the one the UI listens to today).

`action.verification_failed` is not in `domain.EVENT_NAMES`. Nothing checks names against that
list, and `test_blueprint.py` pins it, so adding it is MS's call. Incident status is not
touched.

If the worker gives up on a verify job (3 attempts), the action stays `executed` with `outcome` null:
not green, and no verdict.
