"""The harness with a fake transport on copies of the dev bundle. Nothing is sent."""

import builtins
import json
import re
from pathlib import Path

import pytest
import run_eval as harness
from answer import Answer, current_answers, load_answer, save_answer
from app.ai import investigator
from helpers import (
    ANSWER,
    DEV_BUNDLE,
    DEV_RUN,
    ROOT,
    Clock,
    Transport,
    copies_of_the_dev_bundle,
    settings,
)
from systems.b1_rawlog import B1, Prompt
from systems.rt import RT

RUNS = ("r-20990101-001", "r-20990101-002", "r-20990101-003")
LITE = "gemini-3.5-flash-lite"


@pytest.fixture
def evaluate(tmp_path):
    bundles = copies_of_the_dev_bundle(tmp_path / "bundles", *RUNS)

    def go(transport, *, runs=RUNS, systems=None, out="out", **kwargs):
        systems = systems or (RT(), B1())
        clock = kwargs.pop("clock", Clock())
        logged = []
        manifest = harness.run_eval(
            systems=list(systems),
            run_ids=list(runs),
            settings=settings(tmp_path),
            out=tmp_path / out,
            bundle_dir=bundles,
            transport=transport,
            clock=clock,
            sleep=clock.sleep,
            git=("abc1234", False),
            log=logged.append,
            **kwargs,
        )
        answers = {(a.run_id, a.system): a for a in current_answers(tmp_path / out)}
        return manifest, answers, logged

    return go


def statuses(answers):
    return [answers[(run, s)].status for run in RUNS for s in ("RT", "B1")]


def test_every_job_gets_an_answer_and_a_manifest(evaluate):
    transport = Transport()
    manifest, answers, logged = evaluate(transport, runs=RUNS[:1])
    rt, b1 = answers[(RUNS[0], "RT")], answers[(RUNS[0], "B1")]
    assert [rt.status, b1.status] == ["answered", "answered"]
    assert [r.model for r in transport.requests] == [LITE, LITE]
    for request in transport.requests:
        assert (request.thinking_level, request.max_output_tokens) == ("low", 4096)
    assert rt.tokens.input == 5000 and rt.tokens.thinking == 100
    assert rt.tokens.pack_est > 1000 and len(rt.calls) == 1
    assert rt.calls[0].est_cost_usd is not None and not rt.calls[0].injected
    assert rt.alerts_used.model_dump() == {"count": 3, "derivation": "history"}
    assert rt.hypotheses[0].confidence.source == "computed"
    assert rt.hallucinated_dropped is not None and rt.rule_based_ranking == []
    assert b1.truncation.omitted == 0 and b1.truncation.lines_sent == 1500
    assert b1.hallucinated_dropped is None
    assert not any(c.exists for c in b1.citations)  # the fixture cites E- IDs
    # What a person needs to grade a citation is kept, and `exists` is looked up.
    for cited in (rt.citations, b1.citations):
        assert cited and all(c.claim for c in cited)
        assert all((c.item is not None) == c.exists for c in cited)
    assert any(c.exists for c in rt.citations)
    assert manifest["counts_by_status"] == {"answered": 2}
    assert manifest["stopped"] is None and manifest["finished_at"]
    assert manifest["model"] == LITE and manifest["timeout_ms"] == 120_000
    assert manifest["eval_id"].endswith(f"-{LITE}-abc1234")
    assert set(manifest["prompts"]) == {"RT", "B1"}
    assert manifest["b1_token_cap"] == 210_000
    # The console shows counts, nothing a system said.
    assert not any("payment" in line for line in logged)


def test_an_action_on_no_clear_fault_is_recorded_as_blocked(evaluate):
    said = json.loads(json.dumps(ANSWER))
    said["hypotheses"][0]["fault_category"] = "no_clear_fault"
    _, answers, _ = evaluate(Transport(said), runs=RUNS[:1], systems=[RT()])
    (action,) = answers[(RUNS[0], "RT")].proposed_actions
    assert (action.action_id, action.status) == ("rollback_deployment", "blocked")


def test_purposes_and_the_call_log(evaluate, tmp_path):
    evaluate(Transport(), runs=RUNS[:1])
    rows = [
        json.loads(x) for x in (tmp_path / "calls.jsonl").read_text().split("\n") if x
    ]
    assert [r["purpose"] for r in rows] == ["investigate", "baseline_b1"]


