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
| `RT_APPROVAL_HMAC_KEY` | Signs and verifies approvals (the name `app/config.py` already uses). At least 32 bytes; the key is the UTF-8 bytes of the value as written (a hex string is not decoded). `execute` refuses without it. The executor never uses the random per-process key that `app/config.py` makes up when it is unset. |
| `RT_EXECUTOR_KUBECONFIG` | Default `secrets/roottrace-executor.kubeconfig` (from the repo root). Token kubeconfigs only. Tokens last 24 h: `make rbac-tokens`. |
| `RT_DATABASE_URL` | Where the audit records go. |

## The action

```json
{
  "action_id": "act-1",
  "type": "rollback",
  "namespace": "shop",
  "kind": "Deployment",
  "name": "payment",
  "params": {},
  "expected": {
    "from_revision": 2,
    "from_images": {"payment": "shoplite:payment-1.5.0"},
    "to_revision": 1,
    "to_images": {"payment": "shoplite:payment-1.4.0"}
  }
}
```

- All seven fields are required (`expected` is absent only before the dry run). No others.
- `action_id`: the id of this action instance, the `actions.id` UUID as a string
  (`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`). It is **not** the `actions.action_id` column.
- `type`: exactly `rollback`. The API maps its catalog entry `rollback_deployment` to it.
  Every other value is refused with "type not allowed".
- `params`: `{}`.
- `expected`: copied from the dry run. Revisions are JSON integers; images map container
  name to image.

## Approval token (the API signs, the executor verifies)

**Action hash.** Lower-case hex SHA-256 (64 characters, no `sha256:` prefix) of the
canonical JSON of the action: all seven fields, keys sorted at every level, no spaces,
UTF-8 without `\uXXXX` escaping. In Python:

```python
canonical = json.dumps(action, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=False, allow_nan=False).encode("utf-8")
action_hash = hashlib.sha256(canonical).hexdigest()
```

**Token.**

```
payload = JSON {"action_hash": ..., "approver": ..., "approved_at": ..., "expires_at": ...}
token   = base64url(payload) + "." + base64url(HMAC-SHA256(key, payload))
```

- `payload` is the UTF-8 bytes of the JSON; the HMAC covers exactly those bytes (not
  their base64). base64url padding is optional.
- `approver`: a non-empty string naming the person. Times: ISO 8601 with a time zone
  (`Z` or `+00:00`). `expires_at` = `approved_at` + `RT_APPROVAL_TTL_SECONDS`.
- Extra payload fields (a nonce, say) are allowed and ignored.

**Test vector.** The example action above, serialized, is

```
{"action_id":"act-1","expected":{"from_images":{"payment":"shoplite:payment-1.5.0"},"from_revision":2,"to_images":{"payment":"shoplite:payment-1.4.0"},"to_revision":1},"kind":"Deployment","name":"payment","namespace":"shop","params":{},"type":"rollback"}
```

and its hash is `81df38e6b40081f391c79883e5882cb7e4bb6d16b59095ad55b6b1e5511a3996`.

**Checks, in order:** signature (constant-time), payload fields, expiry, action hash
recomputed from the action as given (constant-time).

## What the API calls

```python
from executor.service import Executor
executor = Executor(ExecutorK8s.from_kubeconfig(path), sink, settings.approval_hmac_key)
preview = executor.dry_run(action_without_expected)
result  = executor.execute(preview.action, token)   # blocks up to about 180 s
```

(`executor.__main__.build_executor()` does the wiring.) Neither call raises for a refusal.

- Dry run: store `preview.action_hash` in `actions.action_hash` and `preview.ui_diff()` in
  `actions.dry_run_diff`. `ui_diff()` carries `expected`, which has no column of its own;
  rebuild the action from `actions.id`, `target` and that block.
- Execute: store `result.to_dict()` in `actions.result` the first time. Run it from a job,
  not a request handler.
- Only the process that executes needs the executor kubeconfig. The API must not have it
  just to read.

### Dry run

