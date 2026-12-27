"""Run the systems under test on frozen bundles. See eval/README.md.

    uv run --project backend python eval/run_eval.py \\
        --systems RT,B1 --runs core --k 1 --model light

Every system answers the same bundle with the same model and schema. Each job writes
one answer file, whatever happens. This program reads bundles, prompts and runs.yaml,
and nothing that says what happened in a run.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
ROOT = EVAL_DIR.parent
for path in (ROOT / "backend", EVAL_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import yaml
from alerts import DerivedAlerts, derive_alerts
from answer import (
    Answer,
    answer_path,
    current_answers,
    load_answer,
    save_answer,
)
from app.ai import faults
from app.ai.gemini_client import GeminiClient, RealTransport, Transport
from app.ai.llm_calls import SENT_STATUSES, InMemorySink, JsonlSink
from app.ai.llm_config import GeminiSettings
from app.ai.llm_db_sink import CombinedSink
from app.ai.llm_policy import CircuitBreaker, RateLimiter
from app.ai.rca_adapter import drop_tooling
from app.telemetry.bundle import BundleTelemetrySource
from app.telemetry.collect import RawTelemetry, collect_raw
from systems import Context, Job, calls_of, tokens_of
from systems.a0_rules import A0
from systems.b1_rawlog import B1, B1_TOKEN_CAP
from systems.b2_loudest import B2
from systems.rt import RT

SYSTEMS = {s.name: s for s in (RT(), B1(), A0(), B2())}
BUNDLE_DIR = ROOT / "eval" / "bundles"
ANSWERS_DIR = ROOT / "eval" / "answers"
RUNS_FILE = EVAL_DIR / "runs.yaml"

# Fixed for every evaluation, whatever .env says.
TIMEOUT_MS = 120_000
THINKING_LEVEL = "low"
MAX_OUTPUT_TOKENS = 4096

TOKENS_PER_MINUTE = 200_000  # estimated input; Flash-Lite allows about 250K
B1_GAP_S = 65.0  # between B1 jobs; retries within a job use the client's backoff only
# For --dry-run's time estimate only. A0 and B2 run here, in about a second.
ASSUMED_LATENCY_S = {"RT": 10.0, "B1": 30.0, "A0": 1.0, "B2": 1.0}

RERUN_HTTP = frozenset({429, 500, 503, 504})  # Gemini's trouble, not the model's answer
REFUSED_PROMPT = "redaction check failed"  # RT's and B1's wording

Log = Callable[[str], None]


class EvalError(RuntimeError):
    pass


# ------------------------------------------------------------------ inputs


def load_runs(path: Path = RUNS_FILE) -> dict[str, list[str]]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def select_runs(spec: str, runs: dict[str, list[str]]) -> list[str]:
    named = {"core": "core", "dev": "dev_tuning", "v2": "v2"}
    if spec in named:
        return list(runs[named[spec]])
    wanted = [r.strip() for r in spec.split(",") if r.strip()]
    listed = {r for group in runs.values() for r in group}
    if not wanted or (unknown := [r for r in wanted if r not in listed]):
        raise EvalError(
            f"unknown runs: {', '.join(unknown) if wanted else spec!r} "
            "(use core, dev, v2 or IDs listed in runs.yaml)"
        )
    return wanted


@dataclass(frozen=True)
class Loaded:
    source: BundleTelemetrySource
    raw: RawTelemetry
    derived: DerivedAlerts


def load_bundle(bundle_dir: Path, run_id: str) -> Loaded:
    source = BundleTelemetrySource.from_file(bundle_dir / f"{run_id}.json.gz")
    raw, _ = drop_tooling(collect_raw(source, source.window()))
    return Loaded(source, raw, derive_alerts(source, raw))


def harness_settings(base: GeminiSettings) -> GeminiSettings:
    return replace(
        base,
        timeout_ms=TIMEOUT_MS,
        thinking_level=THINKING_LEVEL,
        max_output_tokens=MAX_OUTPUT_TOKENS,
        fallback_enabled=False,
    )


def repetitions_of(systems: Sequence, k: int) -> dict[str, int]:
    """Answers per run. Rules give the same answer every time, so once is enough."""
    return {s.name: k if s.uses_gemini else 1 for s in systems}


def jobs_for(run_ids: Sequence[str], systems: Sequence, k: int) -> list[Job]:
    times = repetitions_of(systems, k)
    return [
        Job(run_id, system.name, repetition)
        for run_id in run_ids
        for system in systems
        for repetition in range(1, times[system.name] + 1)
    ]


# ------------------------------------------------------------------ pacing


class Pacer:
    """Keeps the estimated input tokens of any rolling minute within the limit, and
    B1 calls apart. A request larger than the limit goes into an empty minute."""

    def __init__(
        self,
        *,
        clock: Callable[[], float],
        sleep: Callable[[float], None],
        log: Log = print,
        limit: int = TOKENS_PER_MINUTE,
        window_s: float = 60.0,
        b1_gap_s: float = B1_GAP_S,
    ) -> None:
        self.clock, self.sleep, self.log = clock, sleep, log
        self.limit, self.window_s, self.b1_gap_s = limit, window_s, b1_gap_s
        self.sent: list[tuple[float, int]] = []
        self.last_b1: float | None = None

    def delay(self, tokens: int, system: str) -> float:
        now = self.clock()
        recent = [s for s in self.sent if now - s[0] < self.window_s - 1e-6]
        used, wait = sum(n for _, n in recent), 0.0
        for at, n in recent:  # oldest first
            if used + tokens <= self.limit:
                break
            used -= n
            wait = at + self.window_s - now
        if system == "B1" and self.last_b1 is not None:
            wait = max(wait, self.last_b1 + self.b1_gap_s - now)
        return max(0.0, wait)

    def note(self, tokens: int) -> None:
        self.sent.append((self.clock(), tokens))

    def wait(self, tokens: int, system: str) -> float:
        seconds = self.delay(tokens, system)
        if seconds > 0:
            self.log(f"  pacing: waiting {seconds:.0f} s")
            self.sleep(seconds)
        self.note(tokens)
        if system == "B1":
            self.last_b1 = self.clock()
        return seconds


# ------------------------------------------------------------------ resume


def runs_again(answer: Answer) -> bool:
    """Whether --resume asks this job again. One rule for every system.

    Yes after a quota stop, a crash, or when the last request ended in a transient API
    error (RERUN_HTTP, a timeout or a connection error). Anything else that came of
    asking is a result and stays: an answer, invalid output, a refused prompt or a
    rejected request.
    """
    if answer.status in ("answered", "not_run_quota"):
        return answer.status == "not_run_quota"
    last = answer.calls[-1] if answer.calls else None
    if last is not None and last.status != "ok":
        return last.status in ("timeout", "transport_error") or (
            last.status == "http_error" and last.http_code in RERUN_HTTP
        )
    return answer.status == "failed" and REFUSED_PROMPT not in answer.failures


# ------------------------------------------------------------------ manifest


def git_state(root: Path = ROOT) -> tuple[str, bool]:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()

    dirty = git("status", "--porcelain", "--", ".", ":(exclude)eval/answers")
    return git("rev-parse", "--short", "HEAD"), bool(dirty)


def eval_id(
    model: str,
    sha: str,
    no_gemini: bool,
    fault: str | None = None,
    today: datetime | None = None,
) -> str:
    date = (today or datetime.now(UTC)).strftime("%Y%m%d")
    suffix = "-nogemini" if no_gemini else f"-fault-{fault}" if fault else ""
    return f"{date}-{model}-{sha}{suffix}"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _write_manifest(out: Path, manifest: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )


def _resumed(old: dict, new: dict) -> dict:
    """The earlier manifest carried on; refused if the answers would not compare."""
    differs = [
        k
        for k in (
            "model",
            "role",
            "b1_token_cap",
            "timeout_ms",
            "thinking_level",
            "max_output_tokens",
            "no_gemini",
            "fault",
        )
        if old.get(k) != new[k]
    ]
    differs += [
        f"{name} prompt"
        for name, prompt in new["prompts"].items()
        if name in old["prompts"] and old["prompts"][name] != prompt
    ]
    old_rules = old.get("rules", {})
    differs += [
        f"{name} rules"
        for name, version in new["rules"].items()
        if old_rules.get(name, version) != version
    ]
    if differs:
        raise EvalError(f"cannot resume: {', '.join(differs)} differ")
    shas = old["git_shas"]
    if new["git_sha"] not in shas:
        shas = [*shas, new["git_sha"]]
    # An older manifest has one k for every system.
    times = {s: old["k"] for s in old["systems"]} | old.get("repetitions", {})
    for name, n in new["repetitions"].items():
        times[name] = max(n, times.get(name, 0))
    return {
        **old,
        "k": max(old["k"], new["k"]),
        "repetitions": times,
        "rules": {**old_rules, **new["rules"]},
        "prompts": {**old["prompts"], **new["prompts"]},
        "systems": sorted({*old["systems"], *new["systems"]}),
        "runs": list(dict.fromkeys([*old["runs"], *new["runs"]])),
        "git_shas": shas,
        "git_dirty": old["git_dirty"] or new["git_dirty"],
        "finished_at": None,
    }


# ------------------------------------------------------------------ run


class _NotSent:
    """--no-gemini: the transport that reaches nothing."""

    def send(self, request):
        raise RuntimeError("not sent")


def _blank(job: Job, model: str | None, status: str, failure: str, calls=()) -> Answer:
    """An answer for a job that produced none of its own."""
    return Answer(
        run_id=job.run_id,
        system=job.system,
        repetition=job.repetition,
        model=model,
        status=status,
        failures=[failure],
        calls=list(calls),
        tokens=tokens_of(list(calls), None),
    )


def _summary(answer: Answer) -> str:
    """Counts only: nothing of what a system said."""
    t = answer.tokens
    seconds = "-" if answer.latency_s is None else f"{answer.latency_s:.1f}s"
    return (
        f"{answer.run_id} {answer.system} r{answer.repetition}: {answer.status}"
        f"  in={t.input} out={t.output} calls={len(answer.calls)} {seconds}"
    )


def run_eval(
    *,
    systems: Sequence,
    run_ids: Sequence[str],
    settings: GeminiSettings,
    out: Path,
    k: int = 1,
    role: str = "light",
    resume: bool = False,
    no_gemini: bool = False,
    max_calls: int | None = None,
    fault: str | None = None,
    bundle_dir: Path = BUNDLE_DIR,
    transport: Transport | None = None,
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
    git: tuple[str, bool] | None = None,
    log: Log = print,
) -> dict:
    """Returns the manifest. `stopped` in it says why jobs were left not run."""
    if no_gemini and fault:
        raise EvalError("--fault and --no-gemini exclude each other")
    asks_gemini = any(s.uses_gemini for s in systems)
    if no_gemini or not asks_gemini:
        transport = _NotSent()
    elif fault:
        transport, max_calls = faults.FaultTransport(fault), None
    elif transport is None and os.environ.get("RT_ENV") == "test":
        raise EvalError("real Gemini calls are off when RT_ENV=test")
    offline = no_gemini or fault is not None  # nothing reaches Gemini
    settings = harness_settings(settings)
    model = settings.model_for(role)
    sha, dirty = git or git_state()
    manifest = {
        "eval_id": eval_id(model, sha, no_gemini, fault),
        "git_sha": sha,
        "git_shas": [sha],
        "git_dirty": dirty,
        "role": role,
        "model": model,
        "prompts": {
            s.name: {"version": s.prompt_version, "sha256": s.prompt_sha256()}
            for s in systems
            if s.uses_gemini
        },
        "rules": {s.name: s.rules_version for s in systems if not s.uses_gemini},
        "systems": sorted(s.name for s in systems),
        "runs": list(run_ids),
        "k": k,
        "repetitions": repetitions_of(systems, k),
        "b1_token_cap": B1_TOKEN_CAP,
        "timeout_ms": settings.timeout_ms,
        "thinking_level": settings.thinking_level,
        "max_output_tokens": settings.max_output_tokens,
        "no_gemini": no_gemini,
        "fault": fault,
        "started_at": _now(),
        "finished_at": None,
    }
    existing = out / "manifest.json"
    if existing.exists():
        if not resume:
            raise EvalError(f"{out} already holds an evaluation: use --resume")
        manifest = _resumed(json.loads(existing.read_text(encoding="utf-8")), manifest)
        if len(manifest["git_shas"]) > 1:
            log(f"note: the code changed since this evaluation began ({sha} now)")
    elif resume:
        raise EvalError(f"nothing to resume in {out}")

    by_name = {s.name: s for s in systems}
    todo = []
    for job in jobs_for(run_ids, systems, k):
        path = answer_path(out, job.run_id, job.system, job.repetition)
        if path.exists() and not runs_again(load_answer(path)):
            continue
        todo.append(job)
    if transport is None:
        transport = RealTransport(settings)  # fails here, before any job, without a key
    _write_manifest(out, manifest)

    limiter = RateLimiter()
    pacer = Pacer(clock=clock, sleep=sleep, log=log)
    loaded: dict[str, Loaded] = {}
    sent, stopped = 0, None
    for job in todo:
        system = by_name[job.system]
        used = model if system.uses_gemini else None
        # A job starts only if its whole attempt budget still fits.
        capped = (
            system.uses_gemini
            and stopped is None
            and max_calls is not None
            and not offline
        )
        if capped and max_calls - sent < system.max_attempts:
            stopped = (
                f"--max-calls reached ({job.system} needs {system.max_attempts}, "
                f"{max_calls - sent} left)"
            )
        if stopped is not None and system.uses_gemini:  # rules need no quota
            answer = _blank(job, used, "not_run_quota", f"not run (quota): {stopped}")
            save_answer(out, answer)
            log(_summary(answer))
            continue
        records = InMemorySink()
        # A call that is not sent must not count against the daily cap.
        sink = (
            records
            if offline
            else CombinedSink(JsonlSink(settings.call_log_path), records)
        )
        quota = False
        try:
            context = Context(
                settings=settings,
                role=role,
                client=GeminiClient(
                    settings,
                    transport=transport,
                    sink=sink,
                    breaker=CircuitBreaker(),  # one run never degrades the next
                    rate_limiter=RateLimiter() if offline else limiter,
                    clock=clock,
                    # A forced failure keeps the real backoff: it is under test.
                    sleep=(lambda _s: None) if no_gemini else sleep,
                ),
                records=records,
                attempts=system.max_attempts,
                before_send=(
                    (lambda tokens: 0.0)
                    if offline
                    else lambda tokens, name=system.name: pacer.wait(tokens, name)
                ),
                send=not no_gemini,
            )
            if job.run_id not in loaded:
                loaded = {job.run_id: load_bundle(bundle_dir, job.run_id)}
            bundle = loaded[job.run_id]
            outcome = system.answer(
                job, bundle.source, bundle.raw, bundle.derived, context
            )
            answer, quota = outcome.answer, outcome.quota
        except Exception as exc:  # noqa: BLE001 -- one broken run, not the evaluation
            first = (str(exc).splitlines() or [""])[0][:200]
            calls = [] if no_gemini else calls_of(records.calls)
            answer = _blank(
                job, used, "failed", f"{type(exc).__name__}: {first}", calls
            )
            log(f"  {job.run_id} {job.system}: crashed with {type(exc).__name__}")

        if not offline:
            attempts_sent = sum(c.status in SENT_STATUSES for c in records.calls)
            sent += attempts_sent
            if attempts_sent > 1:  # retries used input tokens too
                pacer.note((attempts_sent - 1) * (answer.tokens.pack_est or 0))
        save_answer(out, answer)
        log(_summary(answer))
        if quota:
            stopped = answer.failures[0] if answer.failures else "quota"

    manifest["finished_at"] = _now()
    manifest["stopped"] = stopped
    manifest["counts_by_status"] = dict(
        sorted(Counter(a.status for a in current_answers(out)).items())
    )
    _write_manifest(out, manifest)
    return manifest


# ------------------------------------------------------------------ dry run


def dry_run(
    *,
    systems: Sequence,
    run_ids: Sequence[str],
    k: int = 1,
    bundle_dir: Path = BUNDLE_DIR,
    log: Log = print,
) -> dict:
    """The plan: sizes and times only. No model, no key, no file written, and nothing
    about what is in a run."""
    now = [0.0]
    pacer = Pacer(
        clock=lambda: now[0],
        sleep=lambda s: now.__setitem__(0, now[0] + s),
        log=lambda _m: None,
    )
    log(
        f"{'run':16} {'alerts':>6} {'derived from':14} {'RT tokens':>9} "
        f"{'B1 lines':>8} {'B1 tokens':>9} {'trimmed':7} {'wall s':>6}"
    )
    times = repetitions_of(systems, k)
    calls = dict.fromkeys(times, 0)
    worst = 0
    rows = []
    logging.disable(logging.WARNING)  # a warning could name what is in a run
    try:
        for run_id in run_ids:
            started = now[0]
            row = {"run_id": run_id, "errors": []}
            try:
                bundle = load_bundle(bundle_dir, run_id)
                row["alerts"] = len(bundle.derived.alerts)
                row["derivation"] = bundle.derived.derivation
            except Exception as exc:  # noqa: BLE001
                row["errors"].append(f"bundle: {type(exc).__name__}")
                rows.append(row)
                log(f"{run_id:16} ERROR {type(exc).__name__}")
                continue
            for system in systems:
                try:
                    estimate = system.estimate(
                        bundle.source, bundle.raw, bundle.derived
                    )
                except Exception as exc:  # noqa: BLE001
                    row["errors"].append(f"{system.name}: {type(exc).__name__}")
                    continue
                row[system.name] = estimate
                for _ in range(times[system.name]):
                    if system.uses_gemini:
                        pacer.wait(estimate.tokens, system.name)
                        calls[system.name] += 1
                        worst += system.max_attempts
                    now[0] += ASSUMED_LATENCY_S.get(system.name, 10.0)
            row["wall_s"] = now[0] - started
            rows.append(row)
            rt, b1 = row.get("RT"), row.get("B1")
            log(
                f"{run_id:16} {row['alerts']:>6} {row['derivation']:14} "
                f"{rt.tokens if rt else '-':>9} {b1.lines if b1 else '-':>8} "
                f"{b1.tokens if b1 else '-':>9} "
                f"{('yes' if b1.trimmed else 'no') if b1 else '-':7} "
                f"{row['wall_s']:>6.0f}"
            )
            for error in row["errors"]:
                log(f"{'':16} ERROR {error}")
    finally:
        logging.disable(logging.NOTSET)
    log(
        "answers per run: "
        + ", ".join(f"{name} {n}" for name, n in times.items())
        + ". Gemini calls: "
        + ", ".join(f"{name} {n}" for name, n in calls.items())
    )
    total = sum(calls.values())
    log(
        f"totals: {total} calls ({worst} if every attempt is used), "
        f"about {now[0] / 60:.0f} min assuming "
        + ", ".join(f"{n} {ASSUMED_LATENCY_S.get(n, 10.0):.0f} s" for n in times)
        + " per answer"
    )
    return {"rows": rows, "calls": total, "worst_calls": worst, "seconds": now[0]}


# ------------------------------------------------------------------ CLI


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Evaluate systems on frozen bundles.")
    p.add_argument("--systems", default="RT,B1", help="comma list: RT, B1, A0, B2")
    p.add_argument("--runs", required=True, help="core, dev, v2, or run IDs")
    p.add_argument("--k", type=int, default=1, help="repetitions per Gemini system")
    p.add_argument("--model", choices=("light", "investigate"), default="light")
    p.add_argument("--max-calls", type=int, help="HTTP requests this invocation")
    p.add_argument("--out", type=Path, help="default eval/answers/<eval_id>/")
    p.add_argument("--resume", action="store_true", help="needs --out")
    p.add_argument("--no-gemini", action="store_true", help="build, send nothing")
    p.add_argument(
        "--fault",
        choices=faults.MODES,
        help=f"force every Gemini call to fail (also {faults.ENV_VAR}); sends nothing",
    )
    p.add_argument("--dry-run", action="store_true", help="print the plan only")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        names = [n.strip() for n in args.systems.split(",") if n.strip()]
        if not names or any(n not in SYSTEMS for n in names):
            raise EvalError(f"--systems takes {', '.join(SYSTEMS)}")
        if args.k < 1:
            raise EvalError("--k must be at least 1")
        systems = [SYSTEMS[n] for n in names]
        run_ids = select_runs(args.runs, load_runs())
        if args.dry_run:
            dry_run(systems=systems, run_ids=run_ids, k=args.k)
            return 0
        if args.resume and args.out is None:
            raise EvalError("--resume needs --out")
        fault = args.fault or faults.requested_fault(replay=True)  # bundles only
        if fault:
            print(f"FAULT MODE {fault}: every Gemini call fails on purpose")
        settings = GeminiSettings.from_env()
        out = args.out
        if out is None:
            out = ANSWERS_DIR / eval_id(
                settings.model_for(args.model), git_state()[0], args.no_gemini, fault
            )
        manifest = run_eval(
            systems=systems,
            run_ids=run_ids,
            settings=settings,
            out=out.resolve(),
            k=args.k,
            role=args.model,
            resume=args.resume,
            no_gemini=args.no_gemini,
            max_calls=args.max_calls,
            fault=fault,
        )
    except (EvalError, OSError, ValueError, RuntimeError) as exc:
        print(f"run_eval: {exc}", file=sys.stderr)
        return 1
    print(f"answers in {out}")
    print(f"counts: {manifest['counts_by_status']}")
    if manifest["stopped"]:
        print(f"stopped: {manifest['stopped']}. Resume with --resume --out {out}")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
