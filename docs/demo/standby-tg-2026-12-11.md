# Stand-by bring-up runbook (TG's Mac, replay mode), Dec 11

- Measured: 2026-12-11, 22:01 IST. Git: `ec35746` (main, clean).
- Mode: replay of bundle `r-20261204-001` (frozen telemetry from a real S7 run). Hackathon prototype; a human approves every action.
- Purpose: if the demo PC dies, switch to this Mac in under 2 minutes. Repeat this at T-30 on Dec 12.
- This bring-up made **zero Gemini calls**. Proof is in section 5.

## 1. Measured bring-up

Timed with `date +%s` (whole seconds, so "0 s" means under 1 s). Preconditions: Docker Desktop running, `roottrace-pg` already Up, migrations already at head, ports 8000 and 5173 free.

| Step | Command (from the repo root) | Seconds | Ready signal |
|---|---|---|---|
| a | `make rt-db` | 1 | prints `roottrace-pg: accepting logins` |
| b | `make rt-migrate` | 0 | `alembic upgrade head` exits 0 (nothing to apply) |
| c | `unset RT_GEMINI_FAULT; RT_TELEMETRY_SOURCE=bundle:r-20261204-001 make rt-api` (background) | 2 | `GET http://127.0.0.1:8000/api/health` returns 200 (polled every 0.5 s) |
| d | `unset RT_GEMINI_FAULT; RT_TELEMETRY_SOURCE=bundle:r-20261204-001 RT_AUTO_INVESTIGATE=false make rt-worker` (background) | 0 | log line `app.workers.loop: worker started: pid=… concurrency=1 kinds=… recurring=close_incidents,poll_alerts`; process `python -m app.workers` present |
| e | `cd frontend && VITE_USE_MOCKS=false npm run dev` (background) | 3 | log prints `Local: http://localhost:5173/` and `GET http://localhost:5173/` returns 200 |
| | **Total** | **6** | |

Background runs log to `.local/logs/standby-api.log`, `standby-worker.log` and `standby-ui.log`. Example: `(unset RT_GEMINI_FAULT; RT_TELEMETRY_SOURCE=bundle:r-20261204-001 nohup make rt-api > .local/logs/standby-api.log 2>&1 &)`. Three separate terminals work too, but keep them off the projected screen.

Caveats: if `roottrace-pg` was stopped, step a also starts the container (a few more seconds). If Docker Desktop itself is down, start it first (≈ 20–40 s, not measured). The UI's first page load compiles on demand, so open it once before going on stage.

After the worker starts it replays the bundle's alerts every ~10 s: `poll_alerts: firing=3 pending=0 new=0 duplicates=3`. They attach to the existing INC-0001 as duplicates. No new incident and no investigation are created, and this costs no Gemini calls.

## 2. Health

`GET http://127.0.0.1:8000/api/health`:

```json
{
  "db": "ok",
  "prometheus": "unchecked",
  "loki": "unchecked",
  "jaeger": "unchecked",
  "k8s": "unchecked",
  "gemini_circuit": "closed",
  "telemetry_source": "bundle:r-20261204-001",
  "version": "0.1.0"
}
```

`gemini_circuit` is read in the API process and always says `closed`; the breaker lives in the worker (known Sev-2, `backend/app/api/health.py:66`).

## 3. The stand-by investigation (Dec 10, one real call)

- Incident: `INC-0001` "HighErrorRate on payment", status `diagnosed`, severity critical. It is the only incident in this DB.
- API: `http://127.0.0.1:8000/api/investigations/181c46a7-d488-4c69-8599-3b1d1e301a92`
- UI: `http://localhost:5173/incidents/INC-0001?tab=diagnosis` (route `incidents/:id`, `frontend/src/app/router.tsx:16`). The page shows the incident's **latest** investigation (`frontend/src/pages/IncidentWorkspacePage.tsx:46`); today that is this one.

