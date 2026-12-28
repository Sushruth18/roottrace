# Challenge the diagnosis: the expected signs

A person picks another suspect (a service and a cause). For the AI's answer and for
their suspect we list the signs that cause should leave, and check each sign against the
stored evidence of that one investigation. Fixed rules, no AI, nothing is fetched again.

It shows which suspect the stored evidence fits better. It does not show that either one
is the cause: two causes can leave the same signs, and evidence can be missing.

Code: `backend/app/challenge/` (`evidence.py` reads the items, `rules.py` holds the signs,
`service.py` counts and compares). Category meanings: `backend/app/ai/prompts/investigate_v3.md`.

## The four states

| State | Meaning | Evidence IDs |
|---|---|---|
| found | A stored item shows the sign. | always |
| speaks_against | A stored item shows the opposite. | always |
| not_seen | We had that telemetry, but no stored item shows the sign. | sometimes: the items we looked at |
| no_data | We do not have that telemetry, never collect it, or have too few samples. | never |

- Missing data is never "speaks against", and never "found".
- "Not seen" means *not in the stored evidence*. An investigation keeps only the strongest
  items (3 metrics and 5 log messages per service, 5 failed and 3 slow requests), so it
  does not mean "did not happen".
- **Coverage.** An investigation records which telemetry it had per service. "Missing"
  gives no_data. Investigations from before that record existed have none: there, a kind of
  item that is absent for the service gives no_data.
- **Metrics** are either stored or not, so an absent metric is always no_data.
- **CPU and memory use** are never collected. Those signs are always no_data today.
- **Changes.** The change watcher writes changes only while it runs, and nothing records
  whether it ran. So "no change of this service" is not_seen only if the investigation holds
  a change of some service (the watcher was running); with no change at all it is no_data.
- **Pod status** (why a container last stopped) and **time lost between caller and service**
  were added together, later than the rest. If an investigation has neither, a missing
  "ran out of memory" record is no_data.
- An item with missing or unreadable fields counts as absent.
- **Logs.** Only ERROR and CRITICAL lines are collected. A log sign needs at least 4 such
  lines during the incident; fewer are what any restart leaves.
- **A series that ends early is missing data.** When a service vanishes, so do its metrics. A
  metric that stops before the end of the incident never speaks against a cause and never shows
  that all is normal: no_data.
- **One abnormal minute is not "normal".** A metric change needs two abnormal minutes in a row. One
  that was abnormal for less is not_seen: a stray spike, or trouble that had only just begun.
  With less than a minute between the first sign of trouble and the last stored value, a metric
  says nothing at all: no_data.
- **"Did not rise" needs a metric that never moved.** We store only the direction in which it
  moved first. One that fell first may have risen later, so it is not_seen.
- **No time of trouble, no trigger.** If no metric got worse and no new error message is
  stored, no change can have come "shortly before the trouble".
- **When the trouble began** is the onset of the service's own error share or response time, else of
  its new error messages, else the first onset in the shop.
- **Container records** that ended more than 15 minutes before the trouble do not count. If the
  time of the trouble is not known, a record of any age counts.
- **Few samples cannot rule out.** The 3 slow requests kept are not a representative sample,
  so they never speak against a cause. Failed requests do only if all 5 pass this way.

Thresholds are reused from the existing scoring and verifier, not chosen here: a metric
"rose" if it has an onset and z > 3; a duration "rose" if its median grew by at least
5 ms and 20 %; a version comparison needs 5 requests per side; a change can be the trigger
if it came 0 to 15 minutes before the trouble (1 minute of slack, metrics have 1-minute steps).

## Signs shared by several causes

- **Trouble starts here.** *Found*: at least half of the failed requests that pass through
  the service fail in it, or its own work became slower. A request that ends at the service's
  unanswered call to another service does not count: that is what a caller of a sick service looks
  like. One that ends at its database step counts only if every other service that uses the
  database is known to be calm. Nor does one count when the service's own error logs say
  that it waits for another service and that one became slower (per call, if that is stored), and
  this is what most of its error lines are about. *Against*: at least 5
  failed requests pass through it, all of them fail deeper in another service, and its own work
  is not slower. Why: the deepest error separates origin from symptom.