def test_a_429_stops_and_resume_finishes_the_rest(evaluate, tmp_path):
    # RT and B1 of the first run answer; B1 of the second gets a 429.
    manifest, answers, _ = evaluate(Transport(None, None, None, 429, 429, 429))
    assert statuses(answers) == [
        "answered",
        "answered",
        "answered",
        "not_run_quota",
        "not_run_quota",
        "not_run_quota",
    ]
    assert manifest["stopped"] == "gemini 429 after 3 attempts"
    assert len(answers[(RUNS[1], "B1")].calls) == 3
    assert answers[(RUNS[2], "RT")].calls == []

    again = Transport()
    manifest, answers, _ = evaluate(again, resume=True)
    assert len(again.requests) == 3  # only what had not run
    assert statuses(answers) == ["answered"] * 6
    assert manifest["counts_by_status"] == {"answered": 6}
    kept = tmp_path / "out" / "B1" / f"{RUNS[1]}.r1.prev-1.json"
    assert load_answer(kept).status == "not_run_quota"


def test_an_rt_429_after_its_retries_is_quota_not_degraded(evaluate):
    transport = Transport(429, 429, 429)
    _, answers, _ = evaluate(transport, runs=RUNS[:1])
    assert len(transport.requests) == 3
    assert [answers[(RUNS[0], s)].status for s in ("RT", "B1")] == [
        "not_run_quota",
        "not_run_quota",
    ]
    assert not answers[(RUNS[0], "RT")].degraded


def test_degraded_and_failed_answers_do_not_stop(evaluate):
    # RT: three 503s. B1: three 503s.
    _, answers, _ = evaluate(Transport(*[503] * 6), runs=RUNS[:2])
    rt, b1 = answers[(RUNS[0], "RT")], answers[(RUNS[0], "B1")]
    assert (rt.status, rt.degraded, rt.hypotheses) == ("degraded", True, [])
    assert rt.degraded_reason == "gemini 503 after 3 attempts"
    assert 0 < len(rt.rule_based_ranking) <= 5
    assert (b1.status, b1.degraded, b1.failures) == (
        "failed",
        False,
        ["gemini 503 after 3 attempts"],
    )
    assert answers[(RUNS[1], "RT")].status == "answered"  # a fresh breaker


# ------------------------------------------------------------------ what resume re-runs


@pytest.mark.parametrize(
    ("system", "script", "status", "reason"),
    [
        (RT(), (503, 503, 503), "degraded", "gemini 503 after 3 attempts"),
        (RT(), (500, 500, 500), "degraded", "gemini 500 after 3 attempts"),
        (RT(), (504, 504, 504), "degraded", "gemini 504 after 3 attempts"),
        (RT(), ("timeout",) * 3, "degraded", "gemini timeout after 3 attempts"),
        (RT(), ("reset",) * 3, "degraded", "gemini transport error after 3 attempts"),
        (RT(), ("bad", 503, 503), "degraded", "gemini 503 after 3 attempts"),
        (B1(), (503,) * 3, "failed", "gemini 503 after 3 attempts"),
        (B1(), (500,) * 3, "failed", "gemini 500 after 3 attempts"),
        (B1(), (504,) * 3, "failed", "gemini 504 after 3 attempts"),
        (B1(), ("timeout",) * 3, "failed", "gemini timeout after 3 attempts"),
        (B1(), ("reset",) * 3, "failed", "gemini transport error after 3 attempts"),
        (B1(), (429,) * 3, "not_run_quota", "gemini 429 after 3 attempts"),
    ],
)
def test_resume_reruns_a_transient_error(
    evaluate, tmp_path, system, script, status, reason
):
    run = {"runs": RUNS[:1], "systems": (system,)}
    _, answers, _ = evaluate(Transport(*script), **run)
    first = answers[(RUNS[0], system.name)]
    assert (first.status, first.failures) == (status, [reason])

    again = Transport()
    _, answers, _ = evaluate(again, resume=True, **run)
    assert len(again.requests) == 1
    assert answers[(RUNS[0], system.name)].status == "answered"
    kept = tmp_path / "out" / system.name / f"{RUNS[0]}.r1.prev-1.json"
    assert load_answer(kept) == first  # with its reason and its calls
    assert len(first.calls) == len(script)


