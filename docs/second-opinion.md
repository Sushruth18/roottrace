# Second opinion: replay on the core and v2 recordings

Output of `scripts/second_opinion_replay.py`. No AI is called. The second opinion is
described in [challenge.md](challenge.md#second-opinion). Right answers: `eval/ground_truth`.
"Flagged" means that it says `disagrees`.

## Read this before quoting a number

- The second opinion, and the two rule fixes that came with it (env changes count as
  settings; a database connection needs a database), were written after seeing the
  recordings. These are not results on unseen data.
- v2 is the held-out part only for the original Challenge rules
  ([challenge-v2.md](challenge-v2.md)), not for these.
- 22 recordings of one small shop. Most wrong suspects are far from the truth.
- A flag says that another suspect fits the stored evidence better. It does not show
  that the other suspect is the cause.

## Stored answers that name a cause

Every current answer of the two evaluations, repetitions counted separately. Answers
with `unknown` or `no_clear_fault`, and runs without an answer, are not counted.

| System | Set | right | right and flagged | wrong | wrong and flagged |
|---|---|---|---|---|---|
| RT | core | 6 | 0 | 5 | 5 |
| RT | v2 | 19 | 0 | 1 | 1 |
| RT | both | 25 | 0 | 6 | 6 |
| B1 | core | 1 | 0 | 9 | 9 |
| B1 | v2 | 3 | 0 | 10 | 10 |
| B1 | both | 4 | 0 | 19 | 19 |

## Every wrong pair given to the verifier

Each recording with a cause, each wrong service and cause (`no_clear_fault` left out,
`unknown` included), with every item of the evidence pack cited as support and no
symptom services named. Accepted means `evidence_verified`.

| Set | wrong pairs | accepted by the verifier | of those, flagged |
|---|---|---|---|
| core | 759 | 26 | 26 |
| v2 | 690 | 26 | 26 |
| both | 1,449 | 52 | 52 |

## The right answers, the same way

| Set | right answers | accepted by the verifier | of those, flagged |
|---|---|---|---|
| core | 11 | 11 | 0 |
| v2 | 10 | 10 | 0 |
| both | 21 | 21 | 0 |
