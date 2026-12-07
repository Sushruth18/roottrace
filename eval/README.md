# Evaluation

Every system answers the same frozen telemetry bundle with the same Gemini model and the
same output schema. A scorer compares the answers with the sealed ground truth, which is
read only after all answers exist. Every run goes into the report, misses and crashes too.

Built: the harness and two systems. Not built yet: `score.py`, `report.py`, `faults.py`.

## Run

From the repo root (plain `python` does not have the dependencies):

```bash
# The plan only: sizes and times. No model, no key, nothing written.
uv run --project backend python eval/run_eval.py --systems RT,B1 --runs core --dry-run

# The evaluation.
uv run --project backend python eval/run_eval.py --systems RT,B1 --runs core --k 1 --model light
```

Commit first: the answers carry the git SHA, and `git_dirty` in the manifest says if the
code differed from it.

| Option | Meaning |
|---|---|
| `--systems` | `RT` (the full pipeline), `B1` (raw-log baseline, [docs](../docs/eval/b1-baseline.md)) |
| `--runs` | `core`, `dev`, or IDs from [runs.yaml](runs.yaml) |
| `--k` | repetitions per Gemini system |
| `--model` | `light` (`RT_MODEL_LIGHT`) or `investigate` (`RT_MODEL_INVESTIGATE`) |
| `--max-calls N` | at most N HTTP requests; one is kept back for each job still to come |
| `--out DIR` | default `eval/answers/<UTC date>-<model>-<git sha>/` |
| `--resume` | carry on in `--out` (required) |
| `--no-gemini` | build everything, send nothing |

Fixed for every run, whatever `.env` says: thinking `low`, 4096 output tokens, 120 s
timeout, no fallback model, never the demo reserve, a fresh circuit breaker per job.

## Outputs

```
<out>/manifest.json               what was run: SHA, model, prompt versions and hashes,
                                  B1 cap, times, counts by status
<out>/<system>/<run>.r<k>.json    one answer (format: answer.py)
<out>/<system>/<run>.r<k>.prev-N.json   an earlier answer of the same job, kept
```

| Status | Meaning | `--resume` |
|---|---|---|
| `answered` | the model answered | skipped |
| `degraded` | RT only: no model answer; `rule_based_ranking` is the scorer's ranking, not hypotheses | skipped |
| `failed` | a crash, a refused prompt, or B1 got no usable answer | run again |
| `not_run_quota` | stopped by a quota | run again |

The console shows statuses and counts only, nothing a system said.

## Quota and resume

A 429 after all attempts, the daily cap, or `--max-calls` stops the evaluation: that job and
all later ones are written as `not_run_quota`, and the exit code is 3. Later:

```bash
uv run --project backend python eval/run_eval.py --systems RT,B1 --runs core --k 1 \
    --model light --resume --out eval/answers/<eval_id>
```

Resume is refused if the model, a prompt, the B1 cap, the call settings or `--no-gemini`
differ from the first invocation. A changed git SHA is noted in the manifest.

Pacing: no rolling minute has more than 200,000 estimated input tokens, and B1 calls are at
least 65 s apart. The quota day resets at midnight Pacific (1:30 pm IST). Limits:
[model decision](../docs/ai/model-decision-2026-12-07.md).

## Alerts

Every system gets the same list ([alerts.py](alerts.py)): each `(name, service)` that reached
firing in the bundle's `ALERTS` history, dated at its `activeAt`, plus alerts a person filed.
Only name, service, severity and first-fired time are passed. The bundle's `alerts[]` is not
used for Prometheus alerts: it holds only what was still active at capture.

## Tests

```bash
uv run --project backend pytest eval/tests
```

They are not part of `make rt-test`. They read the dev bundle only and send nothing. Do not
run `ruff format` on the `eval/` folder itself: it also rewrites code blocks in
`eval/bundles/README.md`. Pass the `.py` files.
