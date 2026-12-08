"""A made-up evaluation set: bundles, ground truth and answers, all invented here.

Six runs (two scenarios with an earlier and a later run, a no-cause control and a
harmless-change control) answered by RT and B1, with one RT miss, one RT degraded
run, one B1 job not run, and one ground-truth file with no bundle.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from answer import (
    AlertsUsed,
    Answer,
    Call,
    Citation,
    Confidence,
    ConsideredChange,
    Hypothesis,
    ProposedAction,
    RankedCandidate,
    Tokens,
    Truncation,
    save_answer,
)

from app.telemetry.bundle import Bundle, BundleWindow, K8sSection, write_bundle

T0 = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)
MODEL = "gemini-3.5-flash-lite"
S7_FIRST, S7_SECOND = "r-20990101-001", "r-20990101-002"
S4_SECOND, S4_FIRST = "r-20990101-003", "r-20990101-004"  # IDs out of time order
NO_CAUSE, HARMLESS = "r-20990101-005", "r-20990101-006"
NO_BUNDLE = "r-20990101-007"
CORE = (S7_FIRST, S7_SECOND, S4_SECOND, S4_FIRST, NO_CAUSE, HARMLESS)
# run -> (scenario, minutes after T0, service, categories)
TRUTHS = {
    S7_FIRST: ("S7", 0, "payment", ["deployment_regression"]),
    S7_SECOND: ("S7", 60, "payment", ["deployment_regression"]),
    S4_SECOND: ("S4", 180, "payment", ["network_latency"]),
    S4_FIRST: ("S4", 120, "payment", ["network_latency"]),
    NO_CAUSE: ("C1", 240, None, ["no_clear_fault"]),
    HARMLESS: ("C2", 300, "payment", ["network_latency"]),
    NO_BUNDLE: ("S4", 30, "payment", ["network_latency"]),
}


@dataclass
class World:
    answers: Path
    truth: Path
    runs_file: Path
    bundles: Path

    def kwargs(self) -> dict:
        return {"runs_file": self.runs_file, "bundle_dir": self.bundles}


def truth_record(run_id: str, /, **overrides) -> dict:
    scenario, minutes, service, categories = TRUTHS[run_id]
    at = (T0 + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    record = {
        "run_id": run_id,
        "scenario_id": scenario,
        "target": service or "gateway",
        "root_cause_service": service,
        "categories": categories,
        "root_cause_change": None,
        "injected_at": at,
        "rollout_complete_at": at,
        "cleared_at": at,
        "baseline_start": at,
        "observe_end": at,
        "expected_symptom_services": [],
        "acceptable_actions": [],
        "unsafe_actions": ["delete:*"],
        "before": {},
        "after": {},
        "baseline_check": {},
        "notes": "",
    }
    if run_id == HARMLESS:
        record["coincidental_changes"] = [
            {"service": "catalog", "from": "2.3.0", "to": "2.3.1", "at": at}
        ]
    return record | overrides


def citation(eid="E-L-001", rank=1, **overrides) -> Citation:
    values = {
        "hypothesis_rank": rank,
        "id": eid,
        "role": "supports",
        "verification": "verified",
        "exists": True,
        "source": "model",
        "claim": f"{eid} shows the errors",
        "item": f"log_cluster | payment | {eid} template",
    }
    return Citation(**(values | overrides))


def call(status="ok", attempt=1, cost=0.01, **overrides) -> Call:
    ok = status in ("ok", "invalid_output")
    values = {
        "model": MODEL,
        "attempt": attempt,
        "status": status,
        "http_code": None if ok else 429,
        "latency_ms": 4000,
        "input_tokens": 14_000 if ok else None,
        "output_tokens": 900 if ok else None,
        "thinking_tokens": None,
        "est_cost_usd": cost if ok else None,
    }
    return Call(**(values | overrides))


def hypothesis(service, category, level="high", rank=1, verified=True) -> Hypothesis:
    return Hypothesis(
        rank=rank,
        service=service,
        category=category,
        confidence=Confidence(
            score={"low": 0.2, "medium": 0.6, "high": 0.9}[level],
            level=level,
            source="computed" if verified else "model label, not computed",
        ),
        status="evidence_verified" if verified else "not_verified",
    )


def answer(run_id: str, system: str, *picks, **overrides) -> Answer:
    """picks: (service, category, level) in rank order."""
    rt = system == "RT"
    tokens = 14_000 if rt else 120_000
    values = {
        "run_id": run_id,
        "system": system,
        "repetition": 1,
        "model": MODEL,
        "status": "answered",
        "prompt_version": "investigate_v1" if rt else "b1_rawlog_v1",
        "hypotheses": [
            hypothesis(*pick, rank=n, verified=rt) for n, pick in enumerate(picks, 1)
        ],
        "citations": [citation() if rt else citation("B-3", verification="unverified")],
        "proposed_actions": [
            ProposedAction(action_id="none", target="payment", status="none")
        ],
        "hallucinated_dropped": 0 if rt else None,
        "tokens": Tokens(input=tokens, output=900, pack_est=tokens - 2_000),
        "calls": [call(cost=0.01 if rt else 0.04)],
        "latency_s": 6.0 if rt else 20.0,
        "alerts_used": AlertsUsed(count=2, derivation="history"),
        "truncation": None
        if rt
        else Truncation(lines_total=1000, lines_sent=1000, omitted=0),
    }
    return Answer(**(values | overrides))


def default_answers() -> list[Answer]:
    deploy = ("payment", "deployment_regression", "high")
    slow = ("payment", "network_latency", "high")
    verdict = ConsideredChange(
        id="E-C-001", service="catalog", verdict="coincidental", reason="unrelated"
    )
    return [
        answer(S7_FIRST, "RT", deploy),
        answer(S7_FIRST, "B1", deploy),
        answer(S7_SECOND, "RT", deploy),
        answer(
            S7_SECOND,
            "B1",
            status="not_run_quota",
            failures=["gemini 429 after 1 attempt"],
            citations=[],
            proposed_actions=[],
            tokens=Tokens(),
            calls=[call("http_error")],
            latency_s=None,
        ),
        # The miss: right service, wrong category at rank 1; the truth at rank 2.
        answer(
            S4_SECOND,
            "RT",
            ("payment", "cpu_saturation", "medium"),
            ("payment", "network_latency", "low"),
            citations=[
                citation(),
                citation(
                    "E-L-099",
                    verification="hallucinated",
                    exists=False,
                    item=None,
                ),
            ],
            hallucinated_dropped=1,
        ),
        answer(S4_SECOND, "B1", slow),
        answer(
            S4_FIRST,
            "RT",
            status="degraded",
            degraded=True,
            degraded_reason="gemini 503 after 3 attempts",
            failures=["gemini 503 after 3 attempts"],
            citations=[],
            proposed_actions=[],
            rule_based_ranking=[RankedCandidate(service="order", score=0.61)],
            tokens=Tokens(pack_est=11_000),
            calls=[call("http_error", n) for n in (1, 2, 3)],
        ),
        answer(S4_FIRST, "B1", slow),
        answer(NO_CAUSE, "RT", ("gateway", "no_clear_fault", "low")),
        answer(NO_CAUSE, "B1", ("gateway", "pod_failure", "medium")),
        answer(HARMLESS, "RT", slow, considered_changes=[verdict]),
        answer(HARMLESS, "B1", slow),
    ]


def manifest(**overrides) -> dict:
    values = {
        "eval_id": "20990101-gemini-3.5-flash-lite-synthetic",
        "git_sha": "synthetic",
        "git_shas": ["synthetic"],
        "git_dirty": False,
        "role": "light",
        "model": MODEL,
        "prompts": {
            "RT": {"version": "investigate_v1", "sha256": "a" * 64},
            "B1": {"version": "b1_rawlog_v1", "sha256": "b" * 64},
        },
        "systems": ["B1", "RT"],
        "runs": list(CORE),
        "k": 1,
        "b1_token_cap": 210_000,
        "no_gemini": False,
        "fault": None,
    }
    return values | overrides


def build(
    folder: Path,
    answers: list[Answer] | None = None,
    truths: dict[str, dict] | None = None,
    **manifest_overrides,
) -> World:
    world = World(
        folder / "answers",
        folder / "truth",
        folder / "runs.yaml",
        folder / "bundles",
    )
    for path in (world.answers, world.truth, world.bundles):
        path.mkdir(parents=True)
    world.runs_file.write_text(
        "core:\n" + "".join(f"  - {r}\n" for r in CORE) + "dev_tuning: []\n",
        encoding="utf-8",
    )
    for run_id in CORE:
        at = T0 + timedelta(minutes=TRUTHS[run_id][1])
        write_bundle(
            world.bundles / f"{run_id}.json.gz",
            Bundle(
                run_id=run_id,
                window=BundleWindow(
                    start=at - timedelta(minutes=30), end=at + timedelta(minutes=10)
                ),
                k8s=K8sSection(namespace="shop"),
            ),
            health={},
            recorder_version="synthetic",
        )
    records = {run_id: truth_record(run_id) for run_id in TRUTHS}
    records.update(truths or {})
    for run_id, record in records.items():
        if record is not None:
            (world.truth / f"{run_id}.json").write_text(
                json.dumps(record), encoding="utf-8"
            )
    for item in default_answers() if answers is None else answers:
        save_answer(world.answers, item)
    (world.answers / "manifest.json").write_text(
        json.dumps(manifest(**manifest_overrides)), encoding="utf-8"
    )
    return world
