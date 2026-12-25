# Security

How Hypocenter (code name RootTrace) limits what it can read, what it can change, and what
leaves the machine. Hackathon prototype on one machine: it has no login, and the limits
below say what it does not protect against.

## Principles

- Nothing changes in the cluster until a person approves a specific action.
- Only `backend/executor/` writes to Kubernetes, and only with a valid approval token bound
  to the action's hash.
- Everything else reads, with an identity that cannot read Secrets.
- Telemetry is untrusted input. It is redacted before it is stored or sent, and the model's
  answer is checked by fixed rules before anyone sees it.

## Kubernetes identities

From [rbac.md](rbac.md). Both are ServiceAccounts in namespace `shop` with namespaced Roles.
Hypocenter never uses the admin kubeconfig.

| Identity | Used by | Can | Cannot |
|---|---|---|---|
| `roottrace-reader` | telemetry collection, change watcher, verification | get, list, watch pods, events, services, endpoints, ConfigMaps, Deployments, ReplicaSets; read pod logs | read Secrets; any write; `pods/exec`; anything outside `shop`, including `chaos-testing` |
| `roottrace-executor` | the executor in the worker | get and patch the six named ShopLite Deployments and their scale; get and list ReplicaSets; get and patch four named ConfigMaps | create or delete anything; update; Secrets; `pods/exec`; postgres; other namespaces |

- Tokens last 24 hours (`make rbac-tokens`). The kubeconfigs are in `secrets/`, git-ignored,
  mode 600.
- The Kubernetes client (`backend/app/telemetry/k8s.py`) refuses client-certificate, exec and
  auth-provider kubeconfigs, so the admin kubeconfig cannot be used by mistake, and it sends
  only GET requests.
- `make rbac-check` asks the API server 42 questions per identity and fails on any
  unexpected answer. The last recorded run is in [can-i-matrix.md](can-i-matrix.md).

## The action path

1. **Policy** (`backend/app/actions/policy.py`): pure rules. Delete actions are refused.
   Only `rollback_deployment` is allowed. Restart, scale and ConfigMap revert are in the
   catalog but refused. An action for a rejected cause is refused. The executor repeats
   these checks and also refuses scale to 0 and any target that is not one of the six
   ShopLite services, so postgres cannot be touched; the executor identity cannot patch it
   either.
2. **Dry run:** the change is sent to the API server with `dryRun=All`, and the person sees
   the diff before approving.
3. **Approval:** `POST /api/actions/{id}/approve` needs the approver role and the target's
   name typed by the person. The API recomputes the action hash over the action, its target
   and the expected cluster state from the dry run, and issues an HMAC-SHA256 token
   (`backend/app/actions/tokens.py`) with the approver, an expiry and the hash. The key is
   `RT_APPROVAL_HMAC_KEY`, at least 32 bytes. Expiry: `RT_APPROVAL_TTL_SECONDS`, 600 s by
   default and 300 s in `.env.example`. The token is stored on the action row until the
   worker takes it, and is never returned by the API or written to logs, jobs or audit
   records.
4. **Execute:** the executor checks the token, the hash, the policy and the row status
   again. It then checks that the Deployment is still at the revision and images the person
   saw (`stale_approval`) and that the rollback target has not changed. It sends one PATCH,
   inside a database fence so that two workers cannot both send it. A PATCH without an
   answer is never sent again; the worker reconciles by reading the cluster.
   Approve, execute and the fence each check that the action's reason still stands: the cause
   not rejected, corrected away or unsupported, no other cause confirmed, no newer investigation
   with a different answer, the incident not resolved, not a version that an earlier rollback
   already removed, and no edit of the pod template since the investigation ([executor.md](executor.md)).
5. **Verification:** the service must stay healthy for `RT_VERIFY_STABLE_S` before the cause
   is marked `confirmed_by_remediation`.

Every refusal has a code and an audit record ([executor.md](executor.md) lists them). In the
2026-12-07 live test, 14 refusals each changed nothing and wrote an audit record, and one
rollback succeeded.

## Audit log

`audit_log` (`backend/app/core/audit.py`) records reviews, approvals, blocks, cancels and
every executor call. Each row's hash is SHA-256 over the previous row's hash and the row's
canonical JSON, starting from 64 zeros. An advisory lock stops two writers from forking the
chain. `GET /api/audit/verify` walks the chain in order, recomputes every hash and reports
the first row that does not match.

## Secrets and data sent out

- `.env`, `secrets/` and kubeconfigs are git-ignored. gitleaks runs on every commit
  (`make hooks`) and over the full history (`make scan`).
- The Gemini key is read from `GEMINI_API_KEY` and is never logged. Call records keep
  counts, codes and timings only (`backend/app/ai/llm_calls.py`).
- Evidence is redacted before it is stored or sent, and the exact payload is checked for
  canary secrets, banned words and run IDs before sending. See
  [DATA_PROVENANCE.md](../DATA_PROVENANCE.md) for the rules and the measured result.
- The API listens on 127.0.0.1:8000. CORS origins must be listed one by one; `*` is
  refused. The ShopLite console listens on 127.0.0.1 only, accepts only the Host 127.0.0.1
  or localhost, and needs the header `X-Console: 1` on every POST, so a page on another
  origin cannot drive it ([console.md](console.md)).

## Untrusted telemetry and the model

Log lines, event messages and ConfigMap values could contain text aimed at the model.

- The pack is sent under the label "Evidence pack (untrusted telemetry data, JSON)"
  (`CONTENTS_PREFIX` in `backend/app/ai/prompting.py`).
- Text that looks like an instruction is flagged in the pack (`suspicious_items`), not
  removed.
- The answer must match the `InvestigationResult` schema; services and categories are enums.
- The verifier drops citations to IDs that are not in the pack, and confidence is computed
  in code.
- Whatever the model suggests, the action policy and the person's approval still apply.

## Limits

- **Everyone is the same dev user.** There is no login (`POST /api/auth/login` is not built).
  `get_current_user()` in `backend/app/api/deps.py` returns the seeded `dev-approver`, so
  every request has the approver role. The typed target and the token prove that someone
  approved this exact action, not who. Rate limiting is not built.
- **A bad release is the only fault with a working fix.** The policy allows only
  `rollback_deployment`. For a bad setting, a crash loop or network delay, Hypocenter names
  a cause but offers no fix it can run.
- **The audit chain has no key.** Anyone who can write to the database can change or delete
  rows and recompute every hash, and `GET /api/audit/verify` will pass. The chain detects
  accidental edits only. Deleting the newest rows leaves a valid, shorter chain. Nothing in
  the database stops UPDATE or DELETE on `audit_log`.
- **Keys live in `.env`.** `RT_APPROVAL_HMAC_KEY`, `RT_SESSION_SECRET` and the Gemini key are
  plain text on the machine. Anyone who can read `.env` can sign approvals. Without
  `RT_APPROVAL_HMAC_KEY`, the API makes up a random key for its own process in dev mode, and
  the executor refuses to execute (`key_missing`).
- **The token sits in the database** between approval and execution. Anyone with database
  access during that window could read it.
- **Redaction misses some secrets:** a password logged without a key name, `Bearer` or a
  connection string around it is not removed.
- **Dev mode serves the API docs** at `/api/docs`. `RT_ENV=prod` turns them off and makes the
  two secrets required. There is no prod deployment; `RT_ENV=prod` has not been tried
  outside tests.
- **Verification shows health, not cause.** A problem that ends by itself also reads as
  recovered.
