# ConfigMap action handover

[Full synthetic HTTP responses](configmap-action-examples.json) were captured from
`tests/test_configmap_api.py` with FastAPI TestClient, temporary PostgreSQL databases,
FakeKube and synthetic telemetry. The outer keys label the examples. Each value is
an action detail response, also returned as one item of the incident action list.
The approval nonce is replaced with `[omitted]`. Different test cases have different
IDs. The three sample checks and 90-second timeout are test settings.

## Read and decide

Use `GET /api/incidents/{incident_id}/actions` or `GET /api/actions/{id}`. The record
UUID is `id`. The catalog name is `action_id`. For `revert_configmap`, show the
service from `target`, the separate catalog-derived `configmap` and the server
`namespace`. Treat a missing identity as unavailable. The server owns the empty
`params`, historical values, plan and approval hash.

Gate the next operation on status, role and `still_allowed`. Show
`not_allowed_reason` when false. A `newer_run_note` alone is advisory.
The server rechecks the request. Refresh on a conflict or a change event.

| POST suffix on /api/actions/{id} | Required status | Role | JSON | Response |
| --- | --- | --- | --- | --- |
| /dry-run | proposed | responder or approver | `{}` | 202 with job_id, status and action |
| /approve | dry_run_done | approver | `{"typed_target":"order","reason":"Reviewed the timeout change"}` | 200 with action and approval |
| /execute | approved | approver | `{}` | 202 with job_id, status and action |
| /block | proposed or dry_run_done | responder or approver | `{"reason":"Incorrect cause"}` | 200 with action and approval |
| /cancel | proposed, dry_run_done or approved | responder or approver | `{"reason":"Handled manually"}` | 200 with action and approval |

Queue endpoints also accept an absent body. Do not send configuration, parameters,
a token or a replacement hash. Type the exact service name, including case and
without surrounding spaces. The approval reason is optional on the server.
Block and cancel require a reason. The current API uses a development identity
provider. The role guards depend on the user it resolves.

A queued dry run leaves the action proposed. A refusal may leave
`dry_run_diff = {refused, reason}`. A successful dry run produces `dry_run_done`,
which is also the state awaiting approval. Require a nonempty `action_hash`,
a passed `dry_run_diff.dry_run_server_side` and a valid preview. Keep the
opened hash check in the approval dialog. Render `key_changes[]` as strings
with `key`, `current_value` and `restored_value`. Show a restart warning for
`restart_required` and the named `deployment`. Internal expected state is
excluded. An invalid plan disables the action. Only the server can issue or
consume approval. The approval expiry is `latest_approval.expires_at`.

## Progress and recovery

| Persisted state | Safe interpretation |
| --- | --- |
| executing, result null | Queued or running. Neither operation is confirmed. |
| executing, outcome indeterminate or unknown | The result is uncertain. A read-only cluster check may follow. Do not offer a repeat write. |
| failed, code worker_lost_lock | Ownership was lost. Reconciliation may still update the action. |
| failed, configmap_restored true and restart_confirmed false | Report partial execution. Show the reason and inspection requirement. |
| failed, outcome needs_inspection | The cluster check could not establish complete success. Display both recorded step outcomes. |
| executed | The worker confirmed execution. Verification is pending or running. |
| verified | Show recovery only with verification.outcome verified and a populated verified_at. |
| verification_failed | Show verification.outcome, reason, blockers and next_step. Unknown means there was insufficient data. |
| blocked or cancelled | Stop action controls. Show the refusal or latest decision. |

All step flags are under `result`. Use literal `true` for confirmation.
False means unconfirmed or observed absent, and null or missing means unknown.
An inspection flag takes priority over positive step flags. For an uncertain
execution, keep refreshing even when inspection is indicated. Reconciliation
reads the cluster and can establish the observed result. `result.reconciled`
identifies that decision. `executed_at` may be populated for a failed attempt.
The two writes normally happen inside one worker call. No independent event
announces each successful write. Never infer success from intent markers,
time elapsed, a job acknowledgement, an audit event name or a countdown.

Use the check timestamps, `healthy_since`, `stable_s` and `deadline_at` for
display only. The verification request, worker lease and pre-write markers
are internal. A terminal verification failure does not undo the ConfigMap edit.

## Events and audit

`GET /api/incidents/{incident_id}/stream` carries `action.updated` with
`{"action_id":"<record UUID>","status":"executed"}`. PostgreSQL delivers
notifications after commit. Repeated statuses are meaningful during verification
and reconciliation. Refetch current data on invalidation and reconnect.

`GET /api/audit?entity=action&q={id}` returns newest first. Filter by exact
`entity_id` for the record. Use `GET /api/audit/verify` for the chain. Read
`payload.outcome` on executor events, especially `action.executed`. A refused
request recorded as `action.blocked` does not always transition the row to
blocked. The read-only observation and the worker decision are separate events.
The API records domain-level approval rejection. Requests rejected by FastAPI
schema or role checks do not create action decisions.

## Part 2c file map

Paths below are relative to `frontend/src`. Phase H leaves these files unchanged.