@pytest.mark.parametrize(
    ("system", "script", "status", "reason"),
    [
        (RT(), ("bad", "bad"), "degraded", "invalid output"),
        (RT(), (503, "bad", "bad"), "degraded", "invalid output"),
        (B1(), ("bad", "bad"), "failed", "invalid output"),
        (B1(), (503, "bad", "bad"), "failed", "invalid output"),
        (RT(), (400,), "degraded", "gemini rejected the request (400)"),
        (B1(), (400,), "failed", "gemini rejected the request (400)"),
        (RT(), (403,), "degraded", "gemini rejected the request (403)"),
        (B1(), (403,), "failed", "gemini rejected the request (403)"),
    ],
)
def test_resume_keeps_a_result(evaluate, system, script, status, reason):
    run = {"runs": RUNS[:1], "systems": (system,)}
    _, answers, _ = evaluate(Transport(*script), **run)
    first = answers[(RUNS[0], system.name)]
    assert (first.status, first.failures) == (status, [reason])

    again = Transport()
    _, answers, _ = evaluate(again, resume=True, **run)
    assert again.requests == []
    assert answers[(RUNS[0], system.name)] == first


def test_resume_keeps_a_refused_prompt(evaluate, monkeypatch):
    def refuse(_pack):
        raise investigator.InvestigationError("redaction check failed")

    monkeypatch.setattr(investigator, "_checked_prompt", refuse)
    monkeypatch.setattr(Prompt, "refused", lambda _self: True)
    _, answers, _ = evaluate(Transport(), runs=RUNS[:1])
    assert [(a.status, a.failures) for a in answers.values()] == [
        ("failed", ["redaction check failed"])
    ] * 2

    monkeypatch.undo()
    again = Transport()
    evaluate(again, runs=RUNS[:1], resume=True)
    assert again.requests == []


def test_a_crash_in_one_run_is_recorded_and_the_rest_go_on(evaluate, tmp_path):
    (tmp_path / "bundles" / f"{RUNS[0]}.json.gz").write_bytes(b"not a bundle")
    _, answers, logged = evaluate(Transport(), runs=RUNS[:2])
    for system in ("RT", "B1"):
        broken = answers[(RUNS[0], system)]
        assert broken.status == "failed"
        assert broken.failures[0].startswith("BadGzipFile:")
        assert answers[(RUNS[1], system)].status == "answered"
    assert any("crashed with BadGzipFile" in line for line in logged)

    copies_of_the_dev_bundle(tmp_path / "bundles", RUNS[0])
    again = Transport()
    _, answers, _ = evaluate(again, runs=RUNS[:2], resume=True)
    assert len(again.requests) == 2  # a crash is run again
    assert answers[(RUNS[0], "RT")].status == "answered"


def test_both_systems_get_the_same_attempts():
    assert B1.max_attempts == RT.max_attempts == investigator.ATTEMPTS == 3


class Timed(Transport):
    """Also notes when each request was sent."""

    def __init__(self, clock, *script):
        super().__init__(*script)
        self.clock, self.at = clock, []

    def send(self, request):
        self.at.append(self.clock())
        return super().send(request)


def test_b1_retries_on_backoff_and_is_paced_between_jobs(evaluate):
    clock = Clock()
    transport = Timed(clock, 503, 503, 503)
    _, answers, _ = evaluate(transport, runs=RUNS[:2], systems=(B1(),), clock=clock)
    assert answers[(RUNS[0], "B1")].failures == ["gemini 503 after 3 attempts"]
    assert answers[(RUNS[1], "B1")].status == "answered"
    first, second, third, next_job = transport.at
    assert 2 <= second - first < 3 and 4 <= third - second < 5  # backoff and jitter
    assert next_job - first >= harness.B1_GAP_S


@pytest.mark.parametrize(
    ("max_calls", "sent"), [(0, 0), (2, 0), (3, 1), (4, 2), (5, 3), (6, 4)]
)
def test_max_calls_starts_only_jobs_with_a_full_budget(evaluate, max_calls, sent):
    # Every job needs 3 calls left to start. Jobs: RT, B1, RT, B1, one call each.
    transport = Transport()
    manifest, answers, _ = evaluate(transport, runs=RUNS[:2], max_calls=max_calls)
    assert len(transport.requests) == sent
    got = [answers[(r, s)].status for r in RUNS[:2] for s in ("RT", "B1")]
    assert got == ["answered"] * sent + ["not_run_quota"] * (4 - sent)
    stopped = manifest["stopped"]
    assert stopped is None if sent == 4 else stopped.startswith("--max-calls reached")


