"""llm_calls rows in the database, next to the JSONL log.

Counts, codes and timings only, as in llm_calls.py: never prompts or responses.
Each write is its own short transaction.
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import and_, func, select

from app.ai.llm_calls import SENT_STATUSES, LlmCall, LlmCallSink
from app.db.models import LlmCall as LlmCallRow
from app.db.session import SessionFactory

logger = logging.getLogger("roottrace.ai.llm_db_sink")


class DbSink:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    def record(self, call: LlmCall) -> None:
        with self._sessions.begin() as session:
            session.add(
                LlmCallRow(
                    id=call.id,
                    investigation_id=call.investigation_id,
                    purpose=call.purpose,
                    model=call.model,
                    attempt=call.attempt,
                    status=call.status,
                    http_code=call.http_code,
                    latency_ms=call.latency_ms,
                    input_tokens=call.input_tokens,
                    output_tokens=call.output_tokens,
                    thinking_tokens=call.thinking_tokens,
                    est_cost_usd=call.est_cost_usd,
                    pack_bytes=call.pack_bytes,
                    created_at=call.created_at,
                )
            )

    def count_attempts(self, model: str, since: datetime) -> int:
        # llm_calls has no `injected` column. A forced failure (faults.py) is stored
        # with 0 tokens and 0 cost, where a real failed call has NULL in all three.
        forced = and_(
            func.coalesce(LlmCallRow.input_tokens, -1) == 0,
            func.coalesce(LlmCallRow.output_tokens, -1) == 0,
            func.coalesce(LlmCallRow.est_cost_usd, -1) == 0,
        )
        query = select(func.count()).where(
            LlmCallRow.model == model,
            LlmCallRow.status.in_(sorted(SENT_STATUSES)),
            LlmCallRow.created_at >= since,
            ~forced,
        )
        with self._sessions() as session:
            return session.scalar(query) or 0


class CombinedSink:
    """Writes to every sink; one failing never breaks the investigation. The daily
    cap uses the highest count any sink can give, and fails closed if none can."""

    def __init__(self, *sinks: LlmCallSink) -> None:
        self._sinks = sinks

    def record(self, call: LlmCall) -> None:
        for sink in self._sinks:
            try:
                sink.record(call)
            except Exception as err:  # noqa: BLE001 -- logging must not break a run
                logger.warning(
                    "llm_call_sink_failed sink=%s error=%s",
                    type(sink).__name__,
                    type(err).__name__,
                )

    def count_attempts(self, model: str, since: datetime) -> int:
        counts = []
        for sink in self._sinks:
            try:
                counts.append(sink.count_attempts(model, since))
            except Exception as err:  # noqa: BLE001
                logger.warning(
                    "llm_call_count_failed sink=%s error=%s",
                    type(sink).__name__,
                    type(err).__name__,
                )
        if not counts:
            raise RuntimeError("no call log can be counted")
        return max(counts)