| Field | Value |
|---|---|
| status | `done` |
| reason / trigger | "Stand-by replay test (Part 2): one real call" / `manual` |
| model | `gemini-3.6-flash` |
| started → finished | 2026-12-10 03:53:21Z → 03:53:43Z (22.3 s) |
| attempts (llm_calls) | 2: #1 `http_error` 503 after 5.6 s; #2 `ok` after 14.1 s |
| hypotheses | 1 |
| rank 1 | payment / `deployment_regression` / high, 0.985 (status `evidence_verified`) |
| citations verified | 6 of 6 (E-C-001, E-L-001, E-L-002, E-L-003, E-T-002, E-V-001) |
| replay banner field | `mode: "bundle"` (banner condition `investigation.mode === 'bundle'`, `frontend/src/components/incident/DiagnosisTab.tsx:59`) |
| telemetry | `source: bundle`, `bundle_run_id: r-20261204-001`, `captured_at: 2026-12-04T16:14:17Z` |

The other three investigations on INC-0001 are the Dec 10 R3 robustness runs, all `degraded` with an injected-fault label (429 after 3 attempts; circuit open; circuit open after 1 attempt).

## 4. Switch-over script (say aloud)

> "We're switching to replay mode: same pipeline, frozen telemetry from a real S7 run, live Gemini call."

If you show the finished Dec 10 investigation instead of a live call, say "This diagnosis was produced by the same pipeline yesterday on this frozen telemetry." Don't call it live.

During a 503 or 429 (the step tracker sits on the Gemini step):

> "The model endpoint just returned a 503, which is a transient overload. RootTrace retries with backoff, at most three attempts, and logs every attempt. Yesterday's stand-by run hit exactly this: one 503, then an answer in 22 seconds."

If it ends degraded: "Gemini didn't answer within our retry budget, so RootTrace shows no AI diagnosis rather than guessing." Don't point at "the ranking below": the degraded banner claims a rule-based ranking that is not rendered (known Sev-1, section 8).

## 5. Zero-call evidence

| Check | Baseline (21:31 IST) | Before bring-up (22:01 IST) | After bring-up and checks | After visual check and shutdown (22:17 IST) |
|---|---|---|---|---|
| `.cache/llm_calls.jsonl` lines | 75 | 75 | 75 | 75 |
| JSONL last write | 2026-12-10 09:23:43 IST | 2026-12-10 09:23:43 IST | 2026-12-10 09:23:43 IST | 2026-12-10 09:23:43 IST |
| DB `llm_calls` count | 8 | 8 | 8 | 8 |
| DB `max(created_at)` | 2026-12-10 03:53:29Z | 2026-12-10 03:53:29Z | 2026-12-10 03:53:29Z | 2026-12-10 03:53:29Z |
| Verdict | | EQUAL | EQUAL | EQUAL |

Shutdown: SIGTERM to the started PIDs (leaf processes first, then parents, plus `pkill -P`). The worker logged "worker stopped cleanly". Afterwards there were no listeners on 8000 or 5173, no `app.main`, `app.workers` or `vite` process, and `roottrace-pg` was still Up.

The worker cannot call Gemini on its own here. With `RT_AUTO_INVESTIGATE=false`, alert intake never enqueues an investigation (`backend/app/ingest/alerts.py:327-332`). Before start the job queue held only the recurring `close_incidents` and `poll_alerts` jobs, with no `investigate` job, and `retry_degraded` is still a stub (`backend/app/workers/handlers.py:128-134`). Process environment beats `.env` (pydantic-settings), so the command-line values hold.

## 6. Live-call plan (only if the demo PC dies and a live diagnosis is wanted)