def test_max_calls_never_cuts_a_budget(evaluate):
    transport = Transport(*[503] * 6)
    manifest, answers, _ = evaluate(transport, runs=RUNS[:1], max_calls=6)
    assert answers[(RUNS[0], "RT")].degraded_reason == "gemini 503 after 3 attempts"
    assert answers[(RUNS[0], "B1")].failures == ["gemini 503 after 3 attempts"]
    assert len(transport.requests) == 6 and manifest["stopped"] is None

    # Too few for a re-run: nothing is sent, and a later resume still runs both.
    transport = Transport()
    manifest, answers, _ = evaluate(transport, runs=RUNS[:1], max_calls=2, resume=True)
    assert transport.requests == []
    assert answers[(RUNS[0], "RT")].status == "not_run_quota"
    assert manifest["stopped"] == "--max-calls reached (RT needs 3, 2 left)"
    _, answers, _ = evaluate(transport, runs=RUNS[:1], resume=True)
    assert [a.status for a in answers.values()] == ["answered", "answered"]


def test_max_calls_reserves_three_for_b1(evaluate):
    transport = Transport(503, 503, 503)  # RT uses its three
    manifest, answers, _ = evaluate(transport, runs=RUNS[:1], max_calls=5)
    assert len(transport.requests) == 3
    assert answers[(RUNS[0], "B1")].status == "not_run_quota"
    assert manifest["stopped"] == "--max-calls reached (B1 needs 3, 2 left)"


def test_repetitions(evaluate, tmp_path):
    transport = Transport()
    evaluate(transport, runs=RUNS[:1], systems=(B1(),), k=2)
    assert len(transport.requests) == 2
    assert sorted(p.name for p in (tmp_path / "out" / "B1").iterdir()) == [
        f"{RUNS[0]}.r1.json",
        f"{RUNS[0]}.r2.json",
    ]


def test_no_gemini_sends_nothing_and_logs_no_call(evaluate, tmp_path):
    transport = Transport()
    manifest, answers, _ = evaluate(transport, runs=RUNS[:1], no_gemini=True)
    assert transport.requests == [] and not (tmp_path / "calls.jsonl").exists()
    rt, b1 = answers[(RUNS[0], "RT")], answers[(RUNS[0], "B1")]
    assert (rt.status, rt.degraded_reason) == ("degraded", "not sent (--no-gemini)")
    assert (b1.status, b1.failures) == ("failed", ["not sent (--no-gemini)"])
    assert rt.calls == b1.calls == []
    assert manifest["no_gemini"] and manifest["eval_id"].endswith("-nogemini")
    with pytest.raises(harness.EvalError, match="no_gemini"):
        evaluate(Transport(), runs=RUNS[:1], resume=True)


def test_resume_and_overwrite_rules(evaluate):
    with pytest.raises(harness.EvalError, match="nothing to resume"):
        evaluate(Transport(), runs=RUNS[:1], resume=True)
    evaluate(Transport(), runs=RUNS[:1])
    with pytest.raises(harness.EvalError, match="use --resume"):
        evaluate(Transport(), runs=RUNS[:1])
    with pytest.raises(harness.EvalError, match="model, role"):
        evaluate(Transport(), runs=RUNS[:1], resume=True, role="investigate")


# ------------------------------------------------------------------ pacing


def pacer(clock):
    return harness.Pacer(clock=clock, sleep=clock.sleep, log=lambda _m: None)


def test_pacing_keeps_a_rolling_minute_within_the_limit():
    clock = Clock()
    p = pacer(clock)
    assert p.wait(90_000, "RT") == 0
    clock.now += 10
    assert p.wait(100_000, "RT") == 0  # 190K in the minute
    clock.now += 10
    assert p.wait(100_000, "RT") == pytest.approx(40)  # until the first one leaves
    assert p.wait(100_000, "RT") == pytest.approx(10)  # then the second


def test_pacing_separates_b1_calls():
    clock = Clock()
    p = pacer(clock)
    assert p.wait(1_000, "B1") == 0
    clock.now += 5
    assert p.wait(1_000, "RT") == 0
    assert p.wait(1_000, "B1") == pytest.approx(60)  # 65 s after the first B1


def test_a_request_over_the_limit_waits_for_an_empty_minute():
    clock = Clock()
    p = pacer(clock)
    assert p.wait(210_000, "B1") == 0  # nothing before it
    clock.now += 100
    p.wait(1_000, "RT")
    clock.now += 20
    assert p.wait(210_000, "B1") == pytest.approx(40)