| Area | Existing files and smallest useful change |
| --- | --- |
| API types | Extend `types/api.ts` ActionRecord with optional configmap and namespace, and ActionResult with nullable configmap_restored and restart_confirmed, plus optional needs_inspection and reconciled. Narrow the existing unknown diff values at runtime. `types/investigation.gen.ts` already includes revert_configmap. |
| Actions | Keep `components/actions/ActionsTab.tsx` and its ordering. Show both identities and risk in `components/actions/ActionCard.tsx`. The summary in `components/incident/ActionTile.tsx` uses fixPhrase. |
| Dry run | Branch in `components/actions/DryRunPanel.tsx` DiffView for ConfigMap key_changes and restart_required. The existing renderer expects changes and warnings arrays. Both the card and dialog reuse DiffView. Preserve rollback rendering. |
| Approval | In `components/actions/ApprovalDialog.tsx`, label the typed field as the service name and show the ConfigMap separately. Preserve the exact target comparison, reason requirement, opened hash and focus management. |
| Execution | Update `lib/actionStory.ts`, `components/actions/ProgressPanel.tsx` and `components/actions/ResultBand.tsx` for uncertainty, partial restoration and manual inspection. The existing failed-action fallback mentions only the Deployment. Keep `components/actions/ActionStatusBadge.tsx`, `lib/actionSteps.ts` and `lib/actionState.ts` for existing phases and recovery gates. |
| Audit | Map action.approval_rejected, action.execute_requested, action.execution_interrupted and action.reconciled in `lib/auditView.ts`. Keep `pages/AuditPage.tsx`, `components/audit/AuditLine.tsx` and `components/audit/ChainBanner.tsx`. The existing list and chain client calls are listAuditLog and verifyAuditChain. |
| Data flow | Reuse `lib/api.ts`, `lib/queries.ts`, `lib/useDryRunRequest.ts`, `lib/useStartCheck.ts` and `lib/useIncidentStream.ts`. `pages/IncidentWorkspacePage.tsx` already subscribes and reads the action list. |

The existing client uses listActions, dryRunAction, approveAction, executeAction
and decideAction. useApproveAndExecute approves then starts the action in a second
POST. The approved state can be brief. If the second POST fails, refresh before
offering any permitted next step. Writes have retries disabled. On action.updated
the client invalidates the incident and `['actions', incidentId]`. While connected,
it polls eligible open actions and executing or verifying actions every five seconds.
While reconnecting, the page requests a three-second interval. A failed worker_lost_lock
row depends on the reconciliation notification or a later refetch. Mutation settle
also invalidates audit queries. The action event handler itself does not invalidate
audit queries. If showing audit beside live progress, also invalidate that query there.

Use `frontend/DESIGN.md`, `src/index.css` under the frontend root, and the existing
light and dark `--rt-diff-bg`, `--rt-diff-removed`, `--rt-diff-added`,
`--rt-warning-*` and `--rt-healthy` tokens. Reuse street/StepRow, street/StreetTable
and the shared components/ui dialog, input, label, button and badge. Wrap long values
on small screens, retain focus restoration and announce step changes in the existing
live region. Keep the recovery success treatment gated by isConfirmedByRemediation.

Start tests in `test/actionFixtures.ts` and `components/actions/` with
`ActionsTab.states.dom.test.tsx`, `ActionsTab.start.dom.test.tsx`,
`ActionsTab.reasonGone.dom.test.tsx`, `ActionsTab.dryRunFocus.dom.test.tsx`,
`ApprovalDialog.firstFocus.dom.test.tsx` and `DryRunPanel.copy.dom.test.tsx`.
Cover partial and uncertain results, long keys, keyboard approval and refresh.
Related suites are `lib/actionState.test.ts`, `lib/actionSteps.test.ts`,
`lib/useIncidentStream.dom.test.tsx`, `lib/queries.refresh.dom.test.tsx`,
`lib/auditView.test.ts` and `pages/AuditPage.dom.test.tsx`. If mock mode is
used, add ConfigMap cases to `mocks/store.ts` and `mocks/actionRules.ts` and
exercise `mocks/actionScenarios.test.ts`. Keep test data independent of live inputs.

## Local validation record

All rows below used the isolated PostgreSQL test cluster. Counts overlap.
There were zero skips. Deselected tests in filtered runs were outside that run's
selection. The final run includes the entire 695-test baseline plus 22 new tests
and 44 existing action workflow and audit API tests.

| Run in execution order | Passed | Failed | Deselected | Exit | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| First API regressions before fixes | 0 | 14 | 0 | 1 | 10.92 |
| Historical drift and error disclosure before fixes | 0 | 2 | 14 | 1 | 2.72 |
| First API corrections | 16 | 0 | 0 | 0 | 12.06 |
| Affected suites with incomplete simulated restart revision | 357 | 1 | 0 | 1 | 160.13 |
| Stale verification, legacy error text, invalid ID and expiry before fixes | 0 | 4 | 16 | 1 | 12.36 |
| Rollback-specific advice before fix | 0 | 1 | 19 | 1 | 5.86 |
| Expanded API suite | 20 | 0 | 0 | 0 | 26.61 |
| Affected suites after fixture correction | 362 | 0 | 0 | 0 | 172.91 |
| Policy drift before queue and dispatch fixes | 0 | 2 | 20 | 1 | 13.87 |
| Final ConfigMap API, execution and policy suites | 85 | 0 | 0 | 0 | 60.08 |
| Combined regression | 761 | 0 | 0 | 0 | 228.07 |

The tests observed PostgreSQL notifications and FastAPI responses. Browser SSE,
live Kubernetes and Gemini were outside this run.