- **Callers lose contact.** *Found*: error logs of a direct caller say that the service cannot
  be reached. A message that passes on another one ("a failed: b: refused calling c") is about
  the service it names last.

## Signs per cause

Four for every cause, so that counts can be compared.

### deployment_regression: a new version of the service brought the problem
| Sign | Why | Found | Speaks against |
|---|---|---|---|
| A new version went out before the trouble | Without a new version it cannot be one | rollout to another image, 0 to 15 min before the service's trouble | the only such rollout came after all of the service's trouble began |
| Errors concentrate on the new version | The old version still works | new version has at least twice the error share of the old, and not all stored failed requests fail at something it calls (the old version may have served only before the trouble) | enough requests on both, and no such difference. Not when the service became slower without failing: the comparison knows errors only |
| The trouble starts in this service | see above | see above | see above |
| The service got worse after the release | A release of a service that stays healthy is harmless | its error share or response time first rose 0 to 15 min after the rollout | both stayed normal |

### config_error: a wrong, missing or changed setting
| Sign | Why | Found | Speaks against |
|---|---|---|---|
| A setting changed before the trouble | A changed setting is the usual trigger | settings change 0 to 15 min before the service's trouble | the only one came after all of the service's trouble began |
| Its error logs mention a setting or a time limit | Code complains about the value it was given | such a log message in the window; not a timeout for a service that became slower or cannot be reached | - |
| The trouble starts in this service | see above | see above | see above |
| The service got worse after the change | A setting that harms nothing is not the cause | as above, after the settings change | both stayed normal |

A **settings change** is a ConfigMap change, or a Deployment rollout that kept its image and added,
removed or changed an env variable. A rollout with a new image is a new version, even if env changed
too. An env rollout starts pods, so for failed probes it counts as a start; a ConfigMap edit does not.

A setting can also be wrong from the start: then sign 1 is not seen, and the logs carry the case.

### memory_exhaustion: the service ran out of memory
| Sign | Why | Found | Speaks against |
|---|---|---|---|
| A container was stopped for using too much memory | Kubernetes records it as OOMKilled | an OOMKilled record | a container stopped with another recorded error (not a clean exit), and none was OOMKilled |
| Its container restarted | A killed container is started again | restart or back-off record | - |
| Its memory use grew before that | It has to fill up first | memory metric rose | memory metric flat (never collected today) |
| Callers lose contact | It is gone while it restarts | see above | - |

### cpu_saturation: it needs more CPU time than it gets
| Sign | Why | Found | Speaks against |
|---|---|---|---|
| Its CPU use rose | The definition | CPU metric rose | CPU metric flat (never collected today) |
| Its own work became slower | Waiting for CPU stretches its own work | own work per call rose | own work stayed the same |
| Its response time rose | Slower work, slower answers | p95 rose | p95 did not rise |
| It takes the largest part of slow requests | The time is spent in it, not in what it calls | largest own time in at least half of the slow requests through it | - |

### network_latency: time is lost on the connection into the service
| Sign | Why | Found | Speaks against |
|---|---|---|---|
| Calls to it lose more time on the way | The definition | time lost per call rose | time lost stayed the same |
| Its own work stays fast while calls get slower | Otherwise the service is slow, not the connection | time lost rose and own work did not | own work rose |
| Its callers got slower | They wait for the connection | p95 of a direct caller rose | p95 of all direct callers stayed normal |
| Single requests lose more time on the way in than in any service | The same loss, seen in one request | in at least half of the slow or failed requests that reach it, at least 5 ms are lost on the way, and more than in any service | - |

Fast own work alone is not a sign: every healthy service has it.

### dependency_unavailable: a needed service cannot be reached at all
| Sign | Why | Found | Speaks against |
|---|---|---|---|
| Callers lose contact | They are the ones who notice | see above | - |
| Requests stop arriving | Nobody gets through | its request rate fell to a tenth or less for 2 minutes | it kept at least half of its usual traffic |
| Failed requests end at a caller, without reaching it | The call never arrives | at least half of the failed requests through its direct callers end there, at an outgoing call | at least 5 such failed requests, and at least half did reach it |
| Something explains why it is gone | A service does not vanish without a trace | scaled to zero 0 to 15 min before the trouble and not up again, not scheduled, evicted, image missing, failing probes | out of memory or crash loop: a more specific cause fits |

