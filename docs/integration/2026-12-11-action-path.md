# Action path end to end: S7 → incident → rollback → verified (2026-12-11)

**Result:** the full human-gated path worked through the API on the live kind cluster.
The investigation ranked payment / deployment_regression first. It was then dry-run,
approved, executed and verified, and the hypothesis ended as `confirmed_by_remediation`.
Payment is back on `shoplite:payment-1.4.0` and no alerts are firing.

## Run
| | |
|---|---|
| Date | 2026-12-11, 17:19–17:33 UTC |
| Branch | `int/approval-executor` @ `e024bbfb79b33c2f7a8c7ce3444c9c6fd27315a2` (main bab3efb + MS approval contract v2 + SK executor fence / observe_action) |
| Alert profile | demo |
| Worker | `RT_AUTO_INVESTIGATE=true`, `RT_VERIFY_INTERVAL_S=10`, `RT_VERIFY_STABLE_S=30`, `CONCURRENCY=3`. The verification record shows `interval_s 10.0`, `stable_s 30.0`, `timeout_s 300.0` (default), so the worker read the names. |
| API / worker / watcher | run by the developer; not restarted during the run |
| Injection | `uv run chaos/inject.py inject --scenario S7 --target payment --gt-dir .local/ground_truth` → run `r-20261211-001` |
| Gemini | 1 call (automatic investigation, `gemini-3.6-flash`, 16 057 ms, ok). No re-run. |

The run used `inject`, not `run`, because `run` clears the fault on its own when `--observe` ends.
That would have raced the RootTrace rollback. The dev ground truth went to the gitignored
`.local/ground_truth/` and was not read.

## How approve/execute were authenticated
Approve and execute were done as sk-dev, promoted to approver in the dev DB. This is the
dev user shim; there is no login yet, and MS's header fix is pending.