1. Run the quota check below. Go ahead only if the Flash count in the window leaves 5 untouched after a worst case of 3 more calls, so the count must be **12 or fewer**.
2. Open `http://localhost:5173/incidents/INC-0001?tab=diagnosis` and click **Re-run investigation** (`frontend/src/components/incident/IncidentHeader.tsx:132`). It sends `POST /api/incidents/INC-0001/investigations` with body `{}` (or `{"reason": "..."}`); the reply is `202 {investigation_id, status: "queued"}`, or `409 investigation_running` if one is already active (`backend/app/api/investigations.py:42-77`). The worker must be running: the POST only enqueues a job.
3. The run uses the API's `RT_TELEMETRY_SOURCE` (bundle), so it is a replay (`mode: bundle`). The model is `RT_MODEL_INVESTIGATE`; the Dec 10 run recorded `gemini-3.6-flash`. A single fallback call on `RT_MODEL_LIGHT` happens only if `RT_GEMINI_FALLBACK=true` and only when the primary model is unavailable (`backend/app/ai/investigator.py:275-294`).
4. Expected duration: 20–60 s. On Dec 10 it took 22.3 s with one 503 retry. Retries cover 408/429/5xx, timeouts and transport errors (`backend/app/ai/gemini_client.py:237`), at most 3 attempts (`investigator.py:78`). Backoff is `min(20, 2·2^i) + U(0,1)`, about 2–3 s and then 4–5 s (`gemini_client.py:263-265`). Each attempt times out at `RT_GEMINI_TIMEOUT_MS` (default 30 s). Step limit is 240 s. Worst case is 3 timeouts, about 100 s, ending `degraded`.
5. Cost: one run is 1–3 Flash calls (a failed job is not re-queued: `backend/app/investigations/runner.py:147-230` never raises), plus 1 Flash-Lite call if fallback is on.
6. Risk: after a re-run the UI shows only the newest investigation. If it ends degraded, the Dec 10 `done` result is no longer reachable in the UI, only at the API URL in section 3. So decide before clicking.

Quota rule: Flash 20/day, Flash-Lite 50/day. The window resets at 13:30 IST, so if Round 2 is before 13:30 IST Dec 12, the window that opened at 13:30 IST Dec 11 is the one used. It has had **0 calls** (checked 22:0x IST Dec 11). Always keep 5 Flash calls untouched.

Quota check (prints only created_at, model, status; reads no secrets):

```bash
python3 -c '
import json,collections
since="2026-12-11T08:00:00"   # 13:30 IST Dec 11 in UTC; after 13:30 IST Dec 12 use 2026-12-12T08:00:00
rows=[json.loads(l) for l in open(".cache/llm_calls.jsonl") if l.strip()]
win=[(r["created_at"],r["model"],r["status"]) for r in rows if r["created_at"]>=since]
for w in win: print(*w)
print("calls in window:",len(win),dict(collections.Counter(m for _,m,_ in win)))
'
```

## 7. T-30 / T-10 checklist

T-30:
- [ ] Laptop on power; notifications off (Focus mode); close Slack, mail and messages.
- [ ] `.env`, `secrets/`, terminals and the Gemini API key never on the projected screen. Put terminals on a non-shared display.
- [ ] Docker Desktop up; `docker ps --filter name=roottrace-pg` says Up.
- [ ] `lsof -nP -i :8000 -i :5173` is empty.
- [ ] `make rt-db` then `make rt-migrate`.
- [ ] Start the API, worker and UI with the three commands in section 1. Use `VITE_USE_MOCKS=false`, `unset RT_GEMINI_FAULT` and `RT_AUTO_INVESTIGATE=false`. **Never start the worker with `RT_AUTO_INVESTIGATE=true`.**
- [ ] `curl -s http://127.0.0.1:8000/api/health` returns 200 with `"db": "ok"` and `"telemetry_source": "bundle:r-20261204-001"`.
- [ ] Run the quota check (section 6): note the Flash count in the window.
- [ ] Open `http://localhost:5173/incidents/INC-0001?tab=diagnosis`: the replay banner shows; rank 1 is payment / deployment_regression / high.
- [ ] Evaluation page: click **Load report JSON** and upload `eval/reports/2026-12-10/results.json`. Check eval_id `20261208-gemini-3.5-flash-lite-3f798fe`, RT top-1 **6 of 11** (test 3/5), B1 top-1 **1 of 11** (test 0/5). If you see eval_id `20261207-mock-s7-core` or RT 10/11 (test 4/5), the UI is on mocks: restart it with `VITE_USE_MOCKS=false`.