### database_connectivity: connections cannot be opened or kept
For a database the logs, metrics and requests are those of its direct callers; for another
service its own. A service without a database gets no_data for all signs. An error that a service
passes on from another one is not its own.
| Sign | Why | Found | Speaks against |
|---|---|---|---|
| Error logs say the database cannot be reached | The client side notices | such a log message | - |
| Failed requests end at a database step | The connection is what fails | deepest error is a database operation in at least half | at least 5 failed requests, and all fail in another service |
| Requests that need the database fail | No connection, no answer | error share rose | error share stayed normal |
| Something explains the lost connections | The database is down or the pool is too small | database container failing or scaled to zero, or a pool or database setting changed | - |

### database_slow_query: the database answers, but a query takes much longer
| Sign | Why | Found | Speaks against |
|---|---|---|---|
| Error logs mention a slow query or statement time limit | Databases and clients report it | such a log message | - |
| Slow requests spend most time in a database step | The query is where the time goes | in at least half of the slow requests | - |
| Responses that need the database got slower | They wait for the query | p95 rose | p95 did not rise |
| The database still answers while responses are slow | Otherwise it is a connection problem | p95 rose and a stored request has a database step without error | logs say that the database cannot be reached |

### pod_failure: the container crashes, restarts or fails its probes
| Sign | Why | Found | Speaks against |
|---|---|---|---|
| Its container restarted | The definition | restart or back-off record | - |
| Neither memory nor a new version explains the stop | Otherwise the more specific cause fits | recorded stop with another reason | OOMKilled, or a new version 0 to 15 min before the trouble |
| Its health probes failed | Kubernetes checks it from outside | probe failure whose latest record is not within 2 min of a rollout, restart or scaling | - |
| Callers lose contact | It is gone while it restarts | see above | - |

### no_clear_fault: nothing moved clearly away from normal
About the whole shop: the chosen service makes no difference.
| Sign | Why | Found | Speaks against |
|---|---|---|---|
| Error shares stay normal everywhere | The definition | stored for every service with request metrics, none rose | one rose |
| Response times stay normal everywhere | The definition | as above | one rose |
| Traffic stays normal everywhere | An outage also shows as missing traffic | as above, none moved | one fell |
| No new error messages and no failing containers | Faults usually leave one | error messages are stored and none is new | a new message with at least 4 lines, a container failure or a failed probe. no_data if error logs were cut at the limit |

### unknown
Expects nothing, so there is nothing to compare.

## The comparison

`score = signs found - signs that speak against`. The higher score fits better; the same
score is "equally well". Every sign counts the same. There are no weights, because the few
recordings we have could not justify any, and no percentage.

- not_seen and no_data both add nothing. The text gives the counts, and says how many signs
  could not be checked whenever those could change the outcome. If the suspect that is behind
  could catch up with them, the text starts with "On the signs we could check".
- If not one sign of a suspect could be checked, we say that we cannot compare: missing
  data must not make a suspect look worse. The same goes for `unknown` and for an
  investigation without an AI answer.

## Second opinion

`GET /api/investigations/{id}/second-opinion` runs the comparison above against **every** other
suspect: each service with each cause except `unknown`, and `no_clear_fault` once. It is computed
when asked, from the stored evidence, and never stored. No AI. It is advice only: it changes no
confidence and no action, and a disagreement blocks nothing. Code: `app/challenge/second_opinion.py`.

| status | When |
|---|---|
| `disagrees` | at least one rival fits the stored evidence better than the AI's answer |
| `agrees` | rivals could be compared and none fits better; some may fit equally well |
| `cannot_compare` | the AI's answer is `unknown`, or no rival could be compared |
| `no_ai_answer` | a degraded investigation, or a failed one that stored no answer: a suspect is named only if exactly one is on top with a score of at least 3 |

`rivals` holds the best comparable rival, or all that tie for best; `compared` and `equal` count the
rivals. 404 for an unknown investigation, 409 while it runs. Replay numbers:
[second-opinion.md](second-opinion.md).

