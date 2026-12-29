# Code reader and drafted fix: six small bugs

Run 2026-12-29T02:42:13+00:00 with `--no-gemini`.
Shop: `apps/shoplite` at `2d01444273404dd04d8790a101b0a792eff3215a`.

## Counts

| Column | Yes | No | Not run | Applies to (bugs) |
|---|---|---|---|---|
| Line right | 6 of 6 | 0 | 0 | 6 |
| Trigger right | 6 of 6 | 0 | 0 | 6 |
| Draft accepted | 5 of 5 | 0 | 0 | 5 |
| New test failed before | 5 of 5 | 0 | 0 | 5 |
| New test passed after | 4 of 5 | 1 | 0 | 5 |
| All old tests pass | 5 of 5 | 0 | 0 | 5 |
| Feature kept | 5 of 5 | 0 | 0 | 5 |

`Not run` is neither a pass nor a fail.
Runner for drafted code: used.

## Each bug

| Bug | Service | Line right | Trigger right | Draft accepted | New test failed before | New test passed after | All old tests pass | Feature kept |
|---|---|---|---|---|---|---|---|---|
| b1: A missing badge is upper-cased | catalog | yes | yes | yes | yes | yes | yes | yes |
| b2: A currency has no fee entry | payment | yes | yes | yes | yes | yes | yes | yes |
| b3: A pack size is not a number | inventory | yes | yes | yes | yes | yes | yes | yes |
| b4: A weight of zero is divided by | catalog | yes | yes | yes | yes | yes | yes | yes |
| b5: A product code has no region part | inventory | yes | yes | yes | yes | no | yes | yes |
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

| Bug | Column | Result | Reason |
|---|---|---|---|
| b5 | New test passed after | no | it fails with the fix: 1 failed |

## Drafts

Requests to Gemini for these drafts: 6 (limit 10).
Model: `gemini-3.5-flash-lite`.
One draft per bug, saved as it came and never asked for again.
Asked for with prompt v1 and scored by the checks that belong to it.
The product now uses prompt v2 (`code_fix_v2.md`) and two more checks: the new
test and the change must have a form that approval accepts. These results do
not measure v2.

### b1: A missing badge is upper-cased

Accepted by the fixed checks. Its tests are below, and a person must read it.

````diff
- 67 |     return ProductCard(sku=row[0], title=row[1], badge=row[2].upper())
+ 67 |     badge = row[2].upper() if row[2] is not None else ""
+ 68 |     return ProductCard(sku=row[0], title=row[1], badge=badge)
````

### b2: A currency has no fee entry

Accepted by the fixed checks. Its tests are below, and a person must read it.

````diff
- 25 | FEE_BASIS_POINTS = {"USD": 290, "EUR": 250, "GBP": 240}
+ 25 | FEE_BASIS_POINTS = {"USD": 290, "EUR": 250, "GBP": 240, "INR": 270}
````

### b3: A pack size is not a number

Accepted by the fixed checks. Its tests are below, and a person must read it.

````diff
- 79 |     return stock // int(pack_size)
+ 79 |     try:
+ 80 |         size = int(pack_size)
+ 81 |     except ValueError:
+ 82 |         return 0
+ 83 |     return stock // size
````

### b4: A weight of zero is divided by

Accepted by the fixed checks. Its tests are below, and a person must read it.

````diff
- 65 | def _unit_price(price_cents: int, net_weight_g: int) -> int:
+ 65 | def _unit_price(price_cents: int, net_weight_g: int) -> int:
+ 66 |     if not net_weight_g:
+ 67 |         return 0
````

### b5: A product code has no region part

Accepted by the fixed checks. Its tests are below, and a person must read it.

````diff
- 80 |     parts = sku.split("-")
+ 80 |     parts = sku.split("-")
+ 81 |     if len(parts) < 3:
+ 82 |         raise HTTPException(400, "invalid sku format")
````

## How the drafts were tested

- The same image and isolation as the product, but a separate launcher
  (`launcher.py`). The product's own runner was not used and not changed.
- `tests/test_leak_audit.py` was left out of the copies.
- The launcher was added after the drafts were seen.
- The product's approval would refuse these v1 drafts because of the style of
  their tests: each test takes a fixture. It would also refuse the form of
  all five changes. So this measures the fixes, not the approval step.
- Each new test was added to the test file of its bug's service. The product
  puts it in a file of its own.
- "All old tests" is every test but the new one, which has its own columns.
- A new test that fails before the fix counts only if the output shows the bug's
  own error at the bug's own line.
- `--tb=short` in place of `--tb=no` is what keeps the reason of a failure. The
  end of every output is in `test_runs.json`.
- The product also drops what docker writes to stderr; the launcher keeps it.

