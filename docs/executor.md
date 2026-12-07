# The executor

Owner: SK. Code: `backend/executor/`. Identity: `roottrace-executor` ([rbac.md](rbac.md)).
Hackathon prototype: it acts only on a person's approval.

It does one thing: roll back a ShopLite Deployment in namespace `shop` to its previous
ReplicaSet, like `kubectl rollout undo`. It is a library plus an operator CLI; it has no
endpoint of its own.

```
make executor-dry-run DEPLOY=payment          # server-side dry run, changes nothing
make executor-test                            # unit tests (fake API server)
cd backend && uv run python -m executor dry-run --deployment payment --out /tmp/a.json
cd backend && uv run python -m executor execute --action-file /tmp/a.json --token <token>
```

## Settings

| Variable | Meaning |
|---|---|
| `RT_APPROVAL_HMAC_KEY` | The API signs approvals with it and the executor verifies them, so both processes need the same value. The executor wants at least 32 bytes and refuses to `execute` without it. It never uses the random per-process key that `app/config.py` makes up when the variable is unset. |
| `RT_EXECUTOR_KUBECONFIG` | Default `secrets/roottrace-executor.kubeconfig` (from the repo root). Token kubeconfigs only. Tokens last 24 h: `make rbac-tokens`. |
| `RT_DATABASE_URL` | Where the audit records go. |

## The action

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
- `action_id`: the catalog entry, exactly `rollback_deployment`. Every other value is
  refused with "type not allowed".
- `params`: `{}`.
- `dry_run_diff`: empty before the dry run, then `DryRunResult.ui_diff()` stored unchanged
  (it also has `from_revision`, `to_revision`, `replicas`, `changes`, `warnings`).
- `dry_run_diff.expected`: required to execute, exactly these four keys. Revisions are JSON
  integers; images map container name to image. Being inside `dry_run_diff`, it is covered
  by the action hash.
- `dry_run_diff.namespace` and `.resource`: refused if they name anything but
  `Deployment/<target>` in `shop`.

## Approval token

The executor has no crypto of its own. It uses MS's code:

- hash: `app.actions.hashing.compute_action_hash` (`id`, `incident_id`, `action_id`,
  `target`, `params`, the whole `dry_run_diff`);
- token: `app.actions.tokens.verify_approval_token` (what `issue_approval_token` makes:
  signature, claims, expiry, action id, action hash), given the hash recomputed from the
  action as it was passed in.

The approver in the audit record is the token's `user_id`.

## What the API calls

```python
from executor.__main__ import build_executor

executor = build_executor()
preview = executor.dry_run(row)              # row: status proposed
row.dry_run_diff = preview.ui_diff()         # and status dry_run_done, if preview.ok
# POST /api/actions/{id}/approve computes the hash and returns approval_token
result = executor.execute(row, approval_token)   # blocks up to about 180 s
```

Neither call raises for a refusal. `actions.action_hash` can be left for the approval to
fill; `preview.action_hash` is the same value.

- **The executor does not read `status`.** A token stays valid after the action is
  cancelled. Before `execute`, the caller must check that the row is still `approved`
  (`app.actions.tokens.verify_action_token` does that).
- Execute: store `result.to_dict()` in `actions.result` the first time. Run it from a job,
  not a request handler. The token is never stored or logged.
- Only the process that executes needs the executor kubeconfig. The API must not have it
  just to read.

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

Then apply, and wait up to 180 s for the rollout. `outcome` is
`succeeded`, `timeout`, `failed`, `superseded`, `in_progress` or `refused`; all but
`refused` mean the patch was applied (`failed` with code `outcome_unknown`: it may have
been).

The same action `id` never rolls twice. In one process the first result is returned.
Another process finds the id on a ReplicaSet and reports it with `replayed: true`
(no duration). A replay still needs a valid, unexpired token.

The action-id annotation stays on the template until something replaces it.

### Refusal codes

| Code | When |
|---|---|
| `type_not_allowed` | anything but `rollback_deployment`: delete, scale, restart, ... |
| `malformed_action` | a missing or wrongly typed field; no proper `expected` block; a dry run of another Deployment |
| `namespace_not_allowed`, `kind_not_allowed` | not `shop`, not a Deployment |
| `deployment_not_allowed` | not a ShopLite service in `deploy/shop` (postgres is not one) |
| `scale_to_zero`, `params_not_allowed` | `params.replicas` 0 or a Deployment at 0; any params |
| `key_missing` | no usable `RT_APPROVAL_HMAC_KEY` |
| `unsigned`, `bad_signature`, `malformed_token`, `token_expired`, `action_mismatch`, `hash_mismatch` | the token |
| `action_id_reused` | this id already ran a different action |
| `audit_unavailable` | the audit log cannot be reached: nothing is changed |
| `stale_approval` | the Deployment is no longer at `from_revision` / `from_images` |
| `rollback_target_changed` | the previous ReplicaSet is not `to_revision` / `to_images` |
| `no_previous_revision`, `same_template`, `history_limit_too_low` | nothing to roll back to |
| `paused`, `not_settled` | paused, or the controller has not caught up |
| `kubernetes_error` | the API server refused or was unreachable (401: `make rbac-tokens`) |

## Audit

Every `dry_run` and `execute` call, refused or not, writes one record through:

```python
class AuditSink(Protocol):
    def ready(self) -> bool: ...                    # False: execute refuses to act
    def write(self, record: AuditRecord) -> None: ...  # store durably, or raise
```

`AuditRecord`: `at` (aware datetime), `operation` (`dry_run`|`execute`), `action_id`
(the row's `id`), `type` (the row's `action_id`), `target` (`shop/Deployment/payment`), `outcome` (`ok`, `succeeded`, `replayed`,
`timeout`, `failed`, `superseded`, `in_progress`, `refused`, `error`), `code`, `reason`,
`approver` (only from a token that passed every check), `action_hash`, `actor`
(`executor`). In a refused call, `action_id`, `type` and `target` come from unvalidated
input, cut to 64 characters.

`DbAuditSink` (the default) logs the record and appends it with `app.core.audit.record`:
`actor="executor"`, `entity="action"`, `entity_id=action_id`, `event` =
`action.dry_run`, `action.executed`, or `action.blocked` for any refusal; the rest is the
payload. It commits in its own transaction. `LogAuditSink` only logs. A write that fails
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