## Practice numbers, not results

`scripts/challenge_practice.py` takes the 12 practice recordings (set `core`), builds the
evidence that an investigation would store, and compares the published right answer
([eval v1 summary](eval/eval-v1-summary.md) and its report) with every other service and
cause: 63 causes, "no clear fault" counted once because it ignores the service, `unknown`
left out. Better, equal or worse is the outcome the screen would show.

**These are practice numbers, not results.** The rules were adjusted on the same recordings,
and the thresholds they reuse were set while working with this shop. Read the limits below
before quoting them.

- The recording without a fault (r-20261207-001) has the right answer "no clear fault",
  compared with all 63 causes.
- The recording with a harmless release (r-20261207-002) has the right answer payment /
  network_latency; the release of the other service is one of the suspects.

### First run, rules exactly as first written (2026-12-25)

| Recording | Right answer | Score | better | equal | worse | cannot compare |
|---|---|---|---|---|---|---|
| r-20261205-001 | payment / deployment_regression | 4 | 61 | 0 | 0 | 2 |
| r-20261205-002 | inventory / pod_failure | 4 | 59 | 0 | 0 | 4 |
| r-20261205-003 | payment / network_latency | 4 | 59 | 0 | 0 | 4 |
| r-20261206-002 | order / config_error | 4 | 61 | 0 | 0 | 2 |
| r-20261206-003 | payment / deployment_regression | 4 | 61 | 0 | 0 | 2 |
| r-20261206-004 | inventory / pod_failure | 3 | 59 | 0 | 0 | 4 |
| r-20261206-005 | payment / network_latency | 4 | 59 | 0 | 0 | 4 |
| r-20261206-007 | order / config_error | 4 | 61 | 0 | 0 | 2 |
| r-20261206-008 | order / memory_exhaustion | 3 | 59 | 0 | 0 | 4 |
| r-20261206-009 | order / memory_exhaustion | 3 | 59 | 0 | 0 | 4 |
| r-20261207-001 | - / no_clear_fault | 3 | 59 | 0 | 0 | 4 |
| r-20261207-002 | payment / network_latency | 2 | 60 | 1 | 0 | 2 |
| Total | | | 717 | 1 | 0 | 38 |

Worse: none. Equal: r-20261207-002, payment / network_latency (2) against
catalog / network_latency (2).

### Changes after the first run

After the first run we read the signs behind the numbers and corrected the rules (6 and 7 in a second review, 8 to 17 after a reviewer who had not
written them tried to break them). Each has
a reason that holds without any recording, and a test. Totals are better / equal / worse /
cannot compare.

| # | Change | Reason | Before | After |
|---|---|---|---|---|
| 1 | A log sign needs at least 4 lines | One "connection refused" is what any restart leaves | 717 / 1 / 0 / 38 | 717 / 1 / 0 / 38 |
| 2 | A log message is about the service it names last | A caller passes on the error of a service further down; the one in the middle was reached | 717 / 1 / 0 / 38 | 717 / 1 / 0 / 38 |
| 3 | A failed probe is dated by its latest record, not its first | Kubernetes adds up failures over a pod's life, and a rollout stops old pods | 717 / 1 / 0 / 38 | 717 / 1 / 0 / 38 |
| 4 | Slow requests never speak against a cause (three signs) | At most 3 are kept, the earliest ones: they can show a pattern, not rule it out | 717 / 1 / 0 / 38 | 718 / 0 / 0 / 38 |
| 5 | Failed requests speak against only if there are at least 5 | The scoring already calls fewer a low sample | 718 / 0 / 0 / 38 | 718 / 0 / 0 / 38 |
| 6 | Equal error shares do not speak against a release when the service became slower without failing | The version comparison records errors, not speed | 718 / 0 / 0 / 38 | 718 / 0 / 0 / 38 |
| 7 | A container record that ended more than 15 minutes before the trouble does not count, nor does a lifetime restart count without a time | It belongs to something else | 718 / 0 / 0 / 38 | 718 / 0 / 0 / 38 |
| 8 | A request that ends at the service's own unanswered call or database step does not start there | That is what the caller of a sick service looks like | 718 / 0 / 0 / 38 | with 8 to 17 |
| 9 | More errors on the new version do not count when the failed requests fail at something it calls | The old version may have served only before the trouble | | |
| 10 | Without a time of trouble no change fits before it | Missing data was counted as found | | |
| 11 | A series that ends early is missing data; a metric that fell first is not "did not rise" | A vanished service looked as if it kept working | | |
| 12 | "Got worse after the release" looks at the first onset only; stray log lines do not date the trouble when a metric does | A rollback during the trouble looked like its cause | | |
| 13 | Services without a database have no database signs; passed-on database errors do not count | The question makes no sense for them | | |
| 14 | Scaling to zero needs the right time and must still hold | It counted after the trouble too | | |
| 15 | "Nothing new" needs complete logs and no failed probe | It contradicted another sign on the same evidence | | |
| 16 | A clean exit is not an error | Exit codes 0 and 143 | | |
| 17 | A caller that waits for a service which became slower does not start the trouble | A timeout is a symptom unless the time limit itself is wrong | | 646 / 0 / 0 / 110 |

