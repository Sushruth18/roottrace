# Integration rehearsal, 2026-12-05 (demo PC)

| | |
|---|---|
| Date | 2026-12-05. All times are UTC; IST = UTC + 5:30 |
| `main` when this was written | `753c57a60700dfe50e09e16ad9543dd9f796259d` |
| Code during the runs | Run 1 ran before `8fd980c` (committed 08:00:42) was in effect. Run 2 ran on API, worker and watcher processes started 08:02:07 to 08:02:26, after that commit. `753c57a` (S4) was committed at 08:59:17, after run 2 |
| Settings | `RT_AUTO_INVESTIGATE` on, alert poll every 10 s, telemetry source `live` |
| Model settings (names only) | `RT_MODEL_INVESTIGATE`, `RT_MODEL_LIGHT` |
| Investigator | **investigator not on main: investigations end failed** (`investigator not available`). 0 LLM calls logged on 2026-12-05 |

These are two development runs, one each. They are single measurements, not averages.
No diagnosis was produced, and nothing here says whether any diagnosis is correct.

Sources: dev database (read-only session: `alerts`, `incidents`, `investigations`, `jobs`,
`change_events`, `llm_calls`), `chaos/README.md` ("S4 dev run (Dec 5)"), and the run 2 bundle
(window and counts).

## Run 1: S7 rehearsal (payment 1.4.0 -> 1.5.0)

Run ID `r-20261205-001`, no capture, incident `INC-0004`. **Ran before the ProbeFailing fix,
so this section shows the old behaviour.**

**Injection time used: 07:19:29.251**, the `at` of the payment rollout row in `change_events`
(revision 12, commit annotation `a1b2c3d payment: refactor currency rounding`). `at` is when the
watcher received the change, not when the injector issued it. The watcher's log was not
available.

### Timeline

| Time | Event |
|---|---|
| 07:19:29.251 | Rollout, payment `1.4.0 -> 1.5.0`, revision 12 |
| 07:19:46.837 | `ProbeFailing` payment received. `INC-0004` created. Investigation 1 queued |
| 07:19:47.447 | Investigation 1 failed |
| 07:21:27.383 | `HighErrorRate` order received |
| 07:21:27.427 | `HighErrorRate` payment received |
| 07:21:47.677 | `HighErrorRate` gateway received. Investigation 2 queued |
| 07:21:47.756 | Investigation 2 failed |
| 07:24:29.544 | Rollout, payment `1.5.0 -> 1.4.0`, revision 13 (commit annotation `e207e70 payment: release 1.4.0`) |
| 07:24:45.967 | Second `ProbeFailing` payment received. Investigation 3 queued |
| 07:24:46.130 | Investigation 3 failed |

### Alerts

All are in `INC-0004`; all have since resolved. No held alerts.

| Name | Service | Source | Severity | starts_at | received_at | ends_at |
|---|---|---|---|---|---|---|
| ProbeFailing | payment | k8s | warning | 07:19:36.000 | 07:19:46.837 | 07:22:14.187 |
| HighErrorRate | order | prometheus | critical | 07:20:22.873 | 07:21:27.383 | 07:26:13.000 |
| HighErrorRate | payment | prometheus | critical | 07:20:22.873 | 07:21:27.427 | 07:26:13.000 |
| HighErrorRate | gateway | prometheus | critical | 07:20:37.873 | 07:21:47.677 | 07:26:03.000 |
| ProbeFailing | payment | k8s | warning | 07:24:35.000 | 07:24:45.967 | 07:27:12.852 |

For Prometheus alerts, `starts_at` is the alert's `activeAt` (the condition first true, before
the rule's `for:` time), not the time it started firing.

### Latencies (old behaviour)

| Measure | Seconds | From | To |
|---|---|---|---|
| Injection -> first alert received | **17.6** | rollout `at` 07:19:29.251 | `received_at` of first `ProbeFailing`, 07:19:46.837 |
| Injection -> first Prometheus alert received | **118.1** | rollout `at` | `received_at` of `HighErrorRate` order, 07:21:27.383 |
| Injection -> incident created | **17.6** | rollout `at` | `incidents.created_at` 07:19:46.837 |
| Incident -> first investigation queued | **0.0** (same transaction) | `incidents.created_at` | `investigations.created_at` 07:19:46.837 |
| First investigation queued -> failed | 0.6 | `investigations.created_at` | `finished_at` 07:19:47.447 |

