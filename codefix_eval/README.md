# codefix_eval

Measures the code reader (`backend/app/codefix/`) and its drafted fix on six small bugs.
It is separate from `eval/`, which measures the diagnosis.

```
cd apps/shoplite && uv sync --frozen --no-default-groups --group dev   # once
make rt-db                                                             # once
cd backend
uv run python ../codefix_eval/run.py --no-gemini             # sends nothing
uv run python ../codefix_eval/run.py --no-gemini --bugs b1   # the others: "not run"
uv run python ../codefix_eval/run.py --gemini                # real calls: ask first
```

For each bug: copy the tracked files of `apps/shoplite` at a fixed commit into a temporary
git clone, commit the release on top, run the service in a child process, give its real log
lines to the real reader in a throwaway `rt_test_...` database, draft, test, score. The copy
is deleted when its bug is finished.

| File | What it holds |
|---|---|
| `bugs.py` | the six releases, their feature tests and requests |
| `truth.json` | the right answers, written and hashed before the first run; only `score.py` opens it |
| `drafts/` | one saved Gemini answer per bug, never written twice; `--no-gemini` replays them |
| `review.json` | notes from reading the drafts, shown in the report; no score uses them |
| `history.jsonl` | every run with a hash of each part, only ever added to |
| `results.json`, `report.md` | the last run |

- The saved drafts are replayed with prompt v1 and its checks (`VERSION` in `drafts.py`). The
  product uses v2.
- Drafted code runs only through `runner.py`. Until the isolated runner is connected there,
  the test columns say "not run".
- If a bug itself is broken, fix it, run `--record-truth --why "..."` and rerun. Do not
  swap a bug because the reader misses it.
