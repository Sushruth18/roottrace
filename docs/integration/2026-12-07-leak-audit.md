# Leak audit, 2026-12-07

**Result: PASS.** Ground-truth leak: 0 hits in 13 bundles. Secrets prep: 0 gitleaks
findings in the full git history.

- Date: 2026-12-07
- Git sha: `df65466e87085f3620fdda2162e7a2dedc0ff3c9` (`main`). The working tree also had an
  uncommitted change to `backend/app/ai/limits.toml`; the bundles were unchanged.
- Tools: gitleaks 8.30.1, `scripts/leak_grep_bundles.sh`, `app.telemetry.leakscan`

## Bundles

13 bundles in `eval/bundles/`: 10 core runs, 2 control runs and the Dec 4 dev bundle
(`r-20261204-001`). The scenario mapping is sealed and is not recorded here.

| | | | |
|---|---|---|---|
| r-20261204-001 | r-20261205-001 | r-20261205-002 | r-20261205-003 |
| r-20261206-002 | r-20261206-003 | r-20261206-004 | r-20261206-005 |
| r-20261206-007 | r-20261206-008 | r-20261206-009 | r-20261207-001 |
| r-20261207-002 | | | |

## Word lists

All matching ignores case unless noted.

**`leak_grep_bundles.sh`** (decompressed bytes): `chaos`, `networkchaos`, `podnetworkchaos`,
`podchaos`, `stresschaos`, `scenario`, `inject`, `ground_truth`, `exp-<8 hex>`,
`crash-on-start`, `cache_growth`, `admin port` (also `_`, `-`, joined), `fault`, `decoy`,
`red herring`, `false positive`, `c1-`, `c2-`, `coincidental`, `step_gap`.

**`leakscan`** (every key and string of the parsed JSON): `fault`, `chaos`, `scenario`,
`inject`, `canary`/`canarie`, `ground truth`, plus another run's ID and a run record file
name.

**Strict pass** (no word boundaries): `chaos`, `fault`, `scenario`, `inject`,
`canary`/`canarie`, `ground truth`. This catches joined names such as `IOChaos`, which the
two lists above can miss.

## Results

| # | Check | Scope | Result |
|---|---|---|---|
| 1 | `leak_grep_bundles.sh` | 13 bundles | **PASS**: 0 hits, so no file or word to list |
| 2a | gitleaks inside the `.gz` files (`make leak-scan-bundles`) | `eval/bundles/`, 17.24 MB scanned | **PASS**: 0 findings |
| 2b | `leakscan` module (same target) | 13 bundles | **PASS**: 0 findings |
| 3a | gitleaks, full git history, `.gitleaks.toml`, `--redact` | 50 commits, 3.62 MB | **PASS**: 0 findings |
| 3b | Same, with `--max-archive-depth 3` (opens committed bundles) | 50 commits, 20.86 MB | **PASS**: 0 findings |
| 4a | k8s events about chaos objects | 114 events | **PASS**: 0 |
| 4b | `9000` in a URL or port context | 13 bundles | **PASS**: 0 |
| 4c | NetworkChaos and `tc` words | 13 bundles | **PASS**: 0 |
| 4d | The C1 manual alert's text present exactly once | 13 bundles | **PASS**: see below |
| 4e | Scenario IDs `S1`-`S7`, `C1`, `C2` in any key or string | 13 bundles | **PASS**: 0 |
| 4f | Run IDs | 13 bundles | **PASS**: see below |
| - | Strict pass | 13 bundles | **PASS** after false positives (48 hits, all "default") |

Checks 4a to 4f have the same result in every bundle, apart from where the one manual alert
sits.

### How check 4 was done

- **4a.** An event counted if its namespace was `chaos-testing` or `chaos-mesh`, its object
  kind ended in `Chaos`, or its object name, message or reporting component contained
  `chaos`. Bundle events carry no API group, so `chaos-mesh.org` could not be tested as a
  field; the strict pass finds no `chaos` anywhere in any bundle.
- **4b.** Counted `:9000`, `port...9000`, `9000/tcp`, `9000/udp`, and the value 9000 under a
  key containing `port`. `9000` also had 0 standalone occurrences. It appears 37 times as
  part of longer tokens.
- **4c.** `networkchaos`, `chaos mesh`, `chaos daemon`, `chaos-testing`, `netem`, `qdisc`,
  `iptables`, `ipset`, and the whole words `tc` and `tbf`.
- **4d.** There is one alert labelled `source: manual` across all 13 bundles. Its description
  occurs once in the whole set. Its name occurs twice, in the same alert (`name` and
  `labels.alertname`), as the bundle format requires. The text was taken from the bundle
  itself, not compared with a separate original.
- **4e.** Whole tokens only; 0 both with and without case sensitivity.
- **4f.** Each bundle holds its own run ID once, in the top-level `run_id`, which matches the
  file name. No bundle holds its run ID anywhere else, or another run's ID.

### Positive control

A made-up bundle with planted terms, kept outside `eval/bundles/`, was flagged by
`leak_grep_bundles.sh`, by `leakscan` and by the check 4a, 4b, 4c, 4e and 4f patterns.
gitleaks was not tested this way.

## False positives removed

| Word | Seen in the bundles | Why it is not a leak | How it is excluded |
|---|---|---|---|
| `fault` | `DEFAULT` 39, `default` 9 | Part of the ordinary word "default" | No letter may come before `fault` |
| `c1-`, `c2-` | 1000 unrestricted matches, 0 restricted | The tail of a longer letter or digit group, as in UUIDs | No letter or digit may come before |
| `control` | `deployment-controller` 18, `replicaset-controller` 18, `roottrace-control-plane` 9 | Standard Kubernetes component and node names | Not on the word list |

All three exclusions were already in `leak_grep_bundles.sh` or its word list. No word was
removed or changed during this audit.

## Limits

- The history scan covers local `main` and the remote-tracking branches as last fetched. No
  fetch was run.
- `.gitleaks.toml` skips the files holding the planted fake secrets, `__pycache__/` and
  `.pyc` files.
- No bundle contains a planted fake startup secret (`leakscan` counts 0 such log lines in all
  13). These bundles therefore cannot show that redaction works; the secrets test needs input
  that does contain them.
- These are word and pattern checks. They do not rule out a hint carried by timing, metric
  values or wording that is not on a list.
