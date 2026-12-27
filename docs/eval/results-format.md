# results.json: what the Evaluation page reads

Written by `eval/report.py` to `eval/reports/<date>/results.json`, next to `report.md`.
Schema: [`eval/results.schema.json`](../../eval/results.schema.json) (the tests validate
against it). Metrics: [metrics.md](metrics.md).

## Top level

| Field | Type | Meaning |
|---|---|---|
| `version` | `1` | format version |
| `eval_id`, `git_sha`, `git_dirty` | string, string, bool | what ran |
| `generated_at` | ISO time | when this file was written |
| `k`, `b1_token_cap` | int | repetitions; B1's cap |
| `answers_per_run` | `{system: int}` | answers per run of each system: A0 and B2 give 1 whatever `k` is. Absent in version 1's file, where `k` holds for all |
| `prompts` | `{system: {version, sha256}}` | systems that ask Gemini |
| `rules` | `{system: version}` | systems that do not (A0, B2). Absent in version 1's file |
| `summary` | list, one per system | **SummaryTable** |
| `citation_grades` | object or null | `{sampled, graded, supports, partly, does_not_support}` |
| `runs` | list, one per run, system and repetition | **RunTable** |
| `failures` | list, one per thing wrong | **FailureList** |
| `excluded`, `unscored` | list of run IDs | excluded at capture; no usable ground truth |
| `b1_limitation`, `threats` | string, list of strings | print these with the numbers |

## SummaryTable: `summary[]`

`top1`, `service_top1` and `top3` are each `{test, dev, all}` of `{correct, total}`.
**Show the counts with any percentage** ("3 of 5 (60%)").

Also: `false_positives {count, total, unanswered}`, `no_cause_correct`, `coincidental_ok`,
`citations {verified_system, cited, invented, shown_invented, dropped_anywhere}`,
`tokens {input, output, thinking}`, `cost_usd {stats, total, unknown}`, `latency_s`, `api`.
A `stats` object is `{mean, median, max, n}` or null. A null cost is "unknown", not 0.

**B2 names a service, never a cause.** Its `top1`, `top3`, `false_positives` and
`no_cause_correct` are 0 of 0: show "not judged", not 0%. In `runs[]` the matching fields
are null. Only `service_top1` compares it with the others.

## RunTable: `runs[]`

`status` is `answered`, `degraded`, `failed`, `not_run_quota` or `missing`. `answer` is the
rank-1 hypothesis or null. `truth` is `{service, categories, harmless}` or null. `rule_based`
is a degraded job's first candidate: label it "rule-based (not scored)". Every run has a row;
do not filter any out by default.

## FailureList: `failures[]`

`kind` is one of `miss`, `false_positive`, `harmless_change`, `degraded`, `failed`,
`not_run`, `missing`, `unscored`, `invented_citation`, `unsupported_citation`. `answer` and
`truth` are ready-made strings.

## UI rules

Nothing AI-written is shown as green or "resolved" (CLAUDE.md). A correct score is not a
reason to colour an answer green.

## Example (made-up values, shortened)

```json
{
  "version": 1,
  "eval_id": "20990101-gemini-3.5-flash-lite-abc1234",
  "summary": [
    {
      "system": "RT",
      "top1": {
        "test": {"correct": 1, "total": 2},
        "dev": {"correct": 1, "total": 2},
        "all": {"correct": 3, "total": 5}
      },
      "false_positives": {"count": 0, "total": 2, "unanswered": 0},
      "cost_usd": {"stats": {"mean": 0.01, "median": 0.01, "max": 0.01, "n": 5}, "total": 0.05, "unknown": 1}
    }
  ],
  "runs": [
    {
      "run_id": "r-20990101-003",
      "system": "RT",
      "repetition": 1,
      "split": "test",
      "kind": "fault",
      "status": "answered",
      "answer": {"service": "payment", "category": "cpu_saturation", "level": "medium"},
      "truth": {"service": "payment", "categories": ["network_latency"], "harmless": []},
      "correct_top1": false,
      "in_top3": true
    }
  ],
  "failures": [
    {
      "run_id": "r-20990101-003",
      "system": "RT",
      "repetition": 1,
      "split": "test",
      "kind": "miss",
      "detail": "wrong category, in top 3",
      "answer": "payment / cpu_saturation (medium)",
      "truth": "payment / network_latency"
    }
  ]
}
```