Changes 8 to 17 were measured together. They moved 72 pairs from "better" to "cannot compare": the
two database causes on the three services without a database, in each of the 12 recordings.

**What the totals did not show.** Before changes 8 and 9 the total was 718 / 0 / 0, and still
"the trouble starts in the caller" was wrongly found in two recordings (r-20261205-002 and
r-20261206-004). With a made-up harmless release of that caller added, the wrong suspect drew level in the
first and won in the second. Now the right answer leads there by 4 to 2 and 3 to 2. A clean total
on these recordings is no sign that the rules are right.

Change 4 is the only one that turned a tie into a win. We noticed it in
that recording, so do not count it as a success: without it the total before change 8 would have been 717 / 1 / 0.

### Second attack and real data (rows 18 to 28)

A second reviewer attacked the rules above, and we tried them on stored incidents. The totals stayed
646 / 0 / 0 / 110: the same before and after these changes.

| # | Change | Reason |
|---|---|---|
| 18 | One abnormal minute is not "stayed normal" | Found on a stored incident: the error share jumped in the last stored minute, and the right answer got a "speaks against" |
| 19 | A flat metric needs two stored minutes since the trouble began to speak against | A rise could not have been seen sooner |
| 20 | A failing database step is the service's own if the other users of the database are calm | A sick database hurts all of them. Row 8 was too strict |
| 21 | A change speaks against only if it came after all of the service's trouble; the new version is the one of the latest rollout before that | A blip before a release made the release speak against itself |
| 22 | A timeout for a service that is slower or gone says nothing about a setting | It is a symptom of the other service |
| 23 | Row 17 needs a real slowdown per call, and most of the error lines | Four stray lines cancelled a true sign |
| 24 | Only a bare HTTP step is an outgoing call | An inner step is the service's own work |
| 25 | A service's name counts as "passed on" only where it is named as the speaker or as called | Some names are plain words ("could not save order") |
| 26 | Row 9 needs at least 5 failed requests | One sample cancelled a clear version comparison |
| 27 | Stopped traffic needs two minutes in a row; the end of the incident is the end of the investigation's window | Two minutes far apart are no outage; all series can stop together |
| 28 | The text says first when missing signs could turn the outcome | "Fits better" was too strong |

The reviewer also added one made-up item at a time to the 12 recordings (releases, settings, scaling,
probe failures, stray logs; every service, 4 times): 190,512 comparisons. A wrong suspect never won. It drew
level in r-20261206-004 and r-20261205-002 (mostly a harmless release of the failing service itself), in
r-20261207-001 (a failed probe or a new log message), and where the added release itself fails.

### Now

