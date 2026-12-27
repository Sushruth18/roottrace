"""A0, "Hypocenter without Gemini": the deterministic scorer and fixed rules, no model.

The rules, and why they are in this order, are in docs/eval/a0-b2-baselines.md. They were
written before any result was seen: change them there first.
"""

from __future__ import annotations

import time
from datetime import timedelta

from alerts import DerivedAlerts
from answer import Answer, Confidence, Hypothesis, Tokens
from app.ai import pipeline, verifier
from app.rca.types import PlatformSignature, RcaResult
from app.telemetry.collect import RawTelemetry
from app.telemetry.source import TelemetrySource

from systems import Context, Estimate, Job, Outcome, alerts_used

RULES_VERSION = "a0_rules_v3"
CHANGE_WINDOW = timedelta(minutes=15)
CHANGE_CATEGORIES = {"rollout": "deployment_regression", "configmap": "config_error"}
# Rule 1 with several signatures: the more specific one names the cause.
HINT_ORDER = ("memory_exhaustion", "deployment_regression", "pod_failure")


def _hint(signatures: list[PlatformSignature]) -> str | None:
    return next((h for h in HINT_ORDER if h in {s.hint for s in signatures}), None)


def category_of(service: str, rca: RcaResult) -> tuple[str, str]:
    """(category, the rule that gave it)."""
    own = [s for s in rca.platform_signatures if s.service == service]
    probes = [s for s in own if s.kind == "probe_failed"]
    if hint := _hint([s for s in own if s.kind != "probe_failed"]):
        return hint, "1: platform signature"
    if verifier.network_slowed(rca, service):  # the verifier's own test
        return "network_latency", "2: time lost between services, own time flat"
    recent = [
        c
        for c in rca.considered_changes
        if c.service == service
        and c.kind in CHANGE_CATEGORIES
        and c.precedes_onset
        and c.delta_t_min <= CHANGE_WINDOW.total_seconds() / 60
        and c.initial_deploy is not True
    ]
    if recent:
        latest = max(recent, key=lambda c: (c.at, c.kind))
        return CHANGE_CATEGORIES[latest.kind], f"3: {latest.kind} before the onset"
    if hint := _hint(probes):
        return hint, "4: failed probe only"
    return "unknown", "5: no rule applies"


class A0:
    name = "A0"
    title = "Hypocenter without Gemini"
    uses_gemini = False
    max_attempts = 0
    rules_version = RULES_VERSION

    def estimate(
        self, source: TelemetrySource, raw: RawTelemetry, derived: DerivedAlerts
    ) -> Estimate:
        return Estimate(0)

    def answer(
        self,
        job: Job,
        source: TelemetrySource,
        raw: RawTelemetry,
        derived: DerivedAlerts,
        context: Context,
    ) -> Outcome:
        started = time.monotonic()
        rca = pipeline.build_evidence(source, derived.alerts).rca
        service = rca.candidates[0].service
        category, rule = category_of(service, rca)
        level = "low" if category == "unknown" else "medium"
        return Outcome(
            Answer(
                run_id=job.run_id,
                system=self.name,
                repetition=job.repetition,
                model=None,
                status="answered",
                hypotheses=[
                    Hypothesis(
                        rank=1,
                        service=service,
                        category=category,
                        confidence=Confidence(
                            score={"low": 0.2, "medium": 0.6}[level],
                            level=level,
                            source="fixed by rule, not computed",
                        ),
                        status="not_verified",
                    )
                ],
                rule=rule,
                tokens=Tokens(input=0, output=0, thinking=0),
                latency_s=round(time.monotonic() - started, 3),
                alerts_used=alerts_used(derived),
            )
        )