- `get_current_user` ([deps.py:20-45](../../backend/app/api/deps.py#L20-L45)) has no login,
  header or session. It returns the first active user with role responder or approver,
  responders first. `POST /api/auth/login` is not implemented ([auth.py](../../backend/app/api/auth.py)).
- Approve and execute need role `approver`. Dry-run, block and cancel accept `responder` or
  `approver` ([actions.py:58-59](../../backend/app/api/actions.py#L58-L59)). Review uses
  `CurrentUserDep` with no role check ([reviews.py:42-51](../../backend/app/api/reviews.py#L42-L51)).
  Every other demo-path route takes no user: incidents, investigations, evidence, SSE,
  `POST /alerts`, the investigation re-run and the actions list. Every demo-path endpoint
  therefore accepts an approver.
- There is no separation rule: `approve_action` does not check who proposed or dry-ran the action.
- **What was changed:** one row, through the `User` model and the app's session. No user was created.

  | | username | role | is_active |
  |---|---|---|---|
  | before | sk-dev | responder | True |
  | after (17:19:36Z) | sk-dev | approver | True |

  No GET exposes the current user. The shim function run against the DB returned
  `sk-dev approver`, and the approve call returned 200 with `user_id` = sk-dev.
- **Caveat:** `make rt-seed` re-adds `dev-responder` whenever no active responder exists
  ([seed.py:48](../../backend/app/db/seed.py#L48)). After that, the shim acts as the responder
  again and approve/execute return 403. Don't run `rt-seed` until the header fix lands, or
  set sk-dev back.

## Pre-checks (17:19 UTC)
- payment `shoplite:payment-1.4.0`, 2/2 ready
- Prometheus: 0 alerts
- Open incidents: only INC-0015, whose one alert is `manual`. No open non-manual incidents.

## Measured times
t0 = injection, 17:20:11.064Z. All times are UTC from API/DB timestamps; polling granularity was 1 s for actions.

| Step | Time | From t0 / step |
|---|---|---|
| S7 injected (payment 1.4.0 → 1.5.0) | 17:20:11.064 | t0 |
| k8s `ProbeFailing` payment starts (received 17:20:28.181) | 17:20:18 | +6.9 s |
| inject.py: rollout to 1.5.0 complete | 17:20:51.289 | +40.2 s |
| Prometheus `HighErrorRate` gateway, payment, order active | 17:21:02.873 | +51.8 s |
| **Incident INC-0016 opened** (created with the Prometheus alerts) | 17:21:28.368 | **+77.3 s** |
| Investigation started | 17:21:28.760 | |
| **Investigation done** (status `done`, not degraded) | 17:21:48.051 | **+97.0 s** (19.7 s after the incident) |
| Action proposed | 17:21:48.005 | |
| *(operator gap; my poller had a bug, see Errors)* | 17:21:48 → 17:29:12 | 444.9 s, not system time |
| POST dry-run → 202 | 17:29:12.928 → 12.998 | |
| audit `action.dry_run` | 17:29:13.401 | **dry-run 0.47 s** from POST |
| `dry_run_done` first seen by poll | 17:29:14.019 | |
| POST approve → 200 | 17:29:22.263 → 22.330 | 67 ms |
| POST execute → 202 | 17:29:22.330 → 22.353 | |
| `patch_sent_at` | 17:29:22.540 | |
| **executed** (executor waits for rollout complete; result `duration_s` 34.2) | 17:29:58.405 | **approve → rollout complete 36.1 s**; patch → executed 35.9 s |
| verification started | 17:29:58.464 | |
| first healthy check (`healthy_since`) | 17:32:04.117 | 125.7 s after executed |
| **verified** | 17:32:35.398 | **verification 156.9 s**; execute POST → verified 193.1 s |

Where the time after rollout went: 16 checks, 10 s apart.
- 5xx ratios stayed above 1% until the 17:30:51 sample, because of the `rate(...[1m])` window.
  Payment 59.0% → 0.8%, order 58.2% → 0.5%, gateway 20.7% → 0.0%.
- `HighErrorRate` was gone by the 17:31:01 check.
- Payment `ProbeFailing` was the only blocker from 17:31:01 to 17:31:53 and cleared by 17:32:04.
- Then 30 s stable → verified.

## Rank-1 result
| | |
|---|---|
| Service / category | **payment / deployment_regression** |
| Confidence | high, 0.985 |
| Hypothesis status | `evidence_verified` → **`confirmed_by_remediation`** (17:32:35) |
| Hallucinated evidence dropped | 0 |
| Proposed action | `rollback_deployment` on `payment`, risk low, params `{}` (one action) |
| Rationale (AI-written) | "Rolling back payment deployment from version 1.5.0 to 1.4.0 removes the regression causing rounding errors during charges." |

## Dry-run diff
Deployment/payment in shop, revision 22 → 21, 2 replicas (unchanged), server-side dry-run `passed`, no warnings.
```
- image (payment): shoplite:payment-1.5.0
+ image (payment): shoplite:payment-1.4.0
+ annotation roottrace.io/action-id: e632c7c2-6b77-45ae-90d9-fe9f0d807d6e
- annotation roottrace.io/commit: a1b2c3d payment: refactor currency rounding
+ annotation roottrace.io/commit: rollback to revision 21 by RootTrace action e632c7c2-…
  replicas: 2 (unchanged)
```
action_hash `aa681a4c8a79…3d79f`. The approval reused the same hash, and the executor result matched it.

## Status transitions (action e632c7c2-6b77-45ae-90d9-fe9f0d807d6e)
| Status | First seen | Source |
|---|---|---|
| proposed | 17:21:48.005 | created_at |
| dry_run_done | 17:29:14.019 (audit 17:29:13.401) | poll |
| approved | 17:29:22.314 | SSE action.updated |
| executing | 17:29:22.345 | SSE action.updated |
| executed | 17:29:58.405 | executed_at |
| verified | 17:32:35.398 | verified_at |

There is no separate `verification` status. During verification `action.status` stays
`executed`, and progress is in `action.verification` (checks, blockers, healthy_since).
I never saw a dry-running status; the action went straight from proposed to dry_run_done
inside the 1 s poll.

Executor result: outcome `succeeded`, new revision 23, new ReplicaSet `payment-54c95dc46c`, `replayed: false`.

## Audit rows (audit_log, read-only query)
| id | at | actor | event |
|---|---|---|---|
| 24 | 17:29:13.401 | executor | action.dry_run (outcome ok) |
| 25 | 17:29:22.311 | user (sk-dev) | action.approved |
| 26 | 17:29:58.389 | executor | action.executed (outcome succeeded, approver = sk-dev id) |
| 27 | 17:29:58.464 | executor | action.verification_started |
| 28 | 17:32:35.398 | executor | action.verified ("payment, order, gateway healthy for 30 s: 5xx < 1%, p95 < 0.8 s, no alert firing; payment pods 2/2 Ready on shoplite:payment-1.4.0") |

All five expected rows are present. `patch_sent_at` = 17:29:22.540 (set).

## Post-checks (17:32:57 UTC)
- `kubectl -n shop get deploy payment`: `shoplite:payment-1.4.0`, 2/2 ready, revision 23.
  The old ReplicaSets (1.5.0 rev 22, 1.4.0 rev 21) are scaled to 0.
- Prometheus: 0 alerts (rechecked 17:33:20).
- SSE (`/api/incidents/INC-0016/stream`, connected 17:29:21, after the dry-run, so the dry-run events were not captured):
  - `action.updated` ×19: approved 1, executing 1, executed 16 (one per verify check), verified 1
  - `action.verified` ×1 at 17:32:35.413
  - `hypothesis.updated` ×1 at 17:32:35.422 (rank 1 → `confirmed_by_remediation`)
  - plus the `investigation.step` done snapshot on connect
- Incident INC-0016 is still `diagnosed`, `resolved_at` null (checked at 17:33:20, 45 s after verified). See Errors #3.

## Errors and findings
| # | Severity | What |
|---|---|---|
| 1 | medium (blocks UI approve) | No way to choose the user. Approve/execute only work because sk-dev was promoted, and `make rt-seed` silently undoes that (see above). Fix (MS): optional `X-RT-User` header in `get_current_user` ([deps.py:20](../../backend/app/api/deps.py#L20)), falling back to today's query. |
| 2 | low | inject.py run `r-20261211-001` is still **open** (`.local/inject_state.json`), so the next injection refuses until `uv run chaos/inject.py clear --run-id r-20261211-001 --gt-dir .local/ground_truth`. The clear patches the image back to 1.4.0 (already there) and restores the original `roottrace.io/commit` pod-template annotation. That changes the template, so expect one more payment rollout (still 1.4.0). Left for the developer. |
| 3 | low / question | The incident stays `diagnosed` after the action is verified and the alerts clear. This may be intended (nothing AI-written shown as resolved), but the UI needs a clear "verified, awaiting human close" state. Not measured whether it moves later. |
| 4 | info | Verification spent about 70 s waiting only on the k8s `ProbeFailing` alert for payment after 5xx was already 0. Whether that alert clears on a timer in the change watcher was not checked. |
| 5 | info | The k8s `ProbeFailing` alert (received 17:20:28) did not open an incident by itself. The incident opened 60 s later with the Prometheus alerts and then included it (4 alerts). |
| 6 | operator, not RootTrace | My investigation poll loop had a shell quoting bug and logged nothing, which put a 7.4 min gap between investigation done and dry-run. System timings above are from server timestamps and are unaffected. |

No API errors. Every POST returned its expected code (202 / 200 / 202).

## What the UI still needs
- **Execute call:** `frontend/src/lib/api.ts` has dry-run (:453) and approve (:467) but no `POST /actions/{id}/execute`.
- **Dry-run toast:** dry-run takes ~0.5–1 s. The UI should show queued → `dry_run_done` (from `action.updated`) and the diff. The current UI was not checked.
- **Approver selection:** there is no header or login, so the UI cannot act as an approver while a responder exists. It needs MS's header fix, then a selector that sends it on approve/execute.
- **Verification progress:** status stays `executed` for ~2.5 min while `action.updated` fires every 10 s. Show `verification.checks` / `blockers` / `healthy_since`, then `action.verified` and the hypothesis badge.
- Incident state after `verified` (see Errors #3).
