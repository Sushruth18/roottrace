# Code reader and drafted fix: six small bugs

Run 2026-12-29T00:34:23+00:00 with `--no-gemini`.
Shop: `apps/shoplite` at `2d01444273404dd04d8790a101b0a792eff3215a`.

## Counts

| Column | Yes | No | Not run | Applies to (bugs) |
|---|---|---|---|---|
| Line right | 6 of 6 | 0 | 0 | 6 |
| Trigger right | 6 of 6 | 0 | 0 | 6 |
| Draft accepted | 0 of 5 | 0 | 5 | 5 |
| New test failed before | 0 of 5 | 0 | 5 | 5 |
| New test passed after | 0 of 5 | 0 | 5 | 5 |
| All old tests pass | 0 of 5 | 0 | 5 | 5 |
| Feature kept | 0 of 5 | 0 | 5 | 5 |

`Not run` is neither a pass nor a fail.
Runner for drafted code: backend/app/codefix/runner.py does not exist yet.

## Each bug

| Bug | Service | Line right | Trigger right | Draft accepted | New test failed before | New test passed after | All old tests pass | Feature kept |
|---|---|---|---|---|---|---|---|---|
| b1: A missing badge is upper-cased | catalog | yes | yes | not run | not run | not run | not run | not run |
| b2: A currency has no fee entry | payment | yes | yes | not run | not run | not run | not run | not run |
| b3: A pack size is not a number | inventory | yes | yes | not run | not run | not run | not run | not run |
| b4: A weight of zero is divided by | catalog | yes | yes | not run | not run | not run | not run | not run |
| b5: A product code has no region part | inventory | yes | yes | not run | not run | not run | not run | not run |
| b6: A gift note has no sender, and the log has no traceback | order | yes | yes | n/a | n/a | n/a | n/a | n/a |

## Compared with rollback only

The same requests, sent to the commit before the release.

| Bug | Failures stop | Feature lost |
|---|---|---|
| b1 | yes | yes |
| b2 | yes | yes |
| b3 | yes | yes |
| b4 | yes | yes |
| b5 | yes | yes |
| b6 | yes | yes |

## Misses

None in the columns that were run.

## Not run, and does not apply

| Result | Columns | Bugs | Reason |
|---|---|---|---|
| not run | Draft accepted | b1, b2, b3, b4, b5 | no saved draft: Gemini has not been asked |
| not run | New test failed before, New test passed after, All old tests pass, Feature kept | b1, b2, b3, b4, b5 | there is no accepted draft |
| n/a | Draft accepted, New test failed before, New test passed after, All old tests pass, Feature kept | b6 | there is no line to draft from |

## Changes after a result was seen

- 2026-12-29T00:34:23+00:00: harness
- Note, 2026-12-29T00:34:15+00:00: After the first run (b1 and b6), report.py got one line saying whether the runner is there, and run.py got --note. No answer, bug, truth or scoring rule changed.

## What this does not show

- These are six bugs we wrote ourselves, small and in small files. They say
  nothing about how often real bugs are read or fixed correctly.
- The service was given to the reader. In the product the diagnosis names it,
  and it can be wrong.
- The error logging was added with each release. The shop does not log request
  fields with an unhandled error, and without them there is no trigger to find.
- Gemini sees the feature tests: they are in the test file it is sent. So a
  feature that is kept is partly a test it could read.
- The database is the shop tests' stand-in, and the log lines go to the reader
  directly and not through Loki. They are the lines the service really wrote.
- Each service sent 8 failing and 10 working requests, with no other traffic.
- The outgoing check refuses to send code with a name such as
  `injected_dependency`. None of these files has one, so this is not measured.
