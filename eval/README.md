# Evaluation

Every system answers the same frozen telemetry bundle; those that ask Gemini use the same
model and output schema. A scorer compares the answers with the sealed ground truth, which is
read only after all answers exist. Every run goes into the report, misses and crashes too.

The order is **run_eval -> validate the ground truth -> score (which writes the report)**.
Scoring is TG's step; nobody else opens the ground truth. Metrics:
[docs/eval/metrics.md](../docs/eval/metrics.md).

## Run

From the repo root (plain `python` does not have the dependencies):

```bash
# The plan only: sizes and times. No model, no key, nothing written.
uv run --project backend python eval/run_eval.py --systems RT,B1 --runs core --dry-run

# The evaluation.
uv run --project backend python eval/run_eval.py --systems RT,B1 --runs core --k 1 --model light

# Version 2: four systems on the sealed set. A dry run opens the bundles too.
uv run --project backend python eval/run_eval.py --systems RT,B1,A0,B2 --runs v2 --k 2 \
    --model light --dry-run
```

Commit first: the answers carry the git SHA, and `git_dirty` in the manifest says if the
code differed from it.

| Option | Meaning |
|---|---|
| `--systems` | `RT` (the full pipeline), `B1` (raw-log baseline, [docs](../docs/eval/b1-baseline.md)), `A0` (Hypocenter without Gemini) and `B2` (loudest service), both [fixed rules](../docs/eval/a0-b2-baselines.md) |
| `--runs` | `core`, `dev`, `v2`, or IDs from [runs.yaml](runs.yaml) |
| `--k` | repetitions per Gemini system. `A0` and `B2` always answer once: rules do not vary |
| `--model` | `light` (`RT_MODEL_LIGHT`) or `investigate` (`RT_MODEL_INVESTIGATE`) |
| `--max-calls N` | at most N HTTP requests; a job starts only if its full attempt budget fits (RT 3, B1 3) |
| `--out DIR` | default `eval/answers/<UTC date>-<model>-<git sha>/` |
| `--resume` | carry on in `--out` (required) |
| `--no-gemini` | build everything, send nothing |
| `--fault MODE` | every Gemini call fails on purpose (`429`, `503`, `invalid_json`, `timeout`) |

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
| `degraded` | RT only: no model answer; `rule_based_ranking` is the scorer's ranking, not hypotheses | run again after a transient API error, else skipped |
| `failed` | a crash, a refused prompt, or B1 got no usable answer | run again after a crash or a transient API error, else skipped |
| `not_run_quota` | stopped by a quota | run again |

A transient API error is HTTP 429, 500, 503, 504, a timeout or a connection error on the
job's last request. Invalid output, a refused prompt and a rejected request are results. The
rule is the same for every system; a replaced answer is kept as `.prev-N`, listed in the report and counted in M12
([metrics](../docs/eval/metrics.md#m12-api-failure-rate)).

The console shows statuses and counts only, nothing a system said.

## Quota and resume

A 429 after all attempts, the daily cap, or `--max-calls` stops the evaluation: that job and
all later ones are written as `not_run_quota`, and the exit code is 3. Later:

```bash
uv run --project backend python eval/run_eval.py --systems RT,B1 --runs core --k 1 \
    --model light --resume --out eval/answers/<eval_id>
```

`A0` and `B2` need no quota, no key and no pacing: a quota stop leaves them running.

Resume is refused if the model, a prompt, the rules of A0 or B2, the B1 cap, the call settings or `--no-gemini`
differ from the first invocation. A changed git SHA is noted in the manifest.

Pacing: no rolling minute has more than 200,000 estimated input tokens, and B1 calls are at
least 65 s apart. The quota day resets at midnight Pacific (1:30 pm IST). Limits:
[model decision](../docs/ai/model-decision-2026-12-07.md).

## Run sets

| Set in runs.yaml | What | Split |
|---|---|---|
| `core` | eval v1's 12 runs, now practice runs | per fault type the first is dev, the later ones test |
| `v2` | 10 sealed runs. They existed while the prompt was being tuned, but nobody opened them | every run with a cause is test |
| `dev_tuning` | the first tuning run | never scored |

A report covers the whole of each set its answers come from, so a run nobody answered shows
as missing. Controls keep the split `control` in every set.

## Score and report

After all answers exist, from the repo root:

```bash
# 1. Every file parses, has its fields and was injected inside its bundle's window.
#    Prints run IDs and field names, never a value.
uv run --project backend python eval/score.py --validate-ground-truth eval/ground_truth

# 2. Score and write eval/reports/<UTC date>/{report.md, results.json, m5_grading.csv}.
uv run --project backend python eval/score.py \
    --answers eval/answers/<eval_id> --ground-truth eval/ground_truth

# 3. After grading the "grade" column of m5_grading.csv, score again with it.
uv run --project backend python eval/score.py \
    --answers eval/answers/<eval_id> --ground-truth eval/ground_truth \
    --out eval/reports/<date> --m5-graded eval/reports/<date>/m5_grading.csv
```

A graded `m5_grading.csv` is never overwritten. Answers made with `--no-gemini` or `--fault`
are refused. Format of `results.json`: [results-format.md](../docs/eval/results-format.md).

## R3: Gemini unavailable

```bash
uv run --project backend python eval/run_eval.py --systems RT --runs dev --k 1 --model light \
    --fault 429 --out .local/r3/
```

Nothing is sent, no key is needed and the daily-cap ledger is not written. Expected: 3
attempts with about 2 s and 4 s between them, status `degraded`, a reason ending "(injected
fault for robustness test)", and the rule-based ranking. For the same thing in the running
app, see [app/ai/README.md](../backend/app/ai/README.md#forced-gemini-failures-r3-and-the-demo).
`RT_GEMINI_FAULT=<mode>` in the environment does the same as `--fault`.

## Alerts

Every system gets the same list ([alerts.py](alerts.py)): each `(name, service)` that reached
firing in the bundle's `ALERTS` history, dated at its `activeAt`, plus alerts a person filed.
Only name, service, severity and first-fired time are passed. The bundle's `alerts[]` is not
used for Prometheus alerts: it holds only what was still active at capture.

## Tests

```bash
uv run --project backend pytest eval/tests
uv run --project backend ruff check eval   # from the repo root: import order depends on it

# The same tests in about 40 s, one process per file:
ls eval/tests/test_*.py | xargs -P 6 -n 1 uv run --project backend pytest -q
```

They are not part of `make rt-test`. They read practice bundles only and send nothing.
`test_v1_unchanged.py` holds version 1's report to what it was before version 2 existed. Do not
run `ruff format` on the `eval/` folder itself: it also rewrites code blocks in
`eval/bundles/README.md`. Pass the `.py` files.