The 0.0 s is by construction: intake writes both rows with the same timestamp. It is not a
speed measurement. The 17.6 s to incident depends on a `ProbeFailing` opening it, which the
current code does not allow.

### Incident

| Field | Value |
|---|---|
| ID | `INC-0004` |
| Title | `ProbeFailing on payment` |
| Opened by | `ProbeFailing` payment (k8s, warning) |
| first_alert_at (earliest `starts_at`) | 07:19:36.000 |
| Created | 07:19:46.837 |
| alert_count | 5 |
| Services, severity, status | payment, order, gateway; critical; open |

### Investigations

All three: trigger `auto`, status `failed`, detail reason `investigator not available`.
The "set off by" column is matched on identical timestamps.

| # | ID | Queued | started_at | finished_at | Set off by |
|---|---|---|---|---|---|
| 1 | `937a397f-d6fd-4647-ae14-9073b34774b8` | 07:19:46.837 | 07:19:47.447 | 07:19:47.447 | `ProbeFailing` payment |
| 2 | `f08643b1-be35-4353-9680-264688f3c898` | 07:21:47.677 | 07:21:47.756 | 07:21:47.756 | `HighErrorRate` gateway |
| 3 | `2770d767-7a3c-44d2-a3a0-796af81658e2` | 07:24:45.967 | 07:24:46.130 | 07:24:46.130 | second `ProbeFailing` payment |

### The same alert sequence under the new rule

From the test `test_live_s7_sequence_is_one_incident_and_one_investigation`
(`backend/tests/test_intake_held.py`, line 135). This is what the test asserts. It was not
recomputed against the database, and the test was not run while writing this document.

- The first `ProbeFailing` is held: no incident, no investigation.
- The incident is opened by the first Prometheus alert (`HighErrorRate` order, 07:21:27), and
  the held probe is attached to it. Title `HighErrorRate on order`, severity critical.
- Exactly **one** investigation (trigger `auto`, queued 07:21:27) and one job.
- All 5 alerts are in that one incident. The earliest `starts_at` stays 07:19:36 and the
  window starts at 07:04:36.

The test's times are close to this run's, not identical (its second probe is received at
07:24:55, here 07:24:45.967). Its comments date the sequence 2026-12-04; the database has it on
2026-12-05.

So under the current rule the incident would open on the alert that, in this run, arrived
**118.1 s** after the rollout. That is derived from the test and run 1's arrival times; it has
not been measured on a live S7 run.

### Change events in the window

| at | Service | Kind | Revision | Change | Commit annotation |
|---|---|---|---|---|---|
| 07:19:29.251 | payment | rollout | 12 | `payment-1.4.0 -> payment-1.5.0` | `a1b2c3d payment: refactor currency rounding` |
| 07:24:29.544 | payment | rollout | 13 | `payment-1.5.0 -> payment-1.4.0` | `e207e70 payment: release 1.4.0` |

## Run 2: S4 dev run (network delay payment -> order)

Chaos Mesh delay, 600 ms ± 100 ms. Run ID `r-20261205-002`, captured to
`.local/bundles/r-20261205-002.json.gz`, incident `INC-0005`. Ran after the ProbeFailing fix.

**Injection time used: 08:28:10.5**, "delay confirmed" (Chaos Mesh reported the delay) in
`chaos/README.md`. The injector's own "injected" time is 08:28:07.3, 3.2 s earlier.

### Timeline

| Time | Event |
|---|---|
| 08:25:06 | Baseline starts |
| 08:28:07.3 | Injected |
| 08:28:10.5 | Delay confirmed |
| 08:28:52.873 | `LatencyP95High` order `activeAt` |
| 08:30:59.461 | Alert received. `INC-0005` created. Investigation queued |
| 08:30:59.566 | Investigation failed |
| 08:33:07 to 08:33:10 | Capture |
| 08:33:11.1 | Delay cleared |
| 08:33:42 | Alert ended |
| 08:35:12 | Run done |

### Alerts

