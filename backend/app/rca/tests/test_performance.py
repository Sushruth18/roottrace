"""score_candidates on 7 services x 5 signals x 45 points plus 500 traces: under 1 s
(best of 3, so a busy machine does not make it flaky). No network."""

from __future__ import annotations

import random
import time
from datetime import UTC, datetime, timedelta
from itertools import pairwise

from app.rca.scoring import RcaInputs, score_candidates
from app.rca.types import SIGNALS, ChangeRecord, ErrorEvent, SignalInput
from app.telemetry.models import Point, Series, Span, Trace

WS = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
SERVICES = ("gateway", "auth", "catalog", "order", "payment", "inventory", "postgres")
CHAIN = ("gateway", "order", "payment", "inventory", "postgres")


def _trace(n: int, base: datetime, rng: random.Random, slow: float) -> Trace:
    tid = f"{n:032x}"
    t0 = base + timedelta(milliseconds=n * 1000)
    spans, start, end, parent = [], 0.0, 400.0 * slow, None
    for depth, svc in enumerate(CHAIN):
        sid = f"{n:08x}{depth:08x}"
        spans.append(
            Span(
                trace_id=tid,
                span_id=sid,
                parent_span_id=parent,
                service=svc,
                name=f"op-{svc}",
                kind="server",
                start=t0 + timedelta(milliseconds=start),
                end=t0 + timedelta(milliseconds=end),
                duration_ms=round(end - start, 3),
                status="error" if rng.random() < 0.05 else "ok",
            )
        )
        parent, start, end = sid, start + 5 * rng.random(), end - 20 * rng.random()
    return Trace(trace_id=tid, spans=spans)


def _inputs() -> RcaInputs:
    rng = random.Random(42)
    signals = [
        SignalInput(
            service=s,
            signal=sig,
            series=Series(
                labels={},
                points=[
                    Point(at=WS + timedelta(minutes=m), value=1.0 + rng.gauss(0, 0.1))
                    for m in range(-30, 15)
                ],
            ),
        )
        for s in SERVICES
        for sig in SIGNALS
    ]
    events = [
        ErrorEvent(
            service=rng.choice(SERVICES),
            at=WS + timedelta(seconds=rng.uniform(0, 900)),
            source=rng.choice(("log", "trace")),
        )
        for _ in range(300)
    ]
    return RcaInputs(
        window_start=WS,
        services=SERVICES,
        signals=signals,
        error_events=events,
        baseline_traces=[
            _trace(i, WS - timedelta(minutes=30), rng, 1.0) for i in range(500)
        ],
        incident_traces=[_trace(10_000 + i, WS, rng, 1.3) for i in range(500)],
        changes=[ChangeRecord(service="payment", kind="rollout", at=WS)],
        adjacency={a: [b] for a, b in pairwise(CHAIN)},
    )


def test_score_candidates_under_one_second():
    inputs = _inputs()
    times = []
    for _ in range(3):
        t = time.perf_counter()
        result = score_candidates(inputs)
        times.append(time.perf_counter() - t)
    assert len(result.candidates) == len(SERVICES)
    print(
        f"score_candidates: best {min(times):.3f} s of {[round(x, 3) for x in times]}"
    )
    assert min(times) < 1.0
