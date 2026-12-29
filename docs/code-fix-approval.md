# Approving a code fix

`POST /api/investigations/{id}/code-fix/approve` and `/reject`.

## Who can decide

Both endpoints answer 401 unless `RT_CODE_FIX_DEV_APPROVAL=true` (default off; restart
the API after changing it). Use it for local demos only, with the API on `127.0.0.1`.

**This is the development identity, not real login.** Both endpoints use
`require_role("approver")`, the same as rollback approval: the API takes an active
approver from the `users` table and does not identify the requester. Anyone who can reach
the API can approve. `approved_by` and the audit row name that development user.

Approving runs the drafted code and test in Docker (no network, read-only) and creates a
local branch `fix/<incident>` in the ShopLite clone. Nothing is pushed or deployed.

## What approval checks

- The typed service name equals the diagnosed service.
- The diagnosis is verified, confirmed by a person or confirmed by a remediation (a
  verified rollback), and still current. A newer investigation with a different answer
  still replaces it.
- No person has corrected the diagnosis. A `correct` review refuses approval for good,
  even if only the category changed and a verified rollback later moved the status to
  `confirmed_by_remediation`.
- The release is the one the code reader picks (`app/codefix/release.py`, clone from
  `app/codefix/code_sources.toml`), and the investigation marked it `likely_causal`.
- The submitted, saved and recomputed draft hashes are equal (full release SHA).
- The edit is one of two shapes, inside one function of the failing file:
  a new return expression, or `if <param> is None: <param> = <number>` with that
  parameter's hint optionally widened from `T` to `T | None`.

## Running the proof

Build the test image once: `bash scripts/test_fix.sh --build`.

One approval per draft. After `not_proven`, the branch `fix/<incident>` stays in the
clone; a new run for the same incident needs a new draft and that branch removed.