| Name | Service | Source | Severity | starts_at | received_at | ends_at | incident_id |
|---|---|---|---|---|---|---|---|
| LatencyP95High | order | prometheus | warning | 08:28:52.873 | 08:30:59.461 | 08:33:42.000 | `INC-0005` |

- Held alerts (`incident_id` null): **none**.
- `LatencyP95High` on gateway did not fire: p95 peaked at 795 ms against an 800 ms threshold
  (`chaos/README.md`). No `HighErrorRate` and no k8s platform alerts.

### Latencies

| Measure | Seconds | From | To |
|---|---|---|---|
| Injection -> first alert received | **169.0** | delay confirmed 08:28:10.5 | `received_at` 08:30:59.461 |
| Injection -> incident created | **169.0** | delay confirmed | `incidents.created_at` 08:30:59.461 |
| Incident -> first investigation queued | **0.0** (same transaction) | `incidents.created_at` | `investigations.created_at` 08:30:59.461 |
| Investigation queued -> failed | 0.1 | `investigations.created_at` | `finished_at` 08:30:59.566 |

Breakdown of the 169.0 s: 42.4 s from delay confirmed to `activeAt`, then 126.6 s from
`activeAt` to receipt. The rule has `for: 2m`, so 120 s of the second part is the rule's own
wait. From "injected" (08:28:07.3) instead, injection -> incident is 172.2 s.

### Incident

| Field | Value |
|---|---|
| ID | `INC-0005` |
| Title | `LatencyP95High on order` |
| Opened by | `LatencyP95High` order (prometheus, warning) |
| first_alert_at (earliest `starts_at`) | 08:28:52.873 |
| Created | 08:30:59.461 |
| alert_count | 1 |
| Services, severity, status | order; warning; open |

### Investigations

| ID | Trigger | Status | Queued | started_at | finished_at | Detail reason |
|---|---|---|---|---|---|---|
| `2900a42a-40b4-4468-a8c9-82c195771b04` | auto | failed | 08:30:59.461 | 08:30:59.566 | 08:30:59.566 | `investigator not available` |

### Change events in the window

**None**, as expected: a NetworkChaos object is not a change RootTrace sees. Checked 08:13 to
08:36 in `change_events`; the bundle (window 08:13:00 to 08:33:00) also holds 0 changes,
0 k8s events and 1 alert.

## Warnings and errors in service output

**Not checked.** The API, worker and watcher wrote only to terminals; no log files were found.
The processes running when this was written write to `/dev/pts/9` (watcher), `/dev/pts/10`
(worker) and `/dev/pts/11` (API), and started after run 1. No count of WARNING-or-above lines
is available for either run, which is not the same as there being none.

The database shows the 4 `investigate` jobs of these two runs as `done`, each on its first
attempt: the handler records an unavailable investigator on the investigation, not as a job
failure.

## What changed after run 1

Commit `8fd980c`, "hold k8s warning alerts until an incident opens; one auto investigation per
S7 incident":

- A k8s warning (such as `ProbeFailing`) can join an incident but cannot open one.
- It never starts or re-starts an investigation.
- With no incident to join it is held (`incident_id` null). The next other alert that opens an
  incident close enough in time and in the service graph takes it in.
- Critical k8s alerts (`OOMKilled`, `CrashLoopBackOff`) still open and investigate.

| | Run 1 as it happened (old) | Same sequence, new rule (test) |
|---|---|---|
| Opened by | `ProbeFailing` payment | `HighErrorRate` order |
| Incidents | 1 | 1 |
| Auto investigations | 3 | 1 |

Test: `test_live_s7_sequence_is_one_incident_and_one_investigation` in
`backend/tests/test_intake_held.py`. Run 2 had no k8s alerts, so it did not exercise the rule
live.

## Open for the real S7 run

- [ ] TG's investigator on `main`.
- [ ] SU's UI on the real API, with live updates.
- [ ] A captured S7 run, shown on screen share.
- [ ] Reader token expires **20:21 IST** (14:51 UTC). Run before then, or renew it first
      (`make rbac-tokens`). Expiry time as given by SK, not checked here.
- [ ] With `--capture`, leave about 16 minutes between the previous clear and the next
      injection, or the quiet-baseline check refuses the run (`chaos/README.md`).

## Notes from SK