| Recording | Right answer | Score | better | equal | worse | cannot compare |
|---|---|---|---|---|---|---|
| r-20261205-001 | payment / deployment_regression | 4 | 55 | 0 | 0 | 8 |
| r-20261205-002 | inventory / pod_failure | 4 | 53 | 0 | 0 | 10 |
| r-20261205-003 | payment / network_latency | 4 | 53 | 0 | 0 | 10 |
| r-20261206-002 | order / config_error | 4 | 55 | 0 | 0 | 8 |
| r-20261206-003 | payment / deployment_regression | 4 | 55 | 0 | 0 | 8 |
| r-20261206-004 | inventory / pod_failure | 3 | 53 | 0 | 0 | 10 |
| r-20261206-005 | payment / network_latency | 4 | 53 | 0 | 0 | 10 |
| r-20261206-007 | order / config_error | 4 | 55 | 0 | 0 | 8 |
| r-20261206-008 | order / memory_exhaustion | 3 | 53 | 0 | 0 | 10 |
| r-20261206-009 | order / memory_exhaustion | 3 | 53 | 0 | 0 | 10 |
| r-20261207-001 | - / no_clear_fault | 3 | 53 | 0 | 0 | 10 |
| r-20261207-002 | payment / network_latency | 3 | 55 | 0 | 0 | 8 |
| Total | | | 646 | 0 | 0 | 110 |

Worse: none. Equal: none. "Cannot compare" are suspects of which no sign could be checked, 110 in all: 72
database causes on services without a database, 26 times the database itself, which has no metrics,
logs or request records of its own, and 12 times network_latency into the gateway, which no
service in the shop calls.

In 9 of the 646 pairs the right answer leads by a single sign:

- r-20261206-004, right inventory/pod_failure (3) against payment/dependency_unavailable
- r-20261206-004, right inventory/pod_failure (3) against inventory/memory_exhaustion
- r-20261206-008, right order/memory_exhaustion (3) against gateway/cpu_saturation
- r-20261206-008, right order/memory_exhaustion (3) against order/pod_failure
- r-20261206-009, right order/memory_exhaustion (3) against gateway/cpu_saturation
- r-20261206-009, right order/memory_exhaustion (3) against order/pod_failure
- r-20261207-001, right -/no_clear_fault (3) against auth/network_latency
- r-20261207-002, right payment/network_latency (3) against catalog/network_latency
- r-20261207-002, right payment/network_latency (3) against postgres/database_slow_query

## Limits

- **Four causes never were the right answer** here. The signs of cpu_saturation,
  dependency_unavailable, database_connectivity and database_slow_query have only been
  tested as wrong suspects and on hand-made items.
- 12 recordings of 7 situations (5 of them seen twice), on one small shop. Most of the 63
  suspects are far from the truth and easy to beat; the close pairs above matter more.
- memory_exhaustion and cpu_saturation can reach 3 of 4 at most, because memory and CPU use
  are not collected.
- A service that calls a sick one shares its symptoms (errors, slow answers), so a wrong
  suspect often has 1 or 2 signs. Two found signs are not a strong case.
- "Failed requests end at a caller" cannot say which service was called: the record does not
  name it. When one service is gone, another one called by the same caller also gets this
  sign, and its traffic can stop too.
- "Time lost" reacts to 5 ms. On a very fast connection that is a small change.
- Without recorded changes, probe failures of a normal rollout look like real ones.
- The signs overlap: for network_latency, two of the four read the same "time lost" item, so one
  measurement can give two found signs.
- A problem of the database fits "the database" and "a service that uses it" equally well: the
  signs are the same.
- memory_exhaustion and cpu_saturation are capped at 3 signs, so a wrong suspect with 3 signs draws
  level.
- Only one recording has a harmless release, and not of a caller of the sick service.
- A small rise under the 5 ms floor counts as "not clearly slower", even if it is a doubling.
- **A caller that calls a wrong address looks like a missing service.** After a bad release or setting of
  the caller, the healthy service it can no longer find gets 3 signs and the right answer 2. Then "the records
  explain why it is gone" is not seen.
- **A new version that crashes at start looks like a pod failure**, which then wins: the signs of a release
  need metrics, and those vanish with the service. The other way round, a harmless release just before a
  real pod failure speaks against the pod failure.
- **A time limit set too short, while the called service is also a little slower**, loses two signs. We
  do not use the values of settings.
- A caller that only waits can show slower "own work" and get that sign.
- Signs without data cannot be found, so a cause whose signs were not stored can fall behind a wrong one,
  above all in older investigations. The text says so.