| Part | `scripts/test_fix.sh` | `launcher.py` |  |
|---|---|---|---|
| isolation | `--rm` | `--rm` | same |
| isolation | `--pull=never` | `--pull=never` | same |
| isolation | `--network=none` | `--network=none` | same |
| isolation | `--read-only` | `--read-only` | same |
| isolation | `--cap-drop=ALL` | `--cap-drop=ALL` | same |
| isolation | `--security-opt=no-new-privileges` | `--security-opt=no-new-privileges` | same |
| isolation | `--user=10001:10001` | `--user=10001:10001` | same |
| isolation | `--memory=512m` | `--memory=512m` | same |
| isolation | `--memory-swap=512m` | `--memory-swap=512m` | same |
| isolation | `--pids-limit=128` | `--pids-limit=128` | same |
| isolation | `--cpus=2` | `--cpus=2` | same |
| isolation | `--tmpfs /tmp:rw,nosuid,nodev,noexec,size=64m` | `--tmpfs /tmp:rw,nosuid,nodev,noexec,size=64m` | same |
| isolation | `--log-driver=none` | `--log-driver=none` | same |
| read-only mount | `/work/shoplite` | `/work/shoplite` | same |
| read-only mount | `/work/tests` | `/work/tests` | same |
| read-only mount | `/work/scripts` | `/work/scripts` | same |
| read-only mount | `/work/sql` | `/work/sql` | same |
| read-only mount | `/work/loadgen` | `/work/loadgen` | same |
| read-only mount | `/work/pyproject.toml` | `/work/pyproject.toml` | same |
| image | `roottrace-shop-tests:local` | `roottrace-shop-tests:local` | same |
| time limit | `timeout -k 5s 180s` | `timeout -k 5s 180s` | same |
| pytest | `python` | `python` | same |
| pytest | `-m pytest` | `-m pytest` | same |
| pytest | `-q` | `-q` | same |
| pytest | `--color=no` | `--color=no` | same |
| pytest | `--tb=no` | - | differs |
| pytest | `-p no:cacheprovider` | `-p no:cacheprovider` | same |
| pytest | `-p no:warnings` | `-p no:warnings` | same |
| pytest | - | `--tb=short` | differs |

## What pytest said

### b1

| Run | Result |
|---|---|
| New test, without the fix | 1 failed |
| New test, with the fix | 1 passed |
| All old tests, with the fix | 234 passed, 1 deselected |

Without the fix, the new test reached the bug:

````text
  File "/work/shoplite/services/catalog.py", line 67, in _card
    return ProductCard(sku=row[0], title=row[1], badge=row[2].upper())
                                                       ^^^^^^^^^^^^
AttributeError: 'NoneType' object has no attribute 'upper'
````

### b2

| Run | Result |
|---|---|
| New test, without the fix | 1 failed |
| New test, with the fix | 1 passed |
| All old tests, with the fix | 234 passed, 1 deselected |

Without the fix, the new test reached the bug:

````text
  File "/work/shoplite/services/payment.py", line 113, in processing_fee
    return amount_cents * FEE_BASIS_POINTS[currency] // 10_000
                          ~~~~~~~~~~~~~~~~^^^^^^^^^^
KeyError: 'INR'
````

### b3

| Run | Result |
|---|---|
| New test, without the fix | 1 failed |
| New test, with the fix | 1 passed |
| All old tests, with the fix | 234 passed, 1 deselected |

Without the fix, the new test reached the bug:

````text
shoplite/services/inventory.py:79: in full_packs
    return stock // int(pack_size)
                    ^^^^^^^^^^^^^^
E   ValueError: invalid literal for int() with base 10: 'n/a'
````

### b4

| Run | Result |
|---|---|
| New test, without the fix | 1 failed |
| New test, with the fix | 1 passed |
| All old tests, with the fix | 234 passed, 1 deselected |

Without the fix, the new test reached the bug:

````text
  File "/work/shoplite/services/catalog.py", line 66, in _unit_price
    return price_cents * 100 // net_weight_g
           ~~~~~~~~~~~~~~~~~~^^~~~~~~~~~~~~~
ZeroDivisionError: integer division or modulo by zero
````

### b5

| Run | Result |
|---|---|
| New test, without the fix | 1 failed |
| New test, with the fix | 1 failed |
| All old tests, with the fix | 234 passed, 1 deselected |

Without the fix, the new test reached the bug:

````text
  File "/work/shoplite/services/inventory.py", line 81, in region_of
    return parts[2]
           ~~~~~^^^
IndexError: list index out of range
````

New test, with the fix, end of the output:

````text
------------------------------ Captured log call -------------------------------
ERROR    shoplite.inventory:inventory.py:98 stock region request failed
Traceback (most recent call last):
  File "/work/shoplite/services/inventory.py", line 96, in get_region
    region = region_of(sku)
             ^^^^^^^^^^^^^^
  File "/work/shoplite/services/inventory.py", line 82, in region_of
    raise HTTPException(400, "invalid sku format")
fastapi.exceptions.HTTPException: 400: invalid sku format
=========================== short test summary info ============================
FAILED tests/test_inventory.py::test_region_invalid_sku - assert 500 == 400
1 failed in 0.10s
````

## Review of the drafts by reading

Written on 2026-12-29 by an AI reviewer, after seeing the drafts and before any test ran.
It is an opinion and changes no score above.

- b1: Looks reasonable; assumes an empty badge is fine.
- b2: Invented a fee for INR and did not say it was a guess. Its test expects the same number, so a pass would prove nothing about the fee.
- b3: Stops the error, but reports 0 packs for a product in stock.
- b4: Stops the error, but shows a price of 0. States the assumption.
- b5: Probably does not fix it; the route would turn the 400 into a 500.

"Accepted" means the draft passed form and safety checks, not that it is correct, so a person approves every fix.

## Did the review notes turn out right?

Written on 2026-12-29 by an AI (Claude), after the tests ran, from their output. It changes no score.

- b1: Right. The fix works in every test. An empty badge for a product without one is still an assumption: the new test expects exactly that, so it does not confirm it.
- b2: Right. The tests pass, and they prove nothing about the fee: 270 is the draft's own number, in the change and in its test. A person must supply the real fee.
- b3: Right. The error is gone, and the new test itself expects 0 packs for 100 units in stock. The score is yes; the answer to the customer is doubtful.
- b4: Right. The error is gone, and the new test itself expects a price of 0 per 100 g. The draft states that assumption; a person must decide on it.
- b5: Right, and no longer only probable. The function raises the 400, the route catches it and answers 500, so the new test still fails with the fix.

## Not run, and does not apply

| Result | Columns | Bugs | Reason |
|---|---|---|---|
| n/a | Draft accepted, New test failed before, New test passed after, All old tests pass, Feature kept | b6 | there is no line to draft from |

## Changes after a result was seen

- 2026-12-29T00:34:23+00:00: harness
- 2026-12-29T00:39:01+00:00: harness
- 2026-12-29T00:39:46+00:00: harness
- 2026-12-29T00:44:49+00:00: harness
- 2026-12-29T02:38:31+00:00: draft checks, draft code, harness, reader
- Note, 2026-12-29T00:34:15+00:00: After the first run (b1 and b6), report.py got one line saying whether the runner is there, and run.py got --note. No answer, bug, truth or scoring rule changed.
- Note, 2026-12-29T00:39:22+00:00: Before any draft was asked for: a limit of 10 requests, raw replies saved, a Drafts section and one more limit in the report. Prompt, checks, reader, bugs and truth did not change.
- Note, 2026-12-29T00:44:40+00:00: After the drafts were seen: a report section with notes from reading them (review.json). No score, draft, bug, truth, prompt or check changed.
- Note, 2026-12-29T01:33:23+00:00: The product moved to prompt v2 and one more check: the new test must have the form that approval accepts (app/codefix/apply.py). The saved drafts stay on v1 and its checks; a replay gave the same scores. All five of their tests take a fixture, so the product would now refuse them.
- Note, 2026-12-29T01:42:39+00:00: The product got a second new check and prompt v2 a rule 12: the change itself must have a form that approval accepts. The saved drafts stay on v1 and its checks; a replay gave the same scores.
- Note, 2026-12-29T02:38:09+00:00: After the drafts were seen, and before any draft was tested: launcher.py was added. It runs the saved drafts in the product's image with the product's isolation. The report got the sections on tests and on the review notes. No draft, bug, truth, prompt, check or score.py changed.

## What this does not show

- These are six bugs we wrote ourselves, small and in small files. They say
  nothing about how often real bugs are read or fixed correctly.
- The bugs were written after reading the reader's code, and they are small and
  clean, so this is not a general success rate.
- The service was given to the reader. In the product the diagnosis names it,
  and it can be wrong.
- The error logging was added with each release. The shop does not log request
  fields with an unhandled error, and without them there is no trigger to find.
- Gemini sees the feature tests: they are in the test file it is sent. So a
  feature that is kept is partly a test it could read.
- The database is the shop tests' stand-in, and the log lines go to the reader
  directly and not through Loki. They are the lines the service really wrote.
- Each service sent 8 failing and 10 working requests, with no other traffic.
- Drafted code is tested without `tests/test_leak_audit.py`. It tests a
  script of RootTrace that is not part of the shop, so it cannot load there.
- The outgoing check refuses to send code with a name such as
  `injected_dependency`. None of these files has one, so this is not measured.