def test_the_harness_waits_between_b1_calls(evaluate):
    clock = Clock()
    _, _, logged = evaluate(Transport(), runs=RUNS[:2], systems=(B1(),), clock=clock)
    assert clock.slept == [pytest.approx(65)]
    assert any("pacing: waiting 65 s" in line for line in logged)


# ------------------------------------------------------------------ dry run, runs


def test_dry_run_writes_nothing_and_names_no_service(tmp_path):
    bundles = copies_of_the_dev_bundle(tmp_path / "bundles", *RUNS[:2])
    logged = []
    plan = harness.dry_run(
        systems=[RT(), B1()],
        run_ids=list(RUNS[:2]),
        bundle_dir=bundles,
        log=logged.append,
    )
    assert plan["calls"] == 4 and plan["worst_calls"] == 12
    assert [r["alerts"] for r in plan["rows"]] == [3, 3]
    assert not any(r["errors"] for r in plan["rows"])
    text = "\n".join(logged)
    assert not re.search("gateway|order|payment|catalog|inventory|postgres|auth", text)
    assert [p.name for p in tmp_path.iterdir()] == ["bundles"]


def test_every_bundle_is_listed_exactly_once():
    runs = harness.load_runs()
    listed = [r for group in runs.values() for r in group]
    bundles = sorted(
        p.name.removesuffix(".json.gz") for p in DEV_BUNDLE.parent.glob("*.json.gz")
    )
    assert sorted(listed) == bundles
    assert len(runs["core"]) == 12 and runs["dev_tuning"] == [DEV_RUN]
    text = harness.RUNS_FILE.read_text(encoding="utf-8")
    assert not re.search(r"\b[SC]\d\b", text)  # no scenario names


def test_select_runs():
    runs = harness.load_runs()
    assert harness.select_runs("dev", runs) == [DEV_RUN]
    assert harness.select_runs("core", runs) == runs["core"]
    assert harness.select_runs(f"{DEV_RUN}", runs) == [DEV_RUN]
    for bad in ("r-20990101-001", "../x", ""):
        with pytest.raises(harness.EvalError):
            harness.select_runs(bad, runs)


def test_answer_round_trip(evaluate, tmp_path):
    evaluate(Transport(), runs=RUNS[:1])
    for original in current_answers(tmp_path / "out"):
        assert Answer.model_validate_json(original.model_dump_json()) == original
        save_answer(tmp_path / "again", original)
        again = current_answers(tmp_path / "again")
        assert original in again
    blueprint = {
        "run_id",
        "system",
        "repetition",
        "model",
        "hypotheses",
        "citations",
        "tokens",
        "latency_s",
        "failures",
        "degraded",
    }
    assert blueprint <= set(Answer.model_fields)


# ------------------------------------------------------------------ sealed answers

SEALED = (ROOT / "eval" / "ground_truth").resolve()


def test_a_whole_evaluation_never_opens_the_sealed_folder(evaluate, monkeypatch):
    touched = []

    def under_seal(target):
        return Path(target).resolve().is_relative_to(SEALED)

    def guard(real, path_of):
        def wrapper(*args, **kwargs):
            target = path_of(args, kwargs)
            if isinstance(target, str | Path) and under_seal(target):
                touched.append(str(target))
                raise PermissionError("sealed")
            return real(*args, **kwargs)

        return wrapper

    first = lambda args, kwargs: args[0] if args else kwargs.get("file")
    monkeypatch.setattr(builtins, "open", guard(builtins.open, first))
    for name in ("open", "read_text", "read_bytes"):
        monkeypatch.setattr(Path, name, guard(getattr(Path, name), first))
    # The guard works (the file does not exist: nothing real is touched).
    with pytest.raises(PermissionError):
        (SEALED / "probe.json").read_text()
    touched.clear()
    _, answers, _ = evaluate(Transport(), runs=RUNS[:1])
    assert [a.status for a in answers.values()] == ["answered", "answered"]
    assert touched == []


def test_no_system_or_harness_file_names_the_sealed_folder():
    eval_dir = ROOT / "eval"
    files = [eval_dir / n for n in ("alerts.py", "answer.py", "run_eval.py")]
    files += [
        p for p in (eval_dir / "systems").rglob("*") if p.suffix in (".py", ".md")
    ]
    assert len(files) >= 7
    for path in files:
        assert "ground_truth" not in path.read_text(encoding="utf-8"), path.name