Reads the Deployment and the ReplicaSets it owns (by owner uid), takes the highest
revision below the current one, and sends the patch with `dryRun=All`. The diff is
computed from the server's answer: images, env (secret-looking values redacted), template
annotations, replicas, every other template field that differs, and warnings.

The patch is the JSON patch of `kubectl rollout undo` (replace `/spec/template` with the
old template minus `pod-template-hash`, and the Deployment annotations), plus:

- `roottrace.io/action-id: <action_id>` on the template;
- `roottrace.io/commit: rollback to revision N by RootTrace action <id>`, which the change
  watcher records as the change's commit;
- a leading `test` on `metadata.generation`, so it only applies to the spec that was read.

Replicas are never patched. Because of the two annotations, a rollback creates a **new**
ReplicaSet and revision instead of reusing the old one.

### Execute

After the token: refuse if the revision or images differ from `expected`
(`stale_approval`), apply, then wait up to 180 s for the rollout. `outcome` is
`succeeded`, `timeout`, `failed`, `superseded`, `in_progress` or `refused`; all but
`refused` mean the patch was applied (`failed` with code `outcome_unknown`: it may have
been).

The same `action_id` never rolls twice. In one process the first result is returned.
Another process finds the id on a ReplicaSet and reports it with `replayed: true`
(no duration). A replay still needs a valid, unexpired token.

The action-id annotation stays on the template until something replaces it.

### Refusal codes

| Code | When |
|---|---|
| `type_not_allowed` | anything but `rollback`: delete, scale, restart, ... |
| `malformed_action` | missing, extra or wrongly typed fields |
| `namespace_not_allowed`, `kind_not_allowed` | not `shop`, not a Deployment |
| `deployment_not_allowed` | not a ShopLite service in `deploy/shop` (postgres is not one) |
| `scale_to_zero`, `params_not_allowed` | `params.replicas` 0 or a Deployment at 0; any params |
| `key_missing` | no usable `RT_APPROVAL_HMAC_KEY` |
| `unsigned`, `bad_signature`, `malformed_token`, `token_expired`, `hash_mismatch` | the token |
| `action_id_reused` | this id already ran a different action |
| `audit_unavailable` | the audit log cannot be reached: nothing is changed |
| `stale_approval` | the Deployment moved since the dry run |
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

`AuditRecord`: `at` (aware datetime), `operation` (`dry_run`|`execute`), `action_id`,
`type`, `target` (`shop/Deployment/payment`), `outcome` (`ok`, `succeeded`, `replayed`,
`timeout`, `failed`, `superseded`, `in_progress`, `refused`, `error`), `code`, `reason`,
`approver` (only from a token that passed every check), `action_hash`, `actor`
(`executor`). In a refused call, `action_id`, `type` and `target` come from unvalidated
input, cut to 64 characters.

`DbAuditSink` (the default) logs the record and appends it with `app.core.audit.record`:
`actor="executor"`, `entity="action"`, `entity_id=action_id`, `event` =
`action.dry_run`, `action.executed`, or `action.blocked` for any refusal; the rest is the
payload. It commits in its own transaction. `LogAuditSink` only logs. A write that fails
sets `audited=False` on the result.

## Manual rollback test before the approve endpoint exists

Only the test helper can sign, and no production module may import it. With
`RT_APPROVAL_HMAC_KEY` set, an operator who has read the dry-run diff can sign for five
minutes:

```
cd backend
uv run python -m executor dry-run --deployment <name> --out /tmp/a.json
TOKEN=$(uv run python -c 'import json; from executor.tests.signing import sign; from executor.settings import ExecutorSettings; print(sign(json.load(open("/tmp/a.json")), ExecutorSettings().approval_hmac_key.get_secret_value(), approver="operator-test"))')
uv run python -m executor execute --action-file /tmp/a.json --token "$TOKEN"
```

This bypasses the typed approval in the UI: use it to test the executor, not to remediate.
Check the diff first. "Previous" means the revision before this one, which after an
experiment run can be the bad version.
