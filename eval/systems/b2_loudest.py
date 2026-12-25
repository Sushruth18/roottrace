"""B2, "Loudest service": the largest 5xx or latency increase, from metrics alone.

It cannot name a cause, so its category is always "unknown" and only its service is
judged. Definition: docs/eval/a0-b2-baselines.md.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from datetime import UTC, datetime

from alerts import DerivedAlerts
from answer import Answer, Confidence, Hypothesis, Tokens
from app.ai.investigator import InvestigationError
from app.ai.pack_collect import edges_of
from app.ai.rca_adapter import choose_baseline, to_rca_inputs
from app.rca.anomaly import detect_onset
from app.rca.types import SignalInput
from app.telemetry.collect import RawTelemetry
from app.telemetry.source import TelemetrySource

from systems import Context, Estimate, Job, Outcome, alerts_used

RULES_VERSION = "b2_loudest_v1"
LOUD = ("error_ratio_5xx", "latency_p95")
_NEVER = datetime.max.replace(tzinfo=UTC)


def loudest(signals: Sequence[SignalInput], window_start: datetime) -> str | None:
    """The service with the largest upward robust z in 5xx ratio or p95 latency."""
    found: dict[str, list] = {}
    for signal in signals:
        if signal.signal not in LOUD:
            continue
        result = detect_onset(signal, window_start)
        if result.direction == "up" and result.max_abs_z:
            found.setdefault(result.service, []).append(result)
    if not found:
        return None
    return min(
        found,
        key=lambda service: (
            -max(r.max_abs_z for r in found[service]),
            min(r.onset_ts or _NEVER for r in found[service]),
            service,
        ),
    )


class B2:
    name = "B2"
    title = "Loudest service"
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
        if not derived.alerts:
            raise InvestigationError("incident has no alerts for a known service")
        baseline = choose_baseline(raw, min(a.first_fired_at for a in derived.alerts))
        inputs = to_rca_inputs(raw, baseline, edges_of(raw))
        service = loudest(inputs.signals, inputs.window_start)
        named = [
            Hypothesis(
                rank=1,
                service=service,
                category="unknown",
                confidence=Confidence(
                    score=0.2, level="low", source="fixed by rule, not computed"
                ),
                status="not_verified",
            )
        ]
        return Outcome(
            Answer(
                run_id=job.run_id,
                system=self.name,
                repetition=job.repetition,
                model=None,
                status="answered",
                hypotheses=named if service else [],
                rule="largest increase" if service else "no service shows an increase",
                tokens=Tokens(input=0, output=0, thinking=0),
                latency_s=round(time.monotonic() - started, 3),
                alerts_used=alerts_used(derived),
            )
        )
