# Demo alert profile

Owner: SK. A second set of Prometheus alert timings for the **live demo only**, so that an
incident appears sooner after the change is made on stage.

**For slides:** "demo uses shorter alert for: durations; evaluation bundles use the standard rules".

## What changes

| | Standard | Demo |
|---|---|---|
| `HighErrorRate` `for:` | 1m | 15s |
| `LatencyP95High` `for:` | 2m | 30s |
| Rule group evaluation interval | 15s (global) | 10s |
| Rate window | `[1m]` | `[1m]` (unchanged) |
| Names, expressions, thresholds, labels, annotations | | identical (a test compares them) |

Files: `deploy/observability/prometheus/rules/standard.yaml` and
`deploy/observability/demo-profile/rules.yaml`.

- The rate window stays at `[1m]`: `scrape_interval` is 15 s, so a shorter window would hold
  fewer than 4 scrapes. (App metrics are in fact pushed over OTLP every 10 s, but changing the
  window would also change the expression.)
- Because the annotations are identical, the alert summaries still say "for 1m" and "for 2m"
  under the demo profile. RootTrace shows that text as the alert's description. Say so if asked.

## Why it is demo-only

- Shorter `for:` means a brief blip can open an incident, which uses a Gemini call.
- The evaluation bundles were captured with the standard rules. A bundle captured under other
  timings would not be comparable.

## Expected S7 timeline

Only the standard column is measured. **The demo column is an estimate; no run has been made
under the demo profile.** Seconds after the injection.

| Step | Standard (Dec 5 live) | Demo (estimate) | How the estimate is made |
|---|---|---|---|
| Alert condition true | 65 | 54 to 65 | unchanged by the profile; 54 was the Dec 5 rehearsal |
| Alert firing | 132 | 74 to 85 | + 20: the first 10 s evaluation at least 15 s later |
| Incident created | 148 | **78 to 101** | + 4 to 16 for the alert poll (the two Dec 5 runs) |
| Hypotheses available | 160 | 90 to 113 | + about 12 for the investigation |

**The 60 to 75 s target for "injection to incident" is not expected to be met.** The condition
itself takes 54 to 65 s to become true (new payment pods, metric export every 10 s, the 5xx
ratio crossing 5%), and no `for:` setting shortens that. The profile saves about 50 to 70 s.
Rehearse once and use the measured number.

For `LatencyP95High` (S4, Dec 5 rehearsal: 169 s standard) the same arithmetic gives about 80 s.

## How to switch

```
make demo-profile       # shortly before the demo
make check-demo         # every required row OK?
make standard-profile   # right after the demo
make check
```

`make obs-up` also puts the standard rules back.

A switch applies the profile's hash-named `prometheus-rules` ConfigMap, points the Prometheus
Deployment's `rules` volume at it, waits for the new pod, and confirms the `for:` values with
`GET /api/v1/rules`. `/-/reload` is not enabled, so Prometheus restarts (about 20 s). Switching
to the profile that is already active changes nothing. The mounted ConfigMap carries the
annotation `roottrace.io/alert-profile: standard|demo`; the profile never appears in alert
labels or annotations.

What a switch does to the rest:

- **Alert poller:** while Prometheus is down it gets no answer and resolves nothing. A restart
  forgets pending and firing alerts (Prometheus restores `for:` state only for rules with
  `for:` of 10 min or more), so the poller would then mark them resolved. Both targets therefore
  **refuse while any alert is pending or firing**; `FORCE=1` overrides.
- **Change watcher:** none. It watches `shop` only.
- **Metrics:** no gap was seen after two switches on Dec 8 (the Collector retries its pushes).

## Capture guard

Bundles are captured only under the standard rules:

- `inject.py run --capture` refuses to start, before the baseline wait, unless the standard
  rules are loaded. `--allow-noisy-baseline` does not override this.
- `batch.py` preflight has the check `alert profile = standard`.
- `make demo-profile` refuses while a capture run or a batch is running.
- If the profile cannot be read, or the annotation and the loaded rules disagree, the capture is
  refused.

Injections without `--capture` work under either profile.

## `make check` and `make check-demo`

One read-only table (`scripts/check.py`). Exit status is non-zero if any required row is not OK;
`INFO` rows never fail. `check-demo` additionally requires the demo profile and at least 5 calls
left today on the investigation model.

"Left" means calls the app will still send: `limits.toml` holds back `demo_reserve` (5) of the
20 Flash calls per day, and **no caller in the app uses that reserve** today, so the app stops
at 15. The model is `RT_MODEL_INVESTIGATE` if exported, otherwise the model of the last
investigation call (`.env` is not read).