T-10:
- [ ] Health 200 again; the incident page is open in its own tab; the Evaluation tab has the uploaded report (re-upload after any page reload; it is not stored).
- [ ] Quota check again.
- [ ] Do not click Re-run or Investigate unless the live-call plan is in force.

After the demo, stop everything:
- [ ] Ctrl+C the three terminals, or kill the PIDs you started plus their children. Leave `roottrace-pg` running.
- [ ] `lsof -nP -i :8000 -i :5173` is empty; `pgrep -fl 'app.main|app.workers|vite'` shows nothing of yours.

## 8. Known issues on this stand-by

From the Dec 10/11 audit (`docs/eval/r3-2026-12-10.md:103-115`, `docs/eval/eval-v1-summary.md:94-103`). Code freeze: none are fixed.

| Issue | Sev | Owner | Where |
|---|---|---|---|
| Replay banner shows the investigation start time (Dec 10 03:53:21Z), not the bundle capture time (2026-12-04T16:14:17Z) | Sev-2 | SU | `frontend/src/components/incident/DiagnosisTab.tsx:60` |
| Verified citation chips are green on AI-written hypotheses | Sev-1 | SU | `frontend/src/components/incident/CitationChip.tsx:10` |
| Also green: the "verified" badge in the Evidence drawer (new Dec 11, same rule) | Sev-1 | SU | `frontend/src/components/evidence/EvidenceDrawer.tsx:20` |
| "Live" header badge on a replay (it reports the SSE connection) | Sev-3 | SU | `frontend/src/components/incident/IncidentHeader.tsx:104` |
| Header pill always shows "model: —" | Sev-2 | SU | `frontend/src/components/layout/TopNav.tsx:37` |
| Evaluation page needs the manual upload: `GET /api/evaluation` is 404 (router has no routes), so the page shows "Evaluation API endpoint is not yet available on backend" | Sev-2 | MS (route) / SU (page) | `backend/app/api/evaluation.py:13`; `frontend/src/lib/api.ts:481-491` |
| Degraded banner text is hardcoded and claims a rule-based ranking that is not rendered | Sev-1 | SU | `DiagnosisTab.tsx:80`, `:141-162` |
| `/api/health` `gemini_circuit` always "closed" | Sev-2 | deferred | `backend/app/api/health.py:66` |

## 9. Visual checks (TG, Dec 11)

| Check | Expected from code | Result |
|---|---|---|
| Replay banner shows | Banner shows | PASS: blue info banner, "Replay of telemetry captured at 2026-12-10 03:53:21Z" |
| Replay banner time | Should be the Dec 4 capture; code uses the investigation start | FAIL (known Sev-2, SU): shows 2026-12-10 03:53:21Z, when the stand-by investigation ran; the telemetry was captured on Dec 4 (first signal 2026-12-04 16:10:07Z) |
| Verified citation chips colour | Must not be green | FAIL (known Sev-1, SU): the verified E-C, E-L, E-T and E-V chips are green, in the summary text and in "Supporting evidence". The "Evidence-verified" and "Confidence: High" badges are blue |
| Evidence drawer "verified" badge | Green per `EvidenceDrawer.tsx:20` | Not observed (drawer not opened) |
| Evaluation page after uploading `eval/reports/2026-12-10/results.json` | RT top-1 6 of 11, B1 top-1 1 of 11 | PASS: toast "Loaded results.json"; top-1 test RT 3 of 5 (60%), B1 0 of 5 (0%); top-1 all RT 6 of 11 (55%), B1 1 of 11 (9%); matches report.md, not the mock numbers |
