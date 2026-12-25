# B1: the raw-log baseline

B1 is the primary baseline: one Gemini request on the raw log lines and the alert list. It asks
what a capable model makes of the logs without RootTrace's collection, scoring, evidence
pack or verifier.

- Prompt, published: [`eval/systems/b1_rawlog_v2.md`](../../eval/systems/b1_rawlog_v2.md).
  Its rules mirror the generic rules of RootTrace's own instruction, restated for log lines.
  Since Dec 25 it also says what each category means and when to give a second hypothesis
  (rule 14, RootTrace's rule 19). Eval v1 used
  [`b1_rawlog_v1.md`](../../eval/systems/b1_rawlog_v1.md), without either.
- That text is RootTrace's own, word for word, with three differences.
  `eval/tests/test_b1.py` lists them and fails on any other:
  1. the rule's number, 14 instead of 19;
  2. "own log lines" instead of "own items" in that rule, because B1 reads log lines;
  3. `deployment_regression` leaves out "It needs a change item for that service.", because
     B1 gets no change history and would be steered away from a right answer.
- No other category line asks for an item B1 is not given. Three describe something its log
  lines may not show: an OOMKilled container (`memory_exhaustion`, as an example), a service's
  own work staying fast (`network_latency`) and failed probes (`pod_failure`). They are part
  of what the category means, so B1 keeps them.
- Code: [`eval/systems/b1_rawlog.py`](../../eval/systems/b1_rawlog.py).
- Same as RootTrace (RT): model, output schema (`InvestigationResult`), thinking level `low`,
  4096 output tokens, 3 attempts per run.
- **Attempts allowed:** RT and B1 both get 3 per run, from the same client: backoff of 2 s and
  4 s plus jitter, at most one repair of invalid output, and a circuit breaker per job. B1 jobs
  start at least 65 s apart; retries within a job are not spaced further.
- `--resume` runs a B1 or RT job again after a transient API error (429, 500, 503, 504,
  timeout, connection error); invalid output and rejected requests stay as results for both
  systems.

## What it is given

1. The alert list, the same one RT gets: name, service, severity, first-fired time.
2. Every ERROR and CRITICAL line of every service in the bundle, in time order, newest last:

```
[B-<n>] <time> <service> <level> <message> error=… status=… upstream=… duration_ms=… version=… operation=… trace=<8 characters>
```

Fields come from the JSON log line; absent ones are left out, and each is cut at 300
characters. `version`, `operation` and the trace prefix are included so that B1 can tell
versions apart and follow a request across services.

Every line is redacted before it is parsed and again after. A planted secret or a run ID in
the final prompt blocks the send ("redaction check failed"), the same rule as for RT.

## Token cap

`B1_TOKEN_CAP = 210,000` estimated tokens (2.3 characters per token). It is a safety limit:
in a dry run over the 12 core bundles on Dec 7, the largest prompt was about 124,000 tokens
and **nothing was trimmed**. That is roughly 10 times RT's input (7,000 to 12,000 estimated).
The cap leaves headroom under Flash-Lite's 250,000 input tokens per minute.

Over the cap, each service gets an equal share (what one does not need is split among the
others) and loses its **oldest** lines first, because the lines nearest the alerts carry the
incident. The prompt then says how many older lines were left out, per service.

## How its answer is recorded

- Confidence is the model's own label as a number (low 0.2, medium 0.6, high 0.9), marked
  "model label, not computed".
- Hypotheses are `not_verified`. Citations are `unverified`, with an automatic flag saying
  whether the cited ID is a line in the prompt (`[B-3]` counts as `B-3`).

## Differences from RT that affect a comparison

- RT's confidence is computed from verification; B1's is the model's label. The two numbers
  are not the same measure.

## Limitation

B1 sees only the ERROR/CRITICAL log lines the bundle kept (at most 500 per service) plus the
alert list: no metrics, traces, Kubernetes events, topology or change history; truncation
drops older lines; cost grows with log volume; its line references are not verified. In this
set, 4 of 12 bundles give it 2 lines or fewer.
